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
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from uuid import UUID

import tasks_oauth

from PIL import Image, ImageColor, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 1200, 630
DESCRIPTION = "Summary, decisions and action items"
ROUTE = re.compile(r"/s/([A-Za-z0-9_-]{22})(/cover\.png)?")
BENGALI = HERE / "NotoSerifBengali-Bold.ttf"
LATIN = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
VIEWER = (HERE / "share-viewer.html").read_text(encoding="utf-8")
ASSETS = {
    "/tasks-bridge.js": ("application/javascript", (HERE / "tasks-bridge.js").read_bytes()),
    "/open-viewer.js": ("application/javascript", b'const link = document.getElementById("open-viewer"); if (link) location.replace(link.href);'),
    "/viewer.css": ("text/css; charset=utf-8", (HERE / "viewer.css").read_bytes()),
    "/google-tasks.js": ("application/javascript", (HERE / "google-tasks.js").read_bytes()),
    "/follow-ups.js": ("application/javascript", (HERE / "follow-ups.js").read_bytes()),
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
    rpc = "mb_read_styled_preview" if metadata_only else "mb_read_share"
    request = Request(project + "/rest/v1/rpc/" + rpc, data=payload,
                      headers={"apikey": key, "Content-Type": "application/json"})
    with build_opener(NoRedirect).open(request, timeout=5) as response:
        rows = json.load(response)
    return rows[0] if rows else None


PALETTES = {
    "azure": ("#08162f", "#24578f", "#f4f7ff", "#c5d9f3"),
    "copper": ("#14161d", "#78432e", "#fff5e9", "#f4d9c2"),
    "pine": ("#164a3d", "#101f4e", "#f4faf6", "#cee7d7"),
}


@lru_cache(maxsize=len(PALETTES))
def background(style):
    start, end, _, _ = PALETTES[style]
    mask = Image.linear_gradient("L").rotate(90 if style != "pine" else 45, resample=Image.Resampling.BICUBIC)
    if style == "pine":
        mask = mask.crop((38, 38, 218, 218))
    return Image.composite(
        Image.new("RGB", (WIDTH, HEIGHT), ImageColor.getrgb(end)),
        Image.new("RGB", (WIDTH, HEIGHT), ImageColor.getrgb(start)),
        mask.resize((WIDTH, HEIGHT), Image.Resampling.BICUBIC),
    )


def wrap_title(draw, text, font, max_width):
    lines = []
    for word in text.split():
        candidate = f"{lines[-1]} {word}" if lines else word
        if lines and draw.textlength(candidate, font=font) <= max_width:
            lines[-1] = candidate
            continue
        while draw.textlength(word, font=font) > max_width:
            end = len(word) - 1
            while end > 1 and draw.textlength(word[:end], font=font) > max_width:
                end -= 1
            lines.append(word[:end])
            word = word[end:]
        if word:
            lines.append(word)
    return lines


@lru_cache(maxsize=64)
def cover(title, date, style="azure"):
    if style not in PALETTES:
        style = "azure"
    image = background(style).copy()
    draw = ImageDraw.Draw(image)
    _, _, color, muted = PALETTES[style]
    brand_font = ImageFont.truetype(str(LATIN if LATIN.exists() else BENGALI), 42)
    date_font = ImageFont.truetype(str(BENGALI if date and re.search(r"[\u0980-\u09ff]", date) else LATIN if LATIN.exists() else BENGALI), 34)
    title_path = BENGALI if re.search(r"[\u0980-\u09ff]", title) or not LATIN.exists() else LATIN
    image.paste(LOGO, (80, 64), LOGO)
    draw.text((164, 96), "MeetingBrief", fill=color, font=brand_font, anchor="lm")
    if style == "azure":
        draw.line((80, 166, 1120, 166), fill=muted, width=2)
    if date and style == "copper":
        draw.text((1120, 96), date, fill=muted, font=date_font, anchor="rm")

    for size in (78, 72, 66, 60, 54, 48):
        font = ImageFont.truetype(str(title_path), size)
        lines = wrap_title(draw, title, font, 1040)
        if len(lines) <= 3:
            break
    if len(lines) > 3:
        lines = lines[:3]
        while lines[-1] and draw.textlength(lines[-1] + "…", font=font) > 1040:
            lines[-1] = lines[-1][:-1]
        lines[-1] += "…"
    spacing = round(size * 1.24)
    top = (390 if style == "copper" else 330) - spacing * (len(lines) - 1) // 2
    for index, line in enumerate(lines):
        draw.text((80, top + index * spacing), line, fill=color, font=font, anchor="lm")
    if date and style != "copper":
        draw.text((80, 541), date, fill=muted, font=date_font, anchor="lm")
    output = io.BytesIO()
    image.save(output, "PNG", compress_level=4)
    return output.getvalue()


def google_tasks_config():
    value = os.environ.get("GOOGLE_TASKS_CLIENT_ID", "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1].strip()
    if not value:
        return "", "missing"
    if not re.fullmatch(r"[\w-]+\.apps\.googleusercontent\.com", value, flags=re.ASCII):
        return "", "invalid"
    return value, "configured"


def preview_metadata(share, canonical):
    image = canonical + "/cover.png"
    tags = {
        "og:type": "website",
        "og:site_name": "MeetingBrief",
        "og:title": share["title"],
        "og:description": DESCRIPTION,
        "og:url": canonical,
        "og:image": image,
        "og:image:type": "image/png",
        "og:image:width": str(WIDTH),
        "og:image:height": str(HEIGHT),
        "og:image:alt": share["title"] + " · MeetingBrief",
    }
    return "\n".join(
        f'<meta property="{name}" content="{html.escape(value, quote=True)}">'
        for name, value in tags.items()
    ) + '\n<meta name="twitter:card" content="summary_large_image">'


def redirect_viewer_url(code, origin):
    if not os.environ.get("VIEWER_URL", "").strip():
        return ""
    viewer = address("VIEWER_URL")
    parsed = urlsplit(viewer)
    if not parsed.hostname.endswith(".github.io") or not parsed.path.endswith("/share-viewer.html"):
        raise ValueError("VIEWER_URL must be the GitHub Pages share-viewer.html address.")
    if f"{parsed.scheme}://{parsed.netloc}" == origin:
        raise ValueError("VIEWER_URL must use a different origin.")
    return viewer + "#" + code


def opening_page(share, canonical, destination):
    title = html.escape(share["title"], quote=True)
    link = html.escape(destination, quote=True)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · MeetingBrief</title>
<link rel="icon" href="/logo.png"><link rel="stylesheet" href="/viewer.css">
{preview_metadata(share, canonical)}
<script src="/open-viewer.js" defer></script></head>
<body><main class="shell"><div id="viewer-loading" role="status">
<span class="viewer-spinner" aria-hidden="true"></span><span>Opening meeting notes…</span></div>
<a id="open-viewer" class="viewer-continue" href="{link}">Open meeting notes</a>
</main></body></html>""".encode()


def page(share, canonical, persistent_tasks=False):
    title = html.escape(share["title"], quote=True)
    metadata = preview_metadata(share, canonical)
    client_id, _ = google_tasks_config()
    if persistent_tasks:
        metadata += '\n<meta name="google-tasks-session" content="enabled">'
    elif client_id:
        metadata += f'\n<meta name="google-tasks-client-id" content="{client_id}">'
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


def tasks_bridge_page(destination):
    back = html.escape(destination, quote=True)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Add to Google Tasks · MeetingBrief</title>
<link rel="stylesheet" href="/viewer.css"><link rel="icon" href="/logo.png">
<script src="/tasks-bridge.js" defer></script></head>
<body><main class="shell task-bridge"><h1>Add to Google Tasks</h1>
<p id="task-title" dir="auto"></p><p id="task-deadline"></p>
<p id="task-status" role="status"></p>
<button class="bridge-save" id="task-confirm" type="button" hidden>Save to Google Tasks</button>
<button class="disconnect-tasks" id="task-disconnect" type="button" hidden>Disconnect Google Tasks</button>
<a href="{back}">Back to meeting notes</a></main></body></html>""".encode()


def application(environ, start_response):
    path = environ.get("PATH_INFO", "")
    method = environ.get("REQUEST_METHOD", "GET")
    headers = [("Cache-Control", "no-store"), ("X-Robots-Tag", "noindex, nofollow"),
               ("Referrer-Policy", "no-referrer"), ("X-Content-Type-Options", "nosniff"),
               ("Content-Security-Policy", "default-src 'none'; script-src 'self' https://accounts.google.com/gsi/client; style-src 'self' https://accounts.google.com/gsi/style; img-src 'self'; frame-src https://accounts.google.com/gsi/; connect-src 'self' https://accounts.google.com/gsi/ https://tasks.googleapis.com; frame-ancestors 'none'; base-uri 'none'")]

    def respond(status, content, mime="text/plain; charset=utf-8", extra_headers=()):
        start_response(status, headers + [("Access-Control-Allow-Origin", "*")] + [("Content-Type", mime), ("Content-Length", str(len(content)))] + list(extra_headers))
        return [b"" if method == "HEAD" else content]

    if path.startswith("/google-tasks/"):
        try:
            project, key, origin = read_config()
            config = tasks_oauth.settings(google_tasks_config()[0], project, origin)
            if config and path == "/google-tasks/bridge" and method in ("GET", "HEAD"):
                query = parse_qs(environ.get("QUERY_STRING", ""), max_num_fields=20)
                target = query.get("return", [""])[0]
                if not tasks_oauth.SHARE.fullmatch(target):
                    return respond("404 Not Found", error_page("Share link unavailable."), "text/html; charset=utf-8")
                code = target.removeprefix("/s/")
                destination = redirect_viewer_url(code, origin)
                if not destination or not lookup(project, key, code, metadata_only=True):
                    return respond("404 Not Found", error_page("The share link or GitHub viewer is unavailable."), "text/html; charset=utf-8")
                return respond("200 OK", tasks_bridge_page(destination), "text/html; charset=utf-8")
            if config:
                return tasks_oauth.handle(environ, respond, config,
                    lambda target: bool(lookup(project, key, target.removeprefix("/s/"), metadata_only=True)))
        except (ValueError, KeyError, OSError) as error:
            logging.warning("Google Tasks request failed: %s (status %s)", type(error).__name__, getattr(error, "code", None))
        return tasks_oauth.send_json(respond, "503 Service Unavailable", {"error": "Google Tasks is temporarily unavailable."})

    if method not in ("GET", "HEAD"):
        return respond("405 Method Not Allowed", b"Method unavailable.")
    if path == "/healthz":
        _, config = google_tasks_config()
        persistent = tasks_oauth.settings(google_tasks_config()[0], os.environ.get("SUPABASE_URL"),
                                          os.environ.get("PUBLIC_ORIGIN"))
        status = {"service": "meetingbrief-share-preview", "google_tasks_oauth": config,
                  "google_tasks_session": "configured" if persistent else "not-configured"}
        return respond("200 OK", json.dumps(status).encode(), "application/json")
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
        query = parse_qs(environ.get("QUERY_STRING", ""), max_num_fields=20)
        render_here = query.get("view") == ["render"] or "google-tasks" in query
        destination = "" if image or render_here else redirect_viewer_url(code, origin)
        info = lookup(project, key, code, metadata_only=bool(image or destination))
        if not info:
            return respond("404 Not Found", error_page("This share link has expired or has been revoked."), mime)
        if image:
            style = info.get("cover_style", "azure")
            return respond("200 OK", cover(info["title"], info.get("meeting_date_label"), style), "image/png", (
                ("Access-Control-Expose-Headers", "X-MeetingBrief-Cover-Style"),
                ("X-MeetingBrief-Cover-Style", style),
            ))
        canonical = origin + "/s/" + code
        if destination:
            return respond("200 OK", opening_page(info, canonical, destination), mime)
        persistent = bool(tasks_oauth.settings(google_tasks_config()[0], project, origin))
        return respond("200 OK", page(info, canonical, persistent), mime)
    except (ValueError, KeyError, OSError) as error:
        logging.warning("Share request failed: %s (status %s)", type(error).__name__, getattr(error, "code", None))
        return respond("503 Service Unavailable", error_page("Share preview is temporarily unavailable. Please try again shortly."), mime)
