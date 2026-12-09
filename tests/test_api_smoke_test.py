import contextlib
import io
import json
import os
import unittest
from unittest.mock import Mock, patch

from football_bot import api_smoke_test


class ApiSmokeTestTests(unittest.TestCase):
    @patch("football_bot.api_smoke_test.requests.get")
    def test_fetch_uses_api_sports_auth_date_and_timeout(self, get):
        response = Mock()
        response.json.return_value = {"response": [], "errors": []}
        get.return_value = response

        fixtures = api_smoke_test.fetch_today_fixtures(
            "test-api-key",
            today="2026-12-09",
        )

        self.assertEqual(fixtures, [])
        get.assert_called_once_with(
            "https://v3.football.api-sports.io/fixtures",
            headers={"x-apisports-key": "test-api-key"},
            params={"date": "2026-12-09"},
            timeout=30,
        )
        response.raise_for_status.assert_called_once_with()

    @patch("football_bot.api_smoke_test.requests.get")
    def test_network_error_does_not_echo_api_key(self, get):
        api_key = "private-test-api-key"
        get.side_effect = api_smoke_test.requests.exceptions.ConnectionError(
            f"failed with {api_key}"
        )

        with self.assertRaises(api_smoke_test.ApiCheckError) as raised:
            api_smoke_test.fetch_today_fixtures(api_key, today="2026-12-09")

        self.assertNotIn(api_key, str(raised.exception))
        self.assertIn("Could not connect to API-Sports", str(raised.exception))

    @patch("football_bot.api_smoke_test.requests.get")
    def test_http_status_errors_are_classified_without_response_details(self, get):
        response = Mock()
        get.return_value = response
        expected = {
            401: "HTTP 401 (unauthorized/forbidden)",
            403: "HTTP 403 (unauthorized/forbidden)",
            429: "HTTP 429 (rate limit/quota reached)",
            503: "HTTP 503",
        }

        for status_code, message in expected.items():
            with self.subTest(status_code=status_code):
                response.raise_for_status.side_effect = (
                    api_smoke_test.requests.exceptions.HTTPError(
                        f"private-test-api-key raw response",
                        response=Mock(status_code=status_code),
                    )
                )
                with self.assertRaises(api_smoke_test.ApiCheckError) as raised:
                    api_smoke_test.fetch_today_fixtures(
                        "private-test-api-key",
                        today="2026-12-09",
                    )
                self.assertIn(message, str(raised.exception))
                self.assertNotIn("private-test-api-key", str(raised.exception))
                self.assertNotIn("raw response", str(raised.exception))

    @patch("football_bot.api_smoke_test.requests.get")
    def test_timeout_and_malformed_json_have_safe_distinct_messages(self, get):
        get.side_effect = api_smoke_test.requests.exceptions.Timeout(
            "private-test-api-key"
        )
        with self.assertRaises(api_smoke_test.ApiCheckError) as timeout:
            api_smoke_test.fetch_today_fixtures(
                "private-test-api-key",
                today="2026-12-09",
            )
        self.assertIn("timed out", str(timeout.exception))
        self.assertNotIn("private-test-api-key", str(timeout.exception))

        response = Mock()
        response.json.side_effect = ValueError("private-test-api-key response")
        get.side_effect = None
        get.return_value = response
        with self.assertRaises(api_smoke_test.ApiCheckError) as malformed:
            api_smoke_test.fetch_today_fixtures(
                "private-test-api-key",
                today="2026-12-09",
            )
        self.assertIn("unreadable response", str(malformed.exception))
        self.assertNotIn("private-test-api-key", str(malformed.exception))

    @patch("football_bot.api_smoke_test.requests.get")
    def test_api_reported_error_categories_do_not_show_raw_values(self, get):
        cases = (
            ({"token": "private-key detail"}, "rejected the configured key"),
            ({"plan": "private account detail"}, "denied account or endpoint access"),
            ({"requests": "private quota detail"}, "request limit or quota"),
            ({"other": "private response detail"}, "reported a request error"),
        )
        for errors, message in cases:
            with self.subTest(error_key=next(iter(errors))):
                response = Mock()
                response.json.return_value = {"errors": errors, "response": []}
                get.return_value = response
                with self.assertRaises(api_smoke_test.ApiCheckError) as raised:
                    api_smoke_test.fetch_today_fixtures(
                        "private-test-api-key",
                        today="2026-12-09",
                    )
                self.assertIn(message, str(raised.exception))
                self.assertNotIn("private", str(raised.exception))

    @patch("football_bot.api_smoke_test.fetch_today_fixtures")
    def test_main_prints_at_most_five_fixtures_without_credentials(self, fetch):
        fetch.return_value = [
            {
                "teams": {
                    "home": {"name": f"Home {index}"},
                    "away": {"name": f"Away {index}"},
                },
                "fixture": {"status": {"short": "FT"}},
            }
            for index in range(6)
        ]
        output = io.StringIO()
        with (
            patch.dict(os.environ, {"FOOTBALL_API_KEY": "private-key"}, clear=True),
            contextlib.redirect_stdout(output),
        ):
            api_smoke_test.main()

        self.assertIn("Found 6 fixture(s).", output.getvalue())
        self.assertIn("1. Home 0 vs Away 0 [Status: FT]", output.getvalue())
        self.assertIn("5. Home 4 vs Away 4 [Status: FT]", output.getvalue())
        self.assertNotIn("Home 5 vs Away 5", output.getvalue())
        self.assertNotIn("private-key", output.getvalue())

    def test_missing_api_key_exits_with_clear_error(self):
        output = io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            contextlib.redirect_stdout(output),
            self.assertRaises(SystemExit) as raised,
        ):
            api_smoke_test.main()

        self.assertEqual(raised.exception.code, 1)
        self.assertIn("configure TESTTEST", output.getvalue())
        self.assertIn("FOOTBALL_API_KEY Actions secret", output.getvalue())

    @patch("football_bot.api_smoke_test.requests.get")
    def test_api_error_body_and_credentials_are_not_printed(self, get):
        api_key = "private-test-api-key"
        response = Mock()
        response.json.return_value = {
            "errors": {"token": f"rejected: {api_key}"},
            "response": [],
        }
        get.return_value = response

        with self.assertRaises(api_smoke_test.ApiCheckError) as raised:
            api_smoke_test.fetch_today_fixtures(api_key, today="2026-12-09")

        self.assertNotIn(api_key, str(raised.exception))
        self.assertNotIn(json.dumps(response.json.return_value), str(raised.exception))
