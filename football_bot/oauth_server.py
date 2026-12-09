import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import threading
import time
import webbrowser
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from google_auth_oauthlib.flow import Flow
from google.auth.exceptions import GoogleAuthError
from oauthlib.oauth2.rfc6749.errors import OAuth2Error
import requests


LOCAL_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
GITHUB_ACTIONS_SETTINGS_URL = (
    "https://github.com/aslaykii/auto.youtube-/settings/secrets/actions"
)
SESSION_COOKIE = "football_dashboard_session"
STATE_COOKIE = "football_dashboard_oauth_state"
SESSION_MAX_AGE = 12 * 60 * 60
STATE_MAX_AGE = 10 * 60
TRANSFER_MAX_AGE = 10 * 60
MAX_FORM_BYTES = 8192
MAX_CONFIG_BYTES = 8192
_pending_transfers = {}
_completed_transfers = set()
_transfer_lock = threading.Lock()
_oauth_config_lock = threading.Lock()
_oauth_configuration = None
_local_signing_secret = secrets.token_bytes(32)


@dataclass(frozen=True)
class PendingTransfer:
    refresh_token: str
    csrf_token: str
    expires_at: float


def is_render_hosted(environ=None):
    environ = os.environ if environ is None else environ
    return bool(environ.get("RENDER_EXTERNAL_URL") or environ.get("RENDER"))


def get_port(environ=None):
    environ = os.environ if environ is None else environ
    try:
        port = int(environ.get("PORT", DEFAULT_PORT))
    except (TypeError, ValueError) as error:
        raise ValueError("PORT must be a valid TCP port.") from error
    if not 1 <= port <= 65535:
        raise ValueError("PORT must be a valid TCP port.")
    return port


def get_public_base_url(environ=None):
    environ = os.environ if environ is None else environ
    configured_url = environ.get("PUBLIC_BASE_URL") or environ.get(
        "RENDER_EXTERNAL_URL"
    )
    if not configured_url:
        if is_render_hosted(environ):
            raise ValueError(
                "Set PUBLIC_BASE_URL or use Render's RENDER_EXTERNAL_URL."
            )
        return f"http://localhost:{get_port(environ)}"

    parsed = urlsplit(configured_url)
    try:
        parsed.port
    except ValueError as error:
        raise ValueError("PUBLIC_BASE_URL must be an HTTP(S) origin.") from error
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("PUBLIC_BASE_URL must be an HTTP(S) origin.")
    if is_render_hosted(environ) and parsed.scheme != "https":
        raise ValueError("Render must use an HTTPS public base URL.")
    return f"{parsed.scheme}://{parsed.netloc}"


def get_oauth_redirect_uri(environ=None):
    environ = os.environ if environ is None else environ
    redirect_uri = environ.get("OAUTH_REDIRECT_URI") or (
        f"{get_public_base_url(environ)}/oauth/callback"
    )
    parsed = urlsplit(redirect_uri)
    try:
        parsed.port
    except ValueError as error:
        raise ValueError("OAUTH_REDIRECT_URI must be a valid callback URL.") from error
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path != "/oauth/callback"
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("OAUTH_REDIRECT_URI must end at /oauth/callback.")
    if is_render_hosted(environ) and parsed.scheme != "https":
        raise ValueError("Render OAuth redirects must use HTTPS.")
    return redirect_uri


def get_server_address(environ=None):
    environ = os.environ if environ is None else environ
    host = "0.0.0.0" if is_render_hosted(environ) else LOCAL_HOST
    return host, get_port(environ)


def dashboard_auth_configured(environ=None):
    environ = os.environ if environ is None else environ
    password = environ.get("DASHBOARD_PASSWORD", "")
    signing_secret = environ.get("DASHBOARD_SESSION_SECRET", "")
    return len(password) >= 24 and len(signing_secret) >= 32


def _session_signing_secret(environ=None):
    environ = os.environ if environ is None else environ
    return environ.get("DASHBOARD_SESSION_SECRET", "").encode("utf-8")


def _encode_payload(payload):
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_payload(encoded):
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding).decode("utf-8")


def _signature(payload, environ=None):
    secret = _session_signing_secret(environ) or _local_signing_secret
    return hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _constant_time_text_equal(left, right):
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def _session_cookie_value(session_id, environ=None, now=None):
    issued_at = int(time.time() if now is None else now)
    payload = f"{session_id}|{issued_at}"
    return f"{_encode_payload(payload)}.{_signature(payload, environ)}"


