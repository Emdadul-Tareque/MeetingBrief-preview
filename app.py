"""MeetingBrief preview gateway. Renders authorized snapshots and Editorial cover images."""
import base64
import html
import io
import json
import os
import re
import logging
from functools import lru_cache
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
VIEWER = (HERE / "share-viewer.html").read_text(encoding="utf-8")
ASSETS = {
    "/viewer.css": ("text/css; charset=utf-8", (HERE / "viewer.css").read_bytes()),
    "/viewer.js": ("application/javascript", (HERE / "viewer.js").read_bytes()),
    "/logo.png": ("image/png", (HERE / "logo.png").read_bytes()),
}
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
    return project, key, address("PUBLIC_ORIGIN", True)


def lookup(project, key, code, metadata_only):
    binary = base64.urlsafe_b64decode(code + "==")
    if base64.urlsafe_b64encode(binary).decode().rstrip("=") != code:
        return None
    payload = json.dumps({"p_id": str(UUID(bytes=binary))}).encode()
    rpc = "mb_read_share_preview" if metadata_only else "mb_read_share"
    request = Request(project + "/rest/v1/rpc/" + rpc, data=payload,
                      headers={"apikey": key, "Content-Type": "application/json"})
    with build_opener(NoRedirect).open(request, timeout=5) as response:
        rows = json.load(response)
    return rows[0] if rows else None


@lru_cache(maxsize=96)
def cover(title, date):
    image = Image.new("RGB", (WIDTH, HEIGHT), "#0b1524")
    draw = ImageDraw.Draw(image)
    color = "#e7eff9"
    font_path = BENGALI if re.search(r"[\u0980-\u09ff]", title) or not LATIN.exists() else LATIN
    font = ImageFont.truetype(str(font_path), 84)
    medium = ImageFont.truetype(str(font_path), 34)
    image.paste(LOGO, (72, 64), LOGO)
    draw.text((156, 74), "MeetingBrief", fill=color, font=medium)
    draw.rectangle((72, 164, 1128, 166), fill="#334c65")
    remaining = " ".join(title.split())
    for index in range(2):
        if not remaining:
            break
        end = len(remaining)
        while end > 1 and draw.textlength(remaining[:end], font=font) > 1040:
            end -= 1
        if end < len(remaining) and " " in remaining[:end]:
            end = remaining.rfind(" ", 0, end)
        line = remaining[:end]
        remaining = remaining[end:].lstrip()
        if index == 1 and remaining:
            while line and draw.textlength(line + "…", font=font) > 1040:
                line = line[:-1]
            line += "…"
        draw.text((72, 218 + index * 118), line, fill=color, font=font)
    draw.rectangle((72, 526, 154, 530), fill="#83bfff")
    if date:
        draw.text((72, 549), date, fill="#b3c7dc", font=medium)
    output = io.BytesIO()
    image.save(output, "PNG", optimize=True)
    return output.getvalue()


def page(share, canonical):
    title = html.escape(share["title"], quote=True)
    image = canonical + "/cover.png"
    tags = {
        "og:type": "website",
        "og:site_name": "MeetingBrief",
        "og:title": share["title"],
        "og:description": DESCRIPTION,
        "og:url": canonical,
        "og:image": image,
        "og:image:width": str(WIDTH),
        "og:image:height": str(HEIGHT),
        "og:image:alt": share["title"] + " · MeetingBrief",
    }
    metadata = "\n".join(
        f'<meta property="{name}" content="{html.escape(value, quote=True)}">'
        for name, value in tags.items()
    ) + '\n<meta name="twitter:card" content="summary_large_image">'
    snapshot = html.escape(json.dumps(share, ensure_ascii=False), quote=False)
    return (VIEWER.replace('href="logo.png"', 'href="/logo.png"')
            .replace('src="logo.png"', 'src="/logo.png"')
            .replace('href="viewer.css"', 'href="/viewer.css"')
            .replace('src="viewer.js"', 'src="/viewer.js"')
            .replace("<title>Shared meeting notes · MeetingBrief</title>", f"<title>{title} · MeetingBrief</title>")
            .replace("</head>", metadata + "\n</head>")
            .replace("</body>", f'<textarea id="shared-snapshot" hidden>{snapshot}</textarea>\n</body>')
            ).encode()


def error_page(message):
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Shared meeting notes · MeetingBrief</title><link rel="stylesheet" href="/viewer.css">
<link rel="icon" href="/logo.png"><main class="shell"><h1>Shared meeting notes</h1>
<p role="status">{html.escape(message)}</p></main>""".encode()


def application(environ, start_response):
    path = environ.get("PATH_INFO", "")
    method = environ.get("REQUEST_METHOD", "GET")
    headers = [("Cache-Control", "no-store"), ("X-Robots-Tag", "noindex, nofollow"),
               ("Referrer-Policy", "no-referrer"), ("X-Content-Type-Options", "nosniff"),
               ("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'")]

    def respond(status, content, mime="text/plain; charset=utf-8"):
        start_response(status, headers + [("Access-Control-Allow-Origin", "*")] + [("Content-Type", mime), ("Content-Length", str(len(content)))])
        return [b"" if method == "HEAD" else content]

    if method not in ("GET", "HEAD"):
        return respond("405 Method Not Allowed", b"Method unavailable.")
    if path in ASSETS:
        mime, content = ASSETS[path]
        return respond("200 OK", content, mime)
    match = ROUTE.fullmatch(path)
    if not match:
        return respond("404 Not Found", b"Shared note unavailable.")
    code, image = match.groups()
    mime = "text/html; charset=utf-8"
    try:
        project, key, origin = read_config()
        info = lookup(project, key, code, metadata_only=bool(image))
        if not info:
            return respond("404 Not Found", error_page("This share link has expired or has been revoked."), mime)
        if image:
            return respond("200 OK", cover(info["title"], info.get("meeting_date_label")), "image/png")
        return respond("200 OK", page(info, origin + "/s/" + code), mime)
    except (ValueError, KeyError, OSError) as error:
        logging.warning("Share request failed: %s (status %s)", type(error).__name__, getattr(error, "code", None))
        return respond("503 Service Unavailable", error_page("Share preview is temporarily unavailable. Please try again shortly."), mime)
