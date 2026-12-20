"""Server-side Google Tasks connection for the Render share viewer."""
import base64
import hashlib
import json
import os
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from http.cookies import SimpleCookie
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

from cryptography.fernet import Fernet, InvalidToken

SCOPE = "https://www.googleapis.com/auth/tasks"
CALLBACK = "/google-tasks/callback"
SESSION = "__Host-mb-tasks"
STATE = "__Host-mb-tasks-state"
SHARE = re.compile(r"/s/[A-Za-z0-9_-]{22}")
ID = re.compile(r"[A-Za-z0-9_-]{43}")
MAX_AGE = 30 * 24 * 3600


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def settings(client_id, project, origin):
    secret = os.environ.get("GOOGLE_TASKS_CLIENT_SECRET", "").strip()
    service_key = os.environ.get("TASKS_SUPABASE_SERVICE_ROLE_KEY", "").strip()
    encryption_key = os.environ.get("TASKS_SESSION_ENCRYPTION_KEY", "").strip()
    if not all((client_id, project, origin, secret, service_key, encryption_key)):
        return None
    try:
        cipher = Fernet(encryption_key.encode("ascii"))
    except (ValueError, UnicodeError):
        return None
    return client_id, secret, project, origin, service_key, cipher


def cookie(name, value, max_age):
    return ("Set-Cookie", f"{name}={value}; Path=/; Max-Age={max_age}; Secure; HttpOnly; SameSite=Lax")


def cookies(env):
    values = SimpleCookie()
    values.load(env.get("HTTP_COOKIE", ""))
    return {key: entry.value for key, entry in values.items()}


def send_json(respond, status, data, extra=()):
    return respond(status, json.dumps(data).encode(), "application/json", extra)


def redirect(respond, target, extra=()):
    return respond("303 See Other", b"", extra_headers=[("Location", target), *extra])


def request_json(url, method="GET", headers=None, body=None):
    request = Request(url, data=body, method=method, headers=headers or {})
    with build_opener(NoRedirect).open(request, timeout=10) as response:
        content = response.read()
        return json.loads(content) if content else None


def google_token(cfg, fields):
    client_id, secret, _, _, _, _ = cfg
    body = urlencode({"client_id": client_id, "client_secret": secret, **fields}).encode()
    return request_json("https://oauth2.googleapis.com/token", "POST", {
        "Content-Type": "application/x-www-form-urlencoded",
    }, body)