def _read_session_cookie(cookie_value, environ=None, now=None):
    if not dashboard_auth_configured(environ) or not cookie_value:
        return None
    try:
        encoded_payload, supplied_signature = cookie_value.rsplit(".", 1)
        payload = _decode_payload(encoded_payload)
        session_id, issued_text = payload.split("|", 1)
        issued_at = int(issued_text)
    except (ValueError, UnicodeDecodeError):
        return None

    expected_signature = _signature(payload, environ)
    current_time = int(time.time() if now is None else now)
    if not _constant_time_text_equal(supplied_signature, expected_signature):
        return None
    if not session_id or issued_at > current_time + 60:
        return None
    if current_time - issued_at > SESSION_MAX_AGE:
        return None
    return session_id


def _state_cookie_value(session_id, state, environ=None, now=None):
    issued_at = int(time.time() if now is None else now)
    payload = f"{session_id}|{issued_at}|{state}"
    return f"{_encode_payload(payload)}.{_signature(payload, environ)}"


def _verify_state_cookie(cookie_value, session_id, returned_state, environ=None):
    if not cookie_value or not session_id or not returned_state:
        return False
    try:
        encoded_payload, supplied_signature = cookie_value.rsplit(".", 1)
        payload = _decode_payload(encoded_payload)
        cookie_session_id, issued_text, cookie_state = payload.split("|", 2)
        issued_at = int(issued_text)
    except (ValueError, UnicodeDecodeError):
        return False

    expected_signature = _signature(payload, environ)
    now = int(time.time())
    return (
        _constant_time_text_equal(supplied_signature, expected_signature)
        and _constant_time_text_equal(cookie_session_id, session_id)
        and _constant_time_text_equal(cookie_state, returned_state)
        and 0 <= now - issued_at <= STATE_MAX_AGE
    )


def _action_csrf_token(session_id, purpose, environ=None):
    payload = f"{session_id}|{purpose}"
    return _signature(payload, environ)


def _secure_cookie(environ=None):
    try:
        return urlsplit(get_public_base_url(environ)).scheme == "https"
    except ValueError:
        return False


def _cookie_header(name, value, environ=None, max_age=None):
    attributes = [f"{name}={value}", "Path=/", "HttpOnly"]
    attributes.append("SameSite=Lax")
    if _secure_cookie(environ):
        attributes.append("Secure")
    if max_age is not None:
        attributes.append(f"Max-Age={max_age}")
    return "; ".join(attributes)


def _clear_cookie_header(name, environ=None):
    return _cookie_header(name, "", environ, max_age=0)


def build_flow(state, environ=None):
    environ = os.environ if environ is None else environ
    with _oauth_config_lock:
        configured = _oauth_configuration
    client_id = configured[0] if configured else environ.get("GOOGLE_CLIENT_ID")
    client_secret = configured[1] if configured else environ.get(
        "GOOGLE_CLIENT_SECRET"
    )
    if not client_id or not client_secret:
        raise ValueError("Google OAuth client configuration is missing.")

    redirect_uri = get_oauth_redirect_uri(environ)
    return Flow.from_client_config(
        {
            "web": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri],
            }
        },
        scopes=[UPLOAD_SCOPE],
        state=state,
        redirect_uri=redirect_uri,
    )


def set_oauth_configuration(client_id, client_secret):
    global _oauth_configuration
    client_id = client_id.strip()
    if not client_id or not client_secret.strip():
        raise ValueError("Both Google OAuth credentials are required.")
    with _oauth_config_lock:
        _oauth_configuration = (client_id, client_secret)


def has_oauth_configuration(environ=None):
    environ = os.environ if environ is None else environ
    with _oauth_config_lock:
        configured = _oauth_configuration
    return bool(
        configured
        or (
            environ.get("GOOGLE_CLIENT_ID")
            and environ.get("GOOGLE_CLIENT_SECRET")
        )
    )


def _pending_transfer_status(session_id):
    if not session_id:
        return False
    with _transfer_lock:
        transfer = _pending_transfers.get(session_id)
        if transfer is None:
            return False
        if transfer.expires_at <= time.time():
            del _pending_transfers[session_id]
            return False
        return True


def _transfer_status(session_id):
    if _pending_transfer_status(session_id):
        return "awaiting_transfer"
    with _transfer_lock:
        return "transferred" if session_id in _completed_transfers else "not_connected"


