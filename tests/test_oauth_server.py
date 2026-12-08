import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from football_bot.oauth_server import UPLOAD_SCOPE, build_flow, save_refresh_token


class OAuthServerTests(unittest.TestCase):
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

    def test_refresh_token_is_saved_without_client_credentials(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "youtube-token.json"

            save_refresh_token("test-refresh-token", path)

            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved, {"refresh_token": "test-refresh-token"})
            self.assertFalse(path.with_suffix(".json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