def session_db(cfg, session_id, method="GET", row=None):
    _, _, project, _, key, _ = cfg
    identifier = hashlib.sha256(session_id.encode()).hexdigest()
    url = project + "/rest/v1/meetingbrief_google_tasks_sessions"
    if method != "POST":
        url += "?id=eq." + identifier
    if method == "GET":
        url += "&select=refresh_token,expires_at&expires_at=gt." + urlencode({"v": datetime.now(timezone.utc).isoformat()})[2:]
    payload = json.dumps({"id": identifier, **row}).encode() if row else None
    return request_json(url, method, {
        "apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }, payload)


def read_session(cfg, session_id):
    if not ID.fullmatch(session_id):
        return None
    rows = session_db(cfg, session_id)
    return rows[0] if rows else None


def handle(env, respond, cfg, share_exists):
    path, method = env["PATH_INFO"], env["REQUEST_METHOD"]
    client_id, _, _, origin, _, cipher = cfg
    params = parse_qs(env.get("QUERY_STRING", ""), max_num_fields=20)
    values = cookies(env)
    session_id = values.get(SESSION, "")
    target = params.get("return", [""])[0]

    if path == "/google-tasks/connect" and method == "GET":
        if not SHARE.fullmatch(target) or not share_exists(target):
            return send_json(respond, "404 Not Found", {"error": "Share link unavailable."})
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        bridge = params.get("bridge") == ["1"]
        pending = cipher.encrypt(json.dumps([state, verifier, target, bridge]).encode()).decode()
        google = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
            "client_id": client_id, "redirect_uri": origin + CALLBACK, "response_type": "code",
            "scope": SCOPE, "access_type": "offline", "prompt": "consent select_account", "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256",
        })
        return redirect(respond, google, [cookie(STATE, pending, 600)])

    if path == CALLBACK and method == "GET":
        clear_state = cookie(STATE, "", 0)
        try:
            state, verifier, target, *options = json.loads(cipher.decrypt(values.get(STATE, "").encode(), ttl=600))
            if not SHARE.fullmatch(target) or not secrets.compare_digest(params.get("state", [""])[0], state):
                raise ValueError("State mismatch")
        except (InvalidToken, ValueError, TypeError):
            return send_json(respond, "400 Bad Request", {"error": "Google sign-in expired. Reopen the shared link."}, [clear_state])
        def outcome(result):
            if options and options[0] is True:
                return "/google-tasks/bridge?" + urlencode({"return": target, "google-tasks": result})
            return target + "?google-tasks=" + result

        if not params.get("code"):
            return redirect(respond, outcome("cancelled"), [clear_state])
        try:
            tokens = google_token(cfg, {"code": params["code"][0], "code_verifier": verifier,
                "grant_type": "authorization_code", "redirect_uri": origin + CALLBACK})
            if SCOPE not in tokens.get("scope", "").split() or not tokens.get("refresh_token"):
                return redirect(respond, outcome("denied"), [clear_state])
            new_id = secrets.token_urlsafe(32)
            session_db(cfg, new_id, "POST", {
                "refresh_token": cipher.encrypt(tokens["refresh_token"].encode()).decode(),
                "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=MAX_AGE)).isoformat(),
            })
            if ID.fullmatch(session_id):
                session_db(cfg, session_id, "DELETE")
        except (OSError, ValueError):
            return redirect(respond, outcome("unavailable"), [clear_state])
        return redirect(respond, outcome("connected"), [clear_state, cookie(SESSION, new_id, MAX_AGE)])

    if path == "/google-tasks/session" and method == "GET":
        return send_json(respond, "200 OK", {"connected": bool(read_session(cfg, session_id))})

    if method != "POST" or env.get("HTTP_ORIGIN") != origin:
        return send_json(respond, "403 Forbidden", {"error": "Request origin could not be verified."})
    row = read_session(cfg, session_id)
    if path == "/google-tasks/disconnect":
        if row:
            session_db(cfg, session_id, "DELETE")
        return send_json(respond, "200 OK", {"connected": False}, [cookie(SESSION, "", 0)])
    if path != "/google-tasks/add":
        return send_json(respond, "404 Not Found", {"error": "Action unavailable."})
    if not row:
        return send_json(respond, "401 Unauthorized", {"error": "Connect Google Tasks first."}, [cookie(SESSION, "", 0)])
    if not SHARE.fullmatch(target) or not share_exists(target):
        return send_json(respond, "404 Not Found", {"error": "Share link unavailable."})
    try:
        length = int(env.get("CONTENT_LENGTH") or 0)
        if not 0 < length <= 8192 or env.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
            raise ValueError("Invalid request size")
        item = json.loads(env["wsgi.input"].read(length))
        title = item["title"].strip()
        if not title or len(title) > 1024:
            raise ValueError("Invalid title")
        body = {"title": title}
        if item.get("day"):
            body["due"] = date.fromisoformat(item["day"]).isoformat() + "T00:00:00.000Z"
    except (KeyError, TypeError, AttributeError, ValueError):
        return send_json(respond, "400 Bad Request", {"error": "Invalid task title or deadline."})
    try:
        refresh = cipher.decrypt(row["refresh_token"].encode()).decode()
        tokens = google_token(cfg, {"refresh_token": refresh, "grant_type": "refresh_token"})
    except InvalidToken:
        session_db(cfg, session_id, "DELETE")
        return send_json(respond, "401 Unauthorized", {"error": "Connect Google Tasks again."}, [cookie(SESSION, "", 0)])
    except HTTPError as error:
        info = json.loads(error.read(4096)) if error.code == 400 else {}
        if info.get("error") != "invalid_grant":
            raise
        session_db(cfg, session_id, "DELETE")
        return send_json(respond, "401 Unauthorized", {"error": "Connect Google Tasks again."}, [cookie(SESSION, "", 0)])
    result = request_json("https://tasks.googleapis.com/tasks/v1/lists/@default/tasks", "POST", {
        "Authorization": "Bearer " + tokens["access_token"], "Content-Type": "application/json",
    }, json.dumps(body).encode())
    if not result.get("id"):
        return send_json(respond, "502 Bad Gateway", {"error": "Google Tasks could not confirm the save."})
    return send_json(respond, "200 OK", {"saved": True})