def _expire_pending_transfer(session_id, csrf_token):
    with _transfer_lock:
        transfer = _pending_transfers.get(session_id)
        if (
            transfer
            and transfer.expires_at <= time.time()
            and _constant_time_text_equal(transfer.csrf_token, csrf_token)
        ):
            del _pending_transfers[session_id]


def _pending_transfer_csrf(session_id):
    with _transfer_lock:
        transfer = _pending_transfers.get(session_id)
        if transfer is None:
            return ""
        if transfer.expires_at <= time.time():
            del _pending_transfers[session_id]
            return ""
        return transfer.csrf_token


def get_dashboard_status(environ=None, session_id=None):
    environ = os.environ if environ is None else environ
    oauth_configured = has_oauth_configuration(environ)
    token_status = _transfer_status(session_id)

    return {
        "oauth_configured": oauth_configured,
        "render_hosted": is_render_hosted(environ),
        "oauth_redirect_uri": get_oauth_redirect_uri(environ),
        "youtube_token_status": token_status,
        "github_actions": {
            "football_api_key": "manual_check",
            "automation_enabled": "manual_check",
            "settings_url": GITHUB_ACTIONS_SETTINGS_URL,
        },
    }


def _page(title, message, body=None):
    safe_title = html.escape(title)
    safe_message = html.escape(message)
    content = body if body is not None else f"<p>{safe_message}</p>"
    return (
        "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{safe_title}</title><body><main><h1>{safe_title}</h1>"
        f"{content}<p><a href=\"/\">Back to dashboard</a></p>"
        "</main></body></html>"
    ).encode("utf-8")


def _login_page(message=""):
    safe_message = (
        f"<p role=\"alert\">{html.escape(message)}</p>" if message else ""
    )
    body = (
        f"{safe_message}<form method=\"post\" action=\"/login\">"
        "<label for=\"password\">Dashboard password</label>"
        "<input id=\"password\" name=\"password\" type=\"password\" "
        "autocomplete=\"current-password\" required>"
        "<button type=\"submit\">Sign in</button></form>"
    )
    return _page("Owner sign in", "", body)


def _transfer_reveal_form(csrf_token):
    safe_token = html.escape(csrf_token, quote=True)
    return (
        '<form method="post" action="/token/reveal">'
        f'<input type="hidden" name="csrf" value="{safe_token}">'
        '<button class="button" type="submit">Reveal refresh token once</button>'
        "</form>"
    )


def _token_reveal_page(refresh_token):
    safe_token = html.escape(refresh_token)
    body = (
        "<p>This is shown only because you clicked reveal. Copy it now into "
        "the GitHub Actions repository secret "
        "<code>YOUTUBE_REFRESH_TOKEN</code>. The server has erased its "
        "temporary copy; this page is not cached.</p>"
        f"<textarea id=\"refresh-token\" rows=\"5\" cols=\"72\" readonly autocomplete=\"off\" "
        f"autocapitalize=\"off\" spellcheck=\"false\">{safe_token}</textarea>"
        '<button type="button" id="copy-token">Copy token</button>'
        "<p>Do not share this value or save it in the repository. If it is "
        "lost, reconnect YouTube to request a new token.</p>"
        "<script>"
        "document.querySelector('#copy-token').addEventListener('click',"
        "async()=>{const token=document.querySelector('#refresh-token');"
        "token.select();try{await navigator.clipboard.writeText(token.value);"
        "document.querySelector('#copy-token').textContent='Copied';}"
        "catch{document.execCommand('copy');"
        "document.querySelector('#copy-token').textContent='Copied';}});"
        "</script>"
    )
    return _page("One-time refresh token", "", body)


