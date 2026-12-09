import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from football_bot import publisher


def fixture(fixture_id=101, status="FT"):
    return {
        "fixture": {"id": fixture_id, "status": {"short": status}},
        "teams": {
            "home": {"name": "Home FC"},
            "away": {"name": "Away FC"},
        },
        "goals": {"home": 2, "away": 1},
    }


class PublisherTests(unittest.TestCase):
    def test_setup_gate_fails_before_network_when_disabled(self):
        with self.assertRaisesRegex(publisher.PublisherError, "Publishing is disabled"):
            publisher.load_configuration({})

    def test_setup_gate_lists_missing_secret_names_only(self):
        with self.assertRaisesRegex(publisher.PublisherError, "FOOTBALL_API_KEY"):
            publisher.load_configuration({"YOUTUBE_AUTOMATION_ENABLED": "true"})

    @patch("football_bot.publisher.requests.get")
    def test_fetch_uses_apisports_header_date_and_timeout(self, get):
        response = Mock()
        response.json.return_value = {"response": [fixture()], "errors": []}
        get.return_value = response

        result = publisher.fetch_today_fixtures("test-api-key", today="2026-12-08")

        self.assertEqual(len(result), 1)
        get.assert_called_once_with(
            publisher.API_URL,
            headers={"x-apisports-key": "test-api-key"},
            params={"date": "2026-12-08"},
            timeout=30,
        )
        response.raise_for_status.assert_called_once_with()

    @patch("football_bot.publisher.requests.get")
    def test_api_failure_message_does_not_echo_key(self, get):
        test_key = "test-only-api-key"
        get.side_effect = publisher.requests.exceptions.ConnectionError(test_key)

        with self.assertRaises(publisher.PublisherError) as error:
            publisher.fetch_today_fixtures(test_key, today="2026-12-08")

        self.assertNotIn(test_key, str(error.exception))

    @patch("football_bot.publisher.requests.get")
    def test_api_http_error_classification_does_not_echo_response(self, get):
        response = Mock()
        response.raise_for_status.side_effect = publisher.requests.exceptions.HTTPError(
            "private-test-api-key raw response",
            response=Mock(status_code=401),
        )
        get.return_value = response

        with self.assertRaises(publisher.PublisherError) as raised:
            publisher.fetch_today_fixtures(
                "private-test-api-key",
                today="2026-12-09",
            )

        self.assertIn("HTTP 401 (unauthorized/forbidden)", str(raised.exception))
        self.assertNotIn("private-test-api-key", str(raised.exception))
        self.assertNotIn("raw response", str(raised.exception))

    @patch("football_bot.publisher.requests.get")
    def test_api_reported_quota_error_is_specific_and_safe(self, get):
        response = Mock()
        response.json.return_value = {
            "errors": {"requests": "private quota response"},
            "response": [],
        }
        get.return_value = response

        with self.assertRaises(publisher.PublisherError) as raised:
            publisher.fetch_today_fixtures(
                "private-test-api-key",
                today="2026-12-09",
            )

        self.assertIn("request limit or quota", str(raised.exception))
        self.assertNotIn("private", str(raised.exception))

    def test_run_once_uploads_only_final_fixtures_and_persists_after_success(self):
        with tempfile.TemporaryDirectory() as temporary:
            state_path = Path(temporary) / "state.json"
            video_dir = Path(temporary) / "videos"
            items = [fixture(101), fixture(102, "NS")]
            youtube = Mock()

            with (
                patch(
                    "football_bot.publisher.fetch_today_fixtures",
                    return_value=items,
                ),
                patch("football_bot.publisher.render_scoreboard") as render,
                patch(
                    "football_bot.publisher.upload_public_video",
                    return_value="uploaded-video",
                ) as upload,
            ):
                count = publisher.run_once(
                    "test-api-key",
                    youtube,
                    state_path=state_path,
                    video_dir=video_dir,
                    today="2026-12-08",
                )

            self.assertEqual(count, 1)
            render.assert_called_once_with(items[0], video_dir / "101.mp4")
            upload.assert_called_once()
            self.assertEqual(
                json.loads(state_path.read_text(encoding="utf-8")),
                {
                    "uploaded_fixture_ids": ["101"],
                    "manual_review_fixture_ids": {},
                },
            )
            with patch(
                "football_bot.publisher.fetch_today_fixtures",
                return_value=items,
            ):
                self.assertEqual(
                    publisher.run_once(
                        "test-api-key",
                        youtube,
                        state_path=state_path,
                        video_dir=video_dir,
                        today="2026-12-08",
                    ),
                    0,
                )
            upload.assert_called_once()

    def test_failed_upload_does_not_mark_fixture_as_uploaded(self):
        with tempfile.TemporaryDirectory() as temporary:
            state_path = Path(temporary) / "state.json"
            with (
                patch(
                    "football_bot.publisher.fetch_today_fixtures",
                    return_value=[fixture()],
                ),
                patch("football_bot.publisher.render_scoreboard"),
                patch(
                    "football_bot.publisher.upload_public_video",
                    side_effect=publisher.PublisherError("upload failed"),
                ),
            ):
                with self.assertRaises(publisher.PublisherError):
                    publisher.run_once(
                        "test-api-key",
                        Mock(),
                        state_path=state_path,
                        video_dir=Path(temporary) / "videos",
                    )

            self.assertFalse(state_path.exists())

    def test_invalid_fixture_id_is_rejected_before_rendering(self):
        with tempfile.TemporaryDirectory() as temporary:
            with (
                patch(
                    "football_bot.publisher.fetch_today_fixtures",
                    return_value=[fixture("../outside")],
                ),
                patch("football_bot.publisher.render_scoreboard") as render,
            ):
                with self.assertRaisesRegex(
                    publisher.PublisherError, "invalid ID"
                ):
                    publisher.run_once(
                        "test-api-key",
                        Mock(),
                        state_path=Path(temporary) / "state.json",
                        video_dir=Path(temporary) / "videos",
                    )

            render.assert_not_called()

    def test_upload_requests_public_visibility(self):
        with patch(
            "football_bot.publisher.MediaFileUpload", return_value="mock-media"
        ) as media_upload:
            youtube = Mock()
            upload_request = youtube.videos().insert.return_value
            upload_request.next_chunk.return_value = (
                None,
                {
                    "id": "test-video-id",
                    "status": {"privacyStatus": "public"},
                },
            )

            result = publisher.upload_public_video(youtube, fixture(), "fixture.mp4")

        self.assertEqual(result, "test-video-id")
        arguments = youtube.videos().insert.call_args.kwargs
        self.assertEqual(arguments["body"]["status"]["privacyStatus"], "public")
        self.assertEqual(arguments["body"]["snippet"]["categoryId"], "17")
        media_upload.assert_called_once_with(
            "fixture.mp4",
            mimetype="video/mp4",
            resumable=True,
        )

    def test_penalty_shootout_result_uses_penalty_score(self):
        item = fixture(status="PEN")
        item["score"] = {"penalty": {"home": 4, "away": 3}}

        self.assertEqual(publisher._final_scores(item), (4, 3))

    def test_upload_fails_if_youtube_does_not_confirm_public_visibility(self):
        with patch(
            "football_bot.publisher.MediaFileUpload", return_value="mock-media"
        ):
            youtube = Mock()
            youtube.videos().insert.return_value.next_chunk.return_value = (
                None,
                {
                    "id": "test-video-id",
                    "status": {"privacyStatus": "private"},
                },
            )

            with self.assertRaisesRegex(
                publisher.PublicVisibilityError, "did not confirm public visibility"
            ):
                publisher.upload_public_video(youtube, fixture(), "fixture.mp4")

    def test_nonpublic_upload_is_paused_to_prevent_repeated_private_uploads(self):
        with tempfile.TemporaryDirectory() as temporary:
            state_path = Path(temporary) / "state.json"
            items = [fixture()]
            with (
                patch(
                    "football_bot.publisher.fetch_today_fixtures",
                    return_value=items,
                ),
                patch("football_bot.publisher.render_scoreboard"),
                patch(
                    "football_bot.publisher.upload_public_video",
                    side_effect=publisher.PublicVisibilityError("video-101"),
                ) as upload,
            ):
                with self.assertRaisesRegex(
                    publisher.PublisherError, "paused to prevent repeat uploads"
                ):
                    publisher.run_once(
                        "test-api-key",
                        Mock(),
                        state_path=state_path,
                        video_dir=Path(temporary) / "videos",
                    )

                self.assertEqual(
                    publisher.run_once(
                        "test-api-key",
                        Mock(),
                        state_path=state_path,
                        video_dir=Path(temporary) / "videos",
                    ),
                    0,
                )

            upload.assert_called_once()
            self.assertEqual(
                json.loads(state_path.read_text(encoding="utf-8")),
                {
                    "uploaded_fixture_ids": [],
                    "manual_review_fixture_ids": {"101": "video-101"},
                },
            )


if __name__ == "__main__":
    unittest.main()
