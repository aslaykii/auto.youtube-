import hmac
import json
import os
import secrets
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from google_auth_oauthlib.flow import Flow
from google.auth.exceptions import GoogleAuthError
from oauthlib.oauth2.rfc6749.errors import OAuth2Error
import requests


HOST = "127.0.0.1"
PORT = 8765
CALLBACK_URL = f"http://localhost:{PORT}/oauth/callback"
TOKEN_PATH = Path(".local/youtube-token.json")
UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
GITHUB_ACTIONS_SETTINGS_URL = (
    "https://github.com/aslaykii/auto.youtube-/settings/secrets/actions"
)
_pending_state = None
_state_lock = threading.Lock()


def build_flow(state, environ=None):
    environ = os.environ if environ is None else environ
    client_id = environ.get("GOOGLE_CLIENT_ID")
    client_secret = environ.get("GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise ValueError(
            "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in your local "
            "environment before starting the dashboard."
        )

    return Flow.from_client_config(
        {
            "web": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [CALLBACK_URL],
            }
        },
        scopes=[UPLOAD_SCOPE],
        state=state,
        redirect_uri=CALLBACK_URL,
    )


def save_refresh_token(refresh_token, path=None):
    path = TOKEN_PATH if path is None else path
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=".youtube-token-",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump({"refresh_token": refresh_token}, temporary, indent=2)
            temporary.write("\n")
            temporary.flush()
            os.fsync(temporary.fileno())
            try:
                temporary_path.chmod(0o600)
            except OSError:
                pass
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def get_dashboard_status(environ=None, token_path=None):
    environ = os.environ if environ is None else environ
    token_path = TOKEN_PATH if token_path is None else token_path
    oauth_configured = bool(
        environ.get("GOOGLE_CLIENT_ID") and environ.get("GOOGLE_CLIENT_SECRET")
    )

    try:
        token_data = json.loads(token_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        token_status = "not_connected"
    except (OSError, json.JSONDecodeError):
        token_status = "needs_attention"
    else:
        token_status = (
            "saved"
            if (
                isinstance(token_data, dict)
                and isinstance(token_data.get("refresh_token"), str)
                and token_data.get("refresh_token")
            )
            else "needs_attention"
        )

    return {
        "oauth_configured": oauth_configured,
        "youtube_token_status": token_status,
        "github_actions": {
            "football_api_key": "manual_check",
            "automation_enabled": "manual_check",
            "settings_url": GITHUB_ACTIONS_SETTINGS_URL,
        },
    }


def _page(title, message):
    return (
        "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{title}</title><body><main><h1>{title}</h1>"
        f"<p>{message}</p><p><a href=\"/\">Back to dashboard</a></p>"
        "</main></body></html>"
    ).encode("utf-8")


class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, format_string, *args):
        return

    def _respond(self, status, body, content_type="text/html; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global _pending_state
        route = urlsplit(self.path)

        if route.path == "/":
            dashboard = Path(__file__).with_name("dashboard.html").read_bytes()
            self._respond(200, dashboard)
            return

        if route.path == "/api/status":
            body = json.dumps(get_dashboard_status()).encode("utf-8")
            self._respond(200, body, "application/json; charset=utf-8")
            return

        if route.path == "/connect":
            state = secrets.token_urlsafe(32)
            try:
                flow = build_flow(state)
            except ValueError:
                self._respond(
                    503,
                    _page(
                        "Setup required",
                        "Set the local Google OAuth environment variables, "
                        "then restart this dashboard.",
                    ),
                )
                return

            with _state_lock:
                _pending_state = state
            authorization_url, _ = flow.authorization_url(
                access_type="offline",
                include_granted_scopes="false",
                prompt="consent",
            )
            self.send_response(302)
            self.send_header("Location", authorization_url)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return

        if route.path == "/oauth/callback":
            query = parse_qs(route.query)
            returned_state = query.get("state", [""])[0]
            with _state_lock:
                expected_state = _pending_state
                _pending_state = None
            if not expected_state or not hmac.compare_digest(
                returned_state, expected_state
            ):
                self._respond(
                    400,
                    _page("Authorization failed", "The local authorization check failed."),
                )
                return

            if query.get("error"):
                self._respond(
                    400,
                    _page("Authorization not completed", "No token was saved."),
                )
                return

            try:
                flow = build_flow(expected_state)
                flow.fetch_token(authorization_response=f"{CALLBACK_URL}?{route.query}")
                refresh_token = flow.credentials.refresh_token
                if not refresh_token:
                    self._respond(
                        400,
                        _page(
                            "Reconnect required",
                            "Google did not return offline access. Try connecting again.",
                        ),
                    )
                    return
                save_refresh_token(refresh_token)
            except (
                GoogleAuthError,
                OAuth2Error,
                requests.exceptions.RequestException,
                ValueError,
                OSError,
            ):
                self._respond(
                    400,
                    _page(
                        "Authorization failed",
                        "Google authorization failed. Check the local OAuth setup "
                        "and try again.",
                    ),
                )
                return

            self._respond(
                200,
                _page(
                    "YouTube connected",
                    "The refresh token was saved only to the local ignored file "
                    ".local/youtube-token.json. It is not shown on this page.",
                ),
            )
            return

        self._respond(404, _page("Not found", "This dashboard route does not exist."))


def main():
    server = ThreadingHTTPServer((HOST, PORT), DashboardHandler)
    print(f"YouTube connection dashboard: http://localhost:{PORT}")
    print("Press Ctrl+C to stop the local server.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
