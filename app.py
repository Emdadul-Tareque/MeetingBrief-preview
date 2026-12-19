"""MeetingBrief preview gateway. It requests metadata only, never note contents."""
import base64
import html
import io
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from uuid import UUID

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 1200, 630
DESCRIPTION = "Summary, decisions and action items"
ROUTE = re.compile(r"/s/([A-Za-z0-9_-]{22})(/cover\.png)?")
BENGALI = HERE / "NotoSerifBengali-Bold.ttf"
LATIN = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
OPEN_SCRIPT = b"const notes = document.querySelector('#open-notes'); if (notes) location.replace(notes.href);"
LOGO = Image.open(HERE / "logo.png").convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def address(name, origin_only=False):
    value = os.environ[name]
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or (origin_only and parsed.path not in ("", "/"))):
        raise ValueError(f"{name} must be a plain HTTPS URL.")
    return value.rstrip("/")


def read_config():
    project = address("SUPABASE_URL", True)
    key = os.environ["SUPABASE_PUBLISHABLE_KEY"]
    if not re.fullmatch(r"https://[a-z\d-]+\.supabase\.co", project):
        raise ValueError("Use a Supabase project URL.")
    if not key.startswith("sb_publishable_"):
        try:
            raw = key.split(".")[1]
            role = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))).get("role")
        except (ValueError, IndexError):
            role = None
        if role != "anon":
            raise ValueError("Use a Supabase publishable or legacy anon key.")
    return project, key, address("PUBLIC_ORIGIN", True), address("VIEWER_URL")


def lookup(project, key, code):
    binary = base64.urlsafe_b64decode(code + "==")
    if base64.urlsafe_b64encode(binary).decode().rstrip("=") != code:
        return None
    payload = json.dumps({"p_id": str(UUID(bytes=binary))}).encode()
    request = Request(project + "/rest/v1/rpc/mb_read_share_preview", data=payload,
                      headers={"apikey": key, "Content-Type": "application/json"})
    with build_opener(NoRedirect).open(request, timeout=5) as response:
        rows = json.load(response)
    return rows[0] if rows else None


def cover(title, date):
    image = Image.new("RGB", (WIDTH, HEIGHT), "#0b1524")
    draw = ImageDraw.Draw(image)
    color = "#e7eff9"
    font_path = BENGALI if re.search(r"[\u0980-\u09ff]", title) or not LATIN.exists() else LATIN
    font = ImageFont.truetype(str(font_path), 67)
    medium = ImageFont.truetype(str(font_path), 28)
    image.paste(LOGO, (72, 64), LOGO)
    draw.text((156, 74), "MeetingBrief", fill=color, font=medium)
    draw.rectangle((72, 164, 1128, 166), fill="#334c65")
    remaining = " ".join(title.split())
    for index in range(3):
        if not remaining:
            break
        end = len(remaining)
        while end > 1 and draw.textlength(remaining[:end], font=font) > 1040:
            end -= 1
        if end < len(remaining) and " " in remaining[:end]:
            end = remaining.rfind(" ", 0, end)
        line = remaining[:end]
        remaining = remaining[end:].lstrip()
        if index == 2 and remaining:
            while line and draw.textlength(line + "…", font=font) > 1040:
                line = line[:-1]
            line += "…"
        draw.text((72, 216 + index * 91), line, fill=color, font=font)
    draw.rectangle((72, 526, 154, 530), fill="#83bfff")
    if date:
        draw.text((72, 549), date, fill="#b3c7dc", font=medium)
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def page(title, canonical, image, viewer):
    escape = lambda value: html.escape(value, quote=True)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · MeetingBrief</title>
<meta property="og:type" content="website">
<meta property="og:site_name" content="MeetingBrief">
<meta property="og:title" content="{escape(title)}">
<meta property="og:description" content="{DESCRIPTION}">
<meta property="og:url" content="{escape(canonical)}">
<meta property="og:image" content="{escape(image)}">
<meta property="og:image:width" content="{WIDTH}">
<meta property="og:image:height" content="{HEIGHT}">
<meta property="og:image:alt" content="{escape(title)} · MeetingBrief">
<meta name="twitter:card" content="summary_large_image">
<main><h1>{escape(title)}</h1><a id="open-notes" href="{escape(viewer)}">Open meeting notes</a></main>
<script src="/open.js" defer></script>""".encode()


def application(environ, start_response):
    path = environ.get("PATH_INFO", "")
    method = environ.get("REQUEST_METHOD", "GET")
    headers = [("Cache-Control", "no-store"), ("X-Robots-Tag", "noindex, nofollow"),
               ("Referrer-Policy", "no-referrer"), ("X-Content-Type-Options", "nosniff"),
               ("Content-Security-Policy", "default-src 'none'; script-src 'self'; frame-ancestors 'none'; base-uri 'none'")]

    def respond(status, content, mime="text/plain; charset=utf-8"):
        start_response(status, headers + [("Content-Type", mime), ("Content-Length", str(len(content)))])
        return [b"" if method == "HEAD" else content]

    if method not in ("GET", "HEAD"):
        return respond("405 Method Not Allowed", b"Method unavailable.")
    if path == "/open.js":
        return respond("200 OK", OPEN_SCRIPT, "application/javascript")
    match = ROUTE.fullmatch(path)
    if not match:
        return respond("404 Not Found", b"Shared note unavailable.")
    code, image = match.groups()
    try:
        project, key, origin, viewer = read_config()
        info = lookup(project, key, code)
        if not info:
            return respond("404 Not Found", b"This share link has expired or has been revoked.")
        title = info["title"]
        if image:
            return respond("200 OK", cover(title, info.get("meeting_date_label")), "image/png")
        canonical = origin + "/s/" + code
        return respond("200 OK", page(title, canonical, canonical + "/cover.png", viewer + "#" + code), "text/html; charset=utf-8")
    except (ValueError, KeyError, OSError):
        return respond("503 Service Unavailable", b"Share preview is temporarily unavailable.")
