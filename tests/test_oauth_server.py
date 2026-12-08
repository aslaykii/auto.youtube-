import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from football_bot import oauth_server
from football_bot.oauth_server import (
    DashboardHandler,
    UPLOAD_SCOPE,
    build_flow,
    save_refresh_token,
)


def request_local_dashboard(path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        connection = http.client.HTTPConnection(*server.server_address)
        connection.request("GET", path)
        response = connection.getresponse()
        body = response.read()
        result = response.status, body
        connection.close()
        return result
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


class OAuthServerTests(unittest.TestCase):
    @patch("football_bot.oauth_server.ThreadingHTTPServer")
    def test_dashboard_starts_without_oauth_config(self, server_class):
        server = server_class.return_value
        with patch.dict(os.environ, {}, clear=True):
            oauth_server.main()

        server_class.assert_called_once_with(
            (oauth_server.HOST, oauth_server.PORT),
            DashboardHandler,
        )
        server.serve_forever.assert_called_once_with()
        server.server_close.assert_called_once_with()

    @patch("football_bot.oauth_server.Flow.from_client_config")
    def test_oauth_flow_requests_only_upload_scope(self, from_client_config):
        build_flow(
            "test-csrf-state",
            {
                "GOOGLE_CLIENT_ID": "test-client-id",
                "GOOGLE_CLIENT_SECRET": "test-client-secret",
            },
        )

        self.assertEqual(from_client_config.call_args.kwargs["scopes"], [UPLOAD_SCOPE])
        self.assertEqual(
            from_client_config.call_args.kwargs["redirect_uri"],
            "http://localhost:8765/oauth/callback",
        )

    def test_dashboard_route_shows_connection_and_github_setup_without_secrets(self):
        response_status, body = request_local_dashboard("/")
        rendered = body.decode("utf-8")

        self.assertEqual(response_status, 200)
        self.assertIn("Connect YouTube account", rendered)
        self.assertIn("FOOTBALL_API_KEY", rendered)
        self.assertIn("YOUTUBE_AUTOMATION_ENABLED", rendered)
        self.assertIn("cannot read or verify GitHub secrets", rendered)
        self.assertNotIn("test-client-secret", rendered)
        self.assertNotIn("test-refresh-token", rendered)

    def test_status_route_returns_only_safe_oauth_status(self):
        with tempfile.TemporaryDirectory() as temporary:
            token_path = Path(temporary) / "youtube-token.json"
            token_path.write_text(
                json.dumps({"refresh_token": "test-refresh-token"}),
                encoding="utf-8",
            )
            with (
                patch.object(oauth_server, "TOKEN_PATH", token_path),
                patch.dict(
                    os.environ,
                    {
                        "GOOGLE_CLIENT_ID": "test-client-id",
                        "GOOGLE_CLIENT_SECRET": "test-client-secret",
                    },
                ),
            ):
                response_status, body = request_local_dashboard("/api/status")

        status = json.loads(body)
        self.assertEqual(response_status, 200)
        self.assertTrue(status["oauth_configured"])
        self.assertEqual(status["youtube_token_status"], "saved")
        self.assertEqual(
            status["github_actions"]["football_api_key"], "manual_check"
        )
        self.assertEqual(
            status["github_actions"]["automation_enabled"], "manual_check"
        )
        self.assertNotIn("test-client-id", body.decode("utf-8"))
        self.assertNotIn("test-client-secret", body.decode("utf-8"))
        self.assertNotIn("test-refresh-token", body.decode("utf-8"))

    def test_connect_route_reports_missing_local_oauth_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            response_status, body = request_local_dashboard("/connect")

        self.assertEqual(response_status, 503)
        rendered = body.decode("utf-8")
        self.assertIn("Setup required", rendered)
        self.assertNotIn("test-client-secret", rendered)
        self.assertNotIn("test-refresh-token", rendered)

    def test_oauth_callback_saves_token_locally_without_returning_it(self):
        with tempfile.TemporaryDirectory() as temporary:
            token_path = Path(temporary) / "youtube-token.json"
            flow = Mock()
            flow.authorization_url.return_value = (
                "https://accounts.google.com/oauth",
                "test-csrf-state",
            )
            flow.credentials.refresh_token = "test-refresh-token"
            with (
                patch.object(oauth_server, "TOKEN_PATH", token_path),
                patch.object(oauth_server, "build_flow", return_value=flow) as build,
                patch.dict(
                    os.environ,
                    {
                        "GOOGLE_CLIENT_ID": "test-client-id",
                        "GOOGLE_CLIENT_SECRET": "test-client-secret",
                    },
                ),
            ):
                connect_status, _ = request_local_dashboard("/connect")
                state = build.call_args.args[0]
                callback_status, body = request_local_dashboard(
                    f"/oauth/callback?state={state}&code=test-auth-code"
                )

            self.assertEqual(connect_status, 302)
            self.assertEqual(callback_status, 200, body.decode("utf-8"))
            self.assertEqual(
                json.loads(token_path.read_text(encoding="utf-8")),
                {"refresh_token": "test-refresh-token"},
            )
            rendered = body.decode("utf-8")
            self.assertNotIn("test-refresh-token", rendered)
            self.assertNotIn("test-client-secret", rendered)
            self.assertNotIn("test-auth-code", rendered)
            flow.fetch_token.assert_called_once()

    def test_refresh_token_is_saved_without_client_credentials(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "youtube-token.json"

            save_refresh_token("test-refresh-token", path)

            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved, {"refresh_token": "test-refresh-token"})
            self.assertFalse(path.with_suffix(".json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