class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, format_string, *args):
        return

    def _respond(
        self,
        status,
        body,
        content_type="text/html; charset=utf-8",
        headers=(),
    ):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
        )
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location, headers=()):
        self._respond(
            303,
            b"",
            content_type="text/plain; charset=utf-8",
            headers=(("Location", location), *headers),
        )

    def _cookie(self, name):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        morsel = cookie.get(name)
        return morsel.value if morsel else ""

    def _session_id(self):
        return _read_session_cookie(self._cookie(SESSION_COOKIE))

    def _require_session(self, callback=False):
        if not is_render_hosted():
            return "local"
        if not dashboard_auth_configured():
            self._respond(
                503,
                _page(
                    "Dashboard unavailable",
                    "Set a strong DASHBOARD_PASSWORD and DASHBOARD_SESSION_SECRET "
                    "in the service environment.",
                ),
            )
            return None
        session_id = self._session_id()
        if session_id:
            return session_id
        if callback:
            self._respond(
                401,
                _page(
                    "Sign in again",
                    "The owner session expired. Sign in and restart YouTube "
                    "authorization.",
                ),
            )
        else:
            self._redirect("/login")
        return None

    def _read_form(self):
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if content_length < 0 or content_length > MAX_FORM_BYTES:
            return None
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip()
        if content_type != "application/x-www-form-urlencoded":
            return None
        try:
            body = self.rfile.read(content_length).decode("utf-8")
        except (UnicodeDecodeError, OSError):
            return None
        try:
            return parse_qs(body, keep_blank_values=True, max_num_fields=16)
        except ValueError:
            return None

    def _read_json(self):
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if content_length < 0 or content_length > MAX_CONFIG_BYTES:
            return None
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip()
        if content_type != "application/json":
            return None
        try:
            payload = json.loads(self.rfile.read(content_length))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            return None
        if not isinstance(payload, dict):
            return None
        if set(payload) != {"client_id", "client_secret"}:
            return None
        if not all(isinstance(value, str) for value in payload.values()):
            return None
        return payload

    def _is_same_origin_request(self):
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "")
        if not origin or not host:
            return False
        try:
            parsed_origin = urlsplit(origin)
        except ValueError:
            return False
        if (
            parsed_origin.username
            or parsed_origin.password
            or parsed_origin.path
            or parsed_origin.query
            or parsed_origin.fragment
        ):
            return False

        if is_render_hosted():
            try:
                expected_origin = urlsplit(get_public_base_url())
            except ValueError:
                return False
            return (
                parsed_origin.scheme == "https"
                and parsed_origin.netloc.casefold() == expected_origin.netloc.casefold()
                and host.casefold() == expected_origin.netloc.casefold()
            )

        parsed_host = urlsplit(f"//{host}")
        try:
            actual_port = self.server.server_address[1]
            origin_port = parsed_origin.port
            host_port = parsed_host.port
        except ValueError:
            return False
        return (
            parsed_origin.scheme == "http"
            and parsed_origin.netloc.casefold() == host.casefold()
            and parsed_host.hostname in ("localhost", "127.0.0.1")
            and parsed_host.path == ""
            and host_port == actual_port
            and origin_port == actual_port
        )

    def _require_same_origin(self):
        if self._is_same_origin_request():
            return True
        self._respond(
            403,
            _page(
                "Request blocked",
                "This request must come from the local dashboard page.",
            ),
        )
        return False

    def _clear_state_cookie(self):
        return (
            "Set-Cookie",
            _clear_cookie_header(STATE_COOKIE),
        )

    def _handle_oauth_callback(self, parameters, session_id):
        returned_state = parameters.get("state", [""])[0]
        state_cookie = self._cookie(STATE_COOKIE)
        valid_state = _verify_state_cookie(
            state_cookie,
            session_id,
            returned_state,
        )
        clear_state = self._clear_state_cookie()
        if not valid_state:
            self._respond(
                400,
                _page("Authorization failed", "The authorization state check failed."),
                headers=(clear_state,),
            )
            return

        if parameters.get("error"):
            self._respond(
                400,
                _page("Authorization not completed", "No token was saved."),
                headers=(clear_state,),
            )
            return

        try:
            flow = build_flow(returned_state)
            response_parameters = {
                key: values[0]
                for key, values in parameters.items()
                if values
            }
            authorization_response = (
                f"{get_oauth_redirect_uri()}?"
                f"{urlencode(response_parameters)}"
            )
            flow.fetch_token(authorization_response=authorization_response)
            refresh_token = flow.credentials.refresh_token
            if not refresh_token:
                self._respond(
                    400,
                    _page(
                        "Reconnect required",
                        "Google did not return offline access. Try connecting again.",
                    ),
                    headers=(clear_state,),
                )
                return

            csrf_token = secrets.token_urlsafe(32)
            transfer = PendingTransfer(
                refresh_token=refresh_token,
                csrf_token=csrf_token,
                expires_at=time.time() + TRANSFER_MAX_AGE,
            )
            with _transfer_lock:
                _pending_transfers[session_id] = transfer
                _completed_transfers.discard(session_id)
            expiry_timer = threading.Timer(
                TRANSFER_MAX_AGE,
                _expire_pending_transfer,
                args=(session_id, csrf_token),
            )
            expiry_timer.daemon = True
            expiry_timer.start()
        except (
            GoogleAuthError,
            OAuth2Error,
            requests.exceptions.RequestException,
            ValueError,
            OSError,
        ):
            body = _page(
                "Authorization failed",
                "Google authorization failed. Check the OAuth setup and try again.",
            )
            self._respond(400, body, headers=(clear_state,))
            return

        self._redirect("/", headers=(clear_state,))

    def do_GET(self):
        route = urlsplit(self.path)

        if route.path == "/healthz":
            self._respond(
                200,
                b"{\"status\":\"ok\"}",
                "application/json; charset=utf-8",
            )
            return

        if route.path == "/login":
            self._respond(200, _login_page())
            return

        if route.path == "/connect":
            session_id = self._require_session()
            if not session_id:
                return
            state = secrets.token_urlsafe(32)
            try:
                flow = build_flow(state)
                authorization_options = {
                    "access_type": "offline",
                    "include_granted_scopes": "false",
                    "prompt": "consent",
                }
                authorization_url, returned_state = flow.authorization_url(
                    **authorization_options
                )
            except (GoogleAuthError, OAuth2Error, ValueError):
                self._respond(
                    503,
                    _page(
                        "Setup required",
                        "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in the "
                        "service environment before connecting YouTube.",
                    ),
                )
                return

            state_cookie = _cookie_header(
                STATE_COOKIE,
                _state_cookie_value(session_id, returned_state),
                max_age=STATE_MAX_AGE,
            )
            self._redirect(
                authorization_url,
                headers=(("Set-Cookie", state_cookie),),
            )
            return

        if route.path == "/oauth/callback":
            session_id = self._require_session(callback=True)
            if not session_id:
                return
            try:
                parameters = parse_qs(route.query, max_num_fields=16)
            except ValueError:
                self._respond(
                    400,
                    _page("Authorization failed", "The authorization response was invalid."),
                    headers=(self._clear_state_cookie(),),
                )
                return
            self._handle_oauth_callback(parameters, session_id)
            return

        if route.path == "/token/reveal":
            session_id = self._require_session()
            if not session_id:
                return
            self._respond(
                405,
                _page("Method not allowed", "Submit the one-time reveal form."),
                headers=(("Allow", "POST"),),
            )
            return

        if route.path != "/" and route.path != "/api/status":
            self._respond(404, _page("Not found", "This dashboard route does not exist."))
            return

        session_id = self._require_session()
        if not session_id:
            return

        if route.path == "/":
            dashboard = Path(__file__).with_name("dashboard.html").read_text(
                encoding="utf-8"
            )
            if is_render_hosted():
                logout_csrf = html.escape(
                    _action_csrf_token(session_id, "logout"),
                    quote=True,
                )
                logout_form = (
                    '<form method="post" action="/logout">'
                    f'<input type="hidden" name="csrf" value="{logout_csrf}">'
                    '<button class="button secondary" type="submit">Sign out</button>'
                    "</form>"
                )
            else:
                logout_form = ""
            transfer_csrf = _pending_transfer_csrf(session_id)
            transfer_form = (
                _transfer_reveal_form(transfer_csrf)
                if transfer_csrf
                else ""
            )
            if transfer_form:
                transfer_form = (
                    '<div class="notice"><p>Refresh token transfer is ready. '
                    "Reveal it once and copy it to GitHub Actions.</p></div>"
                    f'<div class="actions">{transfer_form}</div>'
                )
            dashboard = dashboard.replace("__LOGOUT_FORM__", logout_form)
            dashboard = dashboard.replace("__TRANSFER_FORM__", transfer_form)
            self._respond(200, dashboard.encode("utf-8"))
            return

        status = get_dashboard_status(session_id=session_id)
        body = json.dumps(status).encode("utf-8")
        self._respond(200, body, "application/json; charset=utf-8")

    def do_POST(self):
        route = urlsplit(self.path)

        if not self._require_same_origin():
            return

        if route.path == "/api/oauth-config":
            if is_render_hosted():
                self._respond(
                    404,
                    _page("Not found", "Credential setup is available only locally."),
                )
                return
            payload = self._read_json()
            if payload is None:
                self._respond(
                    400,
                    _page("Setup incomplete", "Enter a valid Google Client ID and Secret."),
                )
                return
            try:
                set_oauth_configuration(
                    payload["client_id"],
                    payload["client_secret"],
                )
            except ValueError:
                self._respond(
                    400,
                    _page("Setup incomplete", "Both Google OAuth credentials are required."),
                )
                return
            self._respond(
                200,
                b'{"ok":true}',
                "application/json; charset=utf-8",
            )
            return

        if route.path == "/login":
            if not dashboard_auth_configured():
                self._respond(
                    503,
                    _login_page(
                        "Set DASHBOARD_PASSWORD (at least 24 characters) and "
                        "DASHBOARD_SESSION_SECRET (at least 32 characters) "
                        "in the service environment."
                    ),
                )
                return
            form = self._read_form()
            if form is None:
                self._respond(400, _login_page("Invalid sign-in request."))
                return
            supplied = form.get("password", [""])[0]
            expected = os.environ["DASHBOARD_PASSWORD"]
            if not _constant_time_text_equal(supplied, expected):
                self._respond(401, _login_page("Incorrect dashboard password."))
                return
            session_id = secrets.token_urlsafe(32)
            cookie = _cookie_header(
                SESSION_COOKIE,
                _session_cookie_value(session_id),
                max_age=SESSION_MAX_AGE,
            )
            self._redirect("/", headers=(("Set-Cookie", cookie),))
            return

        if route.path == "/oauth/callback":
            session_id = self._require_session(callback=True)
            if not session_id:
                return
            self._respond(
                405,
                _page("Method not allowed", "Use the authorization redirect."),
                headers=(("Allow", "GET"),),
            )
            return

        if route.path == "/token/reveal":
            session_id = self._require_session()
            if not session_id:
                return
            form = self._read_form()
            supplied_csrf = form.get("csrf", [""])[0] if form else ""
            with _transfer_lock:
                transfer = _pending_transfers.get(session_id)
                if transfer and transfer.expires_at <= time.time():
                    del _pending_transfers[session_id]
                    transfer = None
                if (
                    transfer
                    and _constant_time_text_equal(supplied_csrf, transfer.csrf_token)
                ):
                    del _pending_transfers[session_id]
                    _completed_transfers.add(session_id)
                    refresh_token = transfer.refresh_token
                else:
                    refresh_token = None
            if not refresh_token:
                self._respond(
                    410,
                    _page(
                        "Transfer expired",
                        "No refresh token is waiting. Reconnect YouTube and try again.",
                    ),
                )
                return
            self._respond(200, _token_reveal_page(refresh_token))
            return

        if route.path == "/logout":
            session_id = self._require_session()
            if not session_id:
                return
            form = self._read_form()
            supplied_csrf = form.get("csrf", [""])[0] if form else ""
            expected_csrf = _action_csrf_token(session_id, "logout")
            if not _constant_time_text_equal(supplied_csrf, expected_csrf):
                self._respond(403, _page("Request denied", "The sign-out check failed."))
                return
            with _transfer_lock:
                _pending_transfers.pop(session_id, None)
                _completed_transfers.discard(session_id)
            self._redirect(
                "/login",
                headers=(
                    ("Set-Cookie", _clear_cookie_header(SESSION_COOKIE)),
                    ("Set-Cookie", _clear_cookie_header(STATE_COOKIE)),
                ),
            )
            return

        self._respond(404, _page("Not found", "This dashboard route does not exist."))


def main(open_browser=False):
    if is_render_hosted() and not dashboard_auth_configured():
        raise RuntimeError(
            "Configure DASHBOARD_PASSWORD and DASHBOARD_SESSION_SECRET before "
            "starting the hosted dashboard."
        )
    address = get_server_address()
    public_base_url = get_public_base_url()
    get_oauth_redirect_uri()
    try:
        server = ThreadingHTTPServer(address, DashboardHandler)
    except OSError:
        raise RuntimeError(
            f"Could not start the dashboard at {public_base_url}; the port may "
            "already be in use. Close the other dashboard window and try again."
        ) from None
    print(f"YouTube connection dashboard listening at {public_base_url}")
    if open_browser:
        browser_timer = threading.Timer(
            1,
            webbrowser.open,
            args=(public_base_url,),
        )
        browser_timer.daemon = True
        browser_timer.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
