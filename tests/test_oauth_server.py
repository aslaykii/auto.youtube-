import contextlib
import http.client
import io
import json
import os
import re
import tempfile
import threading
import unittest
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from unittest.mock import Mock, patch

from football_bot import oauth_server
from football_bot.oauth_server import (
    DashboardHandler,
    UPLOAD_SCOPE,
    build_flow,
    get_oauth_redirect_uri,
    get_public_base_url,
    get_server_address,
)


def request_local_dashboard(path, method="GET", headers=None, body=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        connection = http.client.HTTPConnection(*server.server_address)
        request_headers = dict(headers or {})
        if method.upper() == "POST":
            hosted_url = os.environ.get("RENDER_EXTERNAL_URL")
            if hosted_url:
                hosted_origin = hosted_url.rstrip("/")
                hosted_host = hosted_origin.split("://", 1)[1]
                request_headers.setdefault("Host", hosted_host)
                request_headers.setdefault("Origin", hosted_origin)
            else:
                local_host = f"127.0.0.1:{server.server_address[1]}"
                request_headers.setdefault("Host", local_host)
                request_headers.setdefault("Origin", f"http://{local_host}")
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        result = (
            response.status,
            response.read(),
            dict(response.getheaders()),
        )
        connection.close()
        return result
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def cookie_pair(headers, name):
    cookie = SimpleCookie()
    cookie.load(headers["Set-Cookie"])
    return f"{name}={cookie[name].value}"


def combined_cookie(*pairs):
    return "; ".join(pairs)


class OAuthServerTests(unittest.TestCase):
    def setUp(self):
        self.password = "test-dashboard-password-value-long"
        self.session_secret = "test-session-signing-secret-value-at-least-32"
        self.render_environment = {
            "RENDER_EXTERNAL_URL": "https://football-dashboard.onrender.com",
            "DASHBOARD_PASSWORD": self.password,
            "DASHBOARD_SESSION_SECRET": self.session_secret,
            "GOOGLE_CLIENT_ID": "test-client-id",
            "GOOGLE_CLIENT_SECRET": "test-client-secret",
        }
        with oauth_server._transfer_lock:
            oauth_server._pending_transfers.clear()
            oauth_server._completed_transfers.clear()
        with oauth_server._oauth_config_lock:
            oauth_server._oauth_configuration = None

    def _login(self):
        body = urlencode({"password": self.password})
        status, _, headers = request_local_dashboard(
            "/login",
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body=body,
        )
        self.assertEqual(status, 303)
        return cookie_pair(headers, oauth_server.SESSION_COOKIE)

    def _start_render_oauth(self, flow):
        session_cookie = self._login()
        with patch.object(oauth_server, "build_flow", return_value=flow):
            status, _, headers = request_local_dashboard(
                "/connect",
                headers={"Cookie": session_cookie},
            )
        self.assertEqual(status, 303)
        state_cookie = cookie_pair(headers, oauth_server.STATE_COOKIE)
        return session_cookie, state_cookie, headers

    def test_dashboard_and_oauth_start_deny_unauthenticated_requests(self):
        with patch.dict(os.environ, self.render_environment, clear=True):
            for path in ("/", "/api/status", "/connect", "/token/reveal"):
                with self.subTest(path=path):
                    status, _, headers = request_local_dashboard(path)
                    self.assertEqual(status, 303)
                    self.assertEqual(headers["Location"], "/login")

            status, body, _ = request_local_dashboard("/oauth/callback")

        self.assertEqual(status, 401)
        self.assertIn(b"Sign in again", body)

    def test_login_sets_secure_signed_session_and_dashboard_is_protected(self):
        with patch.dict(os.environ, self.render_environment, clear=True):
            login_page_status, login_page, _ = request_local_dashboard("/login")
            login_body = urlencode({"password": self.password})
            sign_in_status, _, sign_in_headers = request_local_dashboard(
                "/login",
                method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                body=login_body,
            )
            login_cookie = cookie_pair(
                sign_in_headers,
                oauth_server.SESSION_COOKIE,
            )
            status, body, headers = request_local_dashboard(
                "/",
                headers={"Cookie": login_cookie},
            )

        self.assertEqual(login_page_status, 200)
        self.assertIn(b"Owner sign in", login_page)
        self.assertEqual(sign_in_status, 303)
        self.assertEqual(status, 200)
        self.assertNotIn(b"__LOGOUT_FORM__", body)
        self.assertNotIn(b"__TRANSFER_FORM__", body)
        self.assertIn(b"Sign out", body)
        self.assertIn("HttpOnly", sign_in_headers["Set-Cookie"])
        self.assertIn("Secure", sign_in_headers["Set-Cookie"])
        self.assertIn("SameSite=Lax", sign_in_headers["Set-Cookie"])
        self.assertNotIn(self.password.encode(), body)
        self.assertNotIn(b"test-client-secret", body)

    def test_bad_password_does_not_create_a_session(self):
        with patch.dict(os.environ, self.render_environment, clear=True):
            status, body, headers = request_local_dashboard(
                "/login",
                method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                body=urlencode({"password": "wrong-password"}),
            )

        self.assertEqual(status, 401)
        self.assertIn(b"Incorrect dashboard password", body)
        self.assertNotIn("Set-Cookie", headers)
        self.assertNotIn(b"wrong-password", body)

    @patch("football_bot.oauth_server.Flow.from_client_config")
    def test_build_flow_uses_configured_render_callback(self, from_client_config):
        environment = {
            "GOOGLE_CLIENT_ID": "test-client-id",
            "GOOGLE_CLIENT_SECRET": "test-client-secret",
            "RENDER_EXTERNAL_URL": "https://football-dashboard.onrender.com",
        }
        build_flow("oauth-state", environment)

        self.assertEqual(
            from_client_config.call_args.kwargs["redirect_uri"],
            "https://football-dashboard.onrender.com/oauth/callback",
        )
        self.assertEqual(
            from_client_config.call_args.kwargs["scopes"],
            [UPLOAD_SCOPE],
        )

    def test_explicit_public_base_and_redirect_uri_are_supported(self):
        environment = {
            "RENDER": "true",
            "PUBLIC_BASE_URL": "https://youtube.example.com",
            "OAUTH_REDIRECT_URI": "https://youtube.example.com/oauth/callback",
            "PORT": "10000",
        }

        self.assertEqual(
            get_public_base_url(environment),
            "https://youtube.example.com",
        )
        self.assertEqual(
            get_oauth_redirect_uri(environment),
            "https://youtube.example.com/oauth/callback",
        )
        self.assertEqual(get_server_address(environment), ("0.0.0.0", 10000))

    def test_render_requires_https_callback_and_valid_port(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            get_oauth_redirect_uri(
                {
                    "RENDER": "true",
                    "PUBLIC_BASE_URL": "http://dashboard.example.com",
                }
            )
        with self.assertRaisesRegex(ValueError, "TCP port"):
            get_server_address({"PORT": "70000"})

    @patch("football_bot.oauth_server.ThreadingHTTPServer")
    def test_local_dashboard_still_starts_before_oauth_is_configured(self, server_class):
        server = server_class.return_value
        with patch.dict(os.environ, {}, clear=True):
            oauth_server.main()

        server_class.assert_called_once_with(
            ("127.0.0.1", 8765),
            DashboardHandler,
        )
        server.serve_forever.assert_called_once_with()
        server.server_close.assert_called_once_with()

    def test_local_server_can_open_dashboard_in_browser(self):
        server = Mock()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(
                oauth_server,
                "ThreadingHTTPServer",
                return_value=server,
            ),
            patch("football_bot.oauth_server.threading.Timer") as timer,
            patch("football_bot.oauth_server.webbrowser.open") as open_browser,
        ):
            oauth_server.main(open_browser=True)

        timer.assert_called_once_with(
            1,
            open_browser,
            args=("http://localhost:8765",),
        )
        timer.return_value.start.assert_called_once_with()
        server.serve_forever.assert_called_once_with()
        server.server_close.assert_called_once_with()

    def test_local_server_reports_port_conflict_clearly(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch(
                "football_bot.oauth_server.ThreadingHTTPServer",
                side_effect=OSError("address in use"),
            ),
            self.assertRaisesRegex(
                RuntimeError,
                "Could not start the dashboard.*port may already be in use",
            ),
        ):
            oauth_server.main()

    def test_expired_transfer_is_removed_from_process_memory(self):
        transfer = oauth_server.PendingTransfer(
            refresh_token="test-refresh-token",
            csrf_token="test-transfer-csrf",
            expires_at=100,
        )
        with oauth_server._transfer_lock:
            oauth_server._pending_transfers["test-session"] = transfer
        with patch.object(oauth_server.time, "time", return_value=101):
            oauth_server._expire_pending_transfer(
                "test-session",
                "test-transfer-csrf",
            )

        with oauth_server._transfer_lock:
            self.assertNotIn("test-session", oauth_server._pending_transfers)

    @patch("football_bot.oauth_server.ThreadingHTTPServer")
    def test_server_binds_render_port_on_all_interfaces(self, server_class):
        server = server_class.return_value
        environment = {
            **self.render_environment,
            "PORT": "10000",
        }
        with patch.dict(os.environ, environment, clear=True):
            oauth_server.main()

        server_class.assert_called_once_with(
            ("0.0.0.0", 10000),
            DashboardHandler,
        )
        server.serve_forever.assert_called_once_with()
        server.server_close.assert_called_once_with()

    def test_hosted_server_refuses_to_start_without_strong_password_gate(self):
        environment = {
            "RENDER_EXTERNAL_URL": "https://football-dashboard.onrender.com",
            "DASHBOARD_PASSWORD": "too-short",
            "DASHBOARD_SESSION_SECRET": self.session_secret,
        }
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(RuntimeError, "Configure DASHBOARD_PASSWORD"):
                oauth_server.main()

    def test_health_check_is_public_and_does_not_expose_setup(self):
        with patch.dict(os.environ, self.render_environment, clear=True):
            status, body, _ = request_local_dashboard("/healthz")

        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ok"})
        self.assertNotIn(b"test-client-secret", body)

    def test_local_dashboard_remains_viewable_without_oauth_credentials(self):
        with patch.dict(os.environ, {}, clear=True):
            dashboard_status, dashboard_body, _ = request_local_dashboard("/")
            status_code, status_body, _ = request_local_dashboard("/api/status")

        self.assertEqual(dashboard_status, 200)
        self.assertIn(b"Connect YouTube with Google", dashboard_body)
        self.assertNotIn(b"__LOGOUT_FORM__", dashboard_body)
        self.assertEqual(status_code, 200)
        self.assertFalse(json.loads(status_body)["oauth_configured"])

    def test_local_wizard_shows_google_steps_and_never_starts_with_credentials(self):
        with patch.dict(os.environ, {}, clear=True):
            status, body, _ = request_local_dashboard("/")

        rendered = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("Enable YouTube Data API", rendered)
        self.assertIn("Create a Web application OAuth client", rendered)
        self.assertIn("http://localhost:8765/oauth/callback", rendered)
        self.assertIn(
            'id="client-secret" name="oauth_client_secret" type="password"',
            rendered,
        )
        self.assertIn("Google still needs you to create an OAuth", rendered)
        self.assertNotIn("localStorage", rendered)
        self.assertNotIn("test-client-secret", rendered)

    def test_local_credential_setup_accepts_same_origin_and_keeps_values_private(self):
        credentials = {
            "client_id": "test-client-id",
            "client_secret": "test-client-secret",
        }
        output = io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            status, body, _ = request_local_dashboard(
                "/api/oauth-config",
                method="POST",
                headers={"Content-Type": "application/json"},
                body=json.dumps(credentials),
            )
            status_code, status_body, _ = request_local_dashboard("/api/status")
            with patch("football_bot.oauth_server.Flow.from_client_config") as flow_factory:
                build_flow("test-state", environ={})

        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": True})
        self.assertTrue(json.loads(status_body)["oauth_configured"])
        self.assertNotIn("test-client-id", status_body.decode("utf-8"))
        self.assertNotIn("test-client-secret", status_body.decode("utf-8"))
        self.assertEqual(
            flow_factory.call_args.args[0]["web"]["client_secret"],
            "test-client-secret",
        )
        self.assertNotIn("test-client-id", output.getvalue())
        self.assertNotIn("test-client-secret", output.getvalue())

    def test_local_credential_setup_rejects_cross_origin_posts(self):
        credentials = {
            "client_id": "test-client-id",
            "client_secret": "test-client-secret",
        }
        with patch.dict(os.environ, {}, clear=True):
            status, body, _ = request_local_dashboard(
                "/api/oauth-config",
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Origin": "http://attacker.example",
                },
                body=json.dumps(credentials),
            )
            status_code, status_body, _ = request_local_dashboard("/api/status")

        self.assertEqual(status, 403)
        self.assertIn(b"Request blocked", body)
        self.assertFalse(json.loads(status_body)["oauth_configured"])

    def test_local_credential_setup_is_disabled_on_render(self):
        credentials = {
            "client_id": "test-client-id",
            "client_secret": "test-client-secret",
        }
        with patch.dict(os.environ, self.render_environment, clear=True):
            status, body, _ = request_local_dashboard(
                "/api/oauth-config",
                method="POST",
                headers={"Content-Type": "application/json"},
                body=json.dumps(credentials),
            )

        self.assertEqual(status, 404)
        self.assertNotIn(b"test-client-secret", body)

    def test_render_oauth_state_callback_and_one_time_token_transfer(self):
        flow = Mock()
        flow.authorization_url.return_value = (
            "https://accounts.google.test/oauth",
            "test-csrf-state",
        )
        flow.credentials.refresh_token = "test-refresh-token"
        flow.credentials.token = "test-access-token"
        output = io.StringIO()
        with (
            patch.dict(os.environ, self.render_environment, clear=True),
            patch.object(oauth_server, "build_flow", return_value=flow),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            session_cookie = self._login()
            connect_status, _, connect_headers = request_local_dashboard(
                "/connect",
                headers={"Cookie": session_cookie},
            )
            state_cookie = cookie_pair(
                connect_headers,
                oauth_server.STATE_COOKIE,
            )
            callback_cookie = combined_cookie(session_cookie, state_cookie)
            callback_status, callback_page, callback_headers = (
                request_local_dashboard(
                    "/oauth/callback?"
                    + urlencode(
                        {
                            "state": "test-csrf-state",
                            "code": "test-auth-code",
                        }
                    ),
                    headers={"Cookie": callback_cookie},
                )
            )

            self.assertEqual(connect_status, 303)
            self.assertIn("Secure", connect_headers["Set-Cookie"])
            self.assertIn("SameSite=Lax", connect_headers["Set-Cookie"])
            self.assertEqual(
                urlsplit(connect_headers["Location"]).hostname,
                "accounts.google.test",
            )
            flow.authorization_url.assert_called_once_with(
                access_type="offline",
                include_granted_scopes="false",
                prompt="consent",
            )
            self.assertEqual(callback_status, 303)
            self.assertEqual(callback_headers["Location"], "/")
            self.assertEqual(callback_page, b"")
            self.assertIn("Set-Cookie", callback_headers)
            status_code, status_body, _ = request_local_dashboard(
                "/api/status",
                headers={"Cookie": session_cookie},
            )
            safe_status = json.loads(status_body)
            self.assertEqual(status_code, 200)
            self.assertEqual(
                safe_status["youtube_token_status"],
                "awaiting_transfer",
            )
            self.assertNotIn("test-refresh-token", status_body.decode("utf-8"))
            self.assertNotIn("test-client-secret", status_body.decode("utf-8"))
            dashboard_status, dashboard_body, _ = request_local_dashboard(
                "/",
                headers={"Cookie": session_cookie},
            )
            self.assertEqual(dashboard_status, 200)
            self.assertIn(b"Reveal refresh token once", dashboard_body)
            self.assertNotIn(b"__TRANSFER_FORM__", dashboard_body)
            flow.fetch_token.assert_called_once()
            authorization_response = (
                flow.fetch_token.call_args.kwargs["authorization_response"]
            )
            self.assertIn("code=test-auth-code", authorization_response)

            csrf_match = re.search(
                rb'<form method="post" action="/token/reveal">.*?'
                rb'name="csrf" value="([^"]+)"',
                dashboard_body,
                re.DOTALL,
            )
            self.assertIsNotNone(csrf_match)
            reveal_status, reveal_page, _ = request_local_dashboard(
                "/token/reveal",
                method="POST",
                headers={
                    "Cookie": session_cookie,
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                body=urlencode({"csrf": csrf_match.group(1).decode("ascii")}),
            )

            self.assertEqual(reveal_status, 200)
            self.assertIn(b"test-refresh-token", reveal_page)
            self.assertNotIn(b"test-client-secret", reveal_page)
            self.assertNotIn(b"test-auth-code", reveal_page)
            transferred_status, transferred_body, _ = request_local_dashboard(
                "/api/status",
                headers={"Cookie": session_cookie},
            )
            self.assertEqual(transferred_status, 200)
            self.assertEqual(
                json.loads(transferred_body)["youtube_token_status"],
                "transferred",
            )

            second_reveal_status, _, _ = request_local_dashboard(
                "/token/reveal",
                method="POST",
                headers={
                    "Cookie": session_cookie,
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                body=urlencode({"csrf": csrf_match.group(1).decode("ascii")}),
            )
            self.assertEqual(second_reveal_status, 410)

        captured_output = output.getvalue()
        self.assertNotIn("test-client-secret", captured_output)
        self.assertNotIn("test-client-id", captured_output)
        self.assertNotIn("test-auth-code", captured_output)
        self.assertNotIn("test-access-token", captured_output)
        self.assertNotIn("test-refresh-token", captured_output)

    def test_invalid_oauth_state_is_rejected(self):
        flow = Mock()
        flow.authorization_url.return_value = (
            "https://accounts.google.test/oauth",
            "expected-state",
        )
        with patch.dict(os.environ, self.render_environment, clear=True):
            session_cookie, state_cookie, _ = self._start_render_oauth(flow)
            status, body, _ = request_local_dashboard(
                "/oauth/callback?"
                + urlencode({"state": "wrong-state", "code": "test-auth-code"}),
                headers={"Cookie": combined_cookie(session_cookie, state_cookie)},
            )

        self.assertEqual(status, 400)
        self.assertIn(b"state check failed", body)
        flow.fetch_token.assert_not_called()

    def test_local_oauth_stores_token_only_for_one_time_reveal(self):
        flow = Mock()
        flow.authorization_url.return_value = (
            "https://accounts.google.test/oauth",
            "local-state",
        )
        flow.credentials.refresh_token = "test-refresh-token"
        with tempfile.TemporaryDirectory() as temporary:
            with (
                contextlib.chdir(temporary),
                patch.dict(
                    os.environ,
                    {
                        "GOOGLE_CLIENT_ID": "test-client-id",
                        "GOOGLE_CLIENT_SECRET": "test-client-secret",
                    },
                    clear=True,
                ),
                patch.object(oauth_server, "build_flow", return_value=flow),
            ):
                connect_status, _, connect_headers = request_local_dashboard("/connect")
                state_cookie = cookie_pair(
                    connect_headers,
                    oauth_server.STATE_COOKIE,
                )
                status, body, _ = request_local_dashboard(
                    "/oauth/callback?state=local-state&code=test-auth-code",
                    headers={"Cookie": state_cookie},
                )
                dashboard_status, dashboard, _ = request_local_dashboard("/")
                csrf_match = re.search(
                    rb'<form method="post" action="/token/reveal">.*?'
                    rb'name="csrf" value="([^"]+)"',
                    dashboard,
                    re.DOTALL,
                )
                reveal_status, reveal_page, _ = request_local_dashboard(
                    "/token/reveal",
                    method="POST",
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    body=urlencode({"csrf": csrf_match.group(1).decode("ascii")}),
                )
                stored_files = list(Path(temporary).rglob("*"))

        self.assertEqual(connect_status, 303)
        self.assertEqual(status, 303)
        self.assertEqual(body, b"")
        self.assertEqual(dashboard_status, 200)
        self.assertIn(b"Reveal refresh token once", dashboard)
        self.assertEqual(reveal_status, 200)
        self.assertIn(b"test-refresh-token", reveal_page)
        self.assertEqual(stored_files, [])


if __name__ == "__main__":
    unittest.main()
