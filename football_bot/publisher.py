import json
import os
import subprocess
import tempfile
from datetime import date
from pathlib import Path

import imageio_ffmpeg
import requests
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
from PIL import Image, ImageDraw, ImageFont

from football_bot.api_errors import request_error_message, response_error_message


API_URL = "https://v3.football.api-sports.io/fixtures"
YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
FINAL_STATUSES = {"FT", "AET", "PEN"}
STATE_PATH = Path("state/uploaded-fixtures.json")
VIDEO_DIR = Path(".local/videos")


class PublisherError(Exception):
    """A safe-to-display publisher error that contains no credential values."""


class PublicVisibilityError(PublisherError):
    def __init__(self, video_id):
        super().__init__(
            "YouTube did not confirm public visibility. Review channel eligibility "
            "and Google API project audit requirements."
        )
        self.video_id = video_id


def load_configuration(environ=None):
    environ = os.environ if environ is None else environ
    if environ.get("YOUTUBE_AUTOMATION_ENABLED", "").lower() != "true":
        raise PublisherError(
            "Publishing is disabled. Configure the repository Actions variable "
            "YOUTUBE_AUTOMATION_ENABLED=true after adding all required secrets."
        )

    required = (
        "FOOTBALL_API_KEY",
        "YOUTUBE_CLIENT_ID",
        "YOUTUBE_CLIENT_SECRET",
        "YOUTUBE_REFRESH_TOKEN",
    )
    missing = [name for name in required if not environ.get(name)]
    if missing:
        raise PublisherError(
            "Missing required GitHub Actions secrets: " + ", ".join(missing)
        )

    return {name: environ[name] for name in required}


def fetch_today_fixtures(api_key, today=None):
    today = date.today().isoformat() if today is None else today
    try:
        response = requests.get(
            API_URL,
            headers={"x-apisports-key": api_key},
            params={"date": today},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
    except ValueError:
        raise PublisherError(
            "API-Sports returned an unreadable response. Check the service and try again."
        ) from None
    except requests.exceptions.RequestException as error:
        raise PublisherError(request_error_message(error)) from None

    if not isinstance(payload, dict) or payload.get("errors"):
        errors = payload.get("errors") if isinstance(payload, dict) else None
        raise PublisherError(response_error_message(errors))

    fixtures = payload.get("response")
    if not isinstance(fixtures, list):
        raise PublisherError("API-Sports response did not contain a fixtures list.")
    return fixtures


def completed_fixtures(fixtures):
    for item in fixtures:
        if not isinstance(item, dict):
            raise PublisherError("API-Sports returned an invalid fixture.")
        fixture = item.get("fixture")
        if not isinstance(fixture, dict):
            raise PublisherError("API-Sports returned an invalid fixture.")
        status = fixture.get("status")
        if isinstance(status, dict) and status.get("short") in FINAL_STATUSES:
            yield item


def load_upload_state(path=STATE_PATH):
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return set(), {}
    except (OSError, json.JSONDecodeError):
        raise PublisherError("Unable to read uploaded fixture state.") from None

    if not isinstance(state, dict):
        raise PublisherError("Uploaded fixture state has an invalid format.")
    uploaded_ids = state.get("uploaded_fixture_ids")
    review_ids = state.get("manual_review_fixture_ids", {})
    if (
        not isinstance(uploaded_ids, list)
        or not all(isinstance(item, str) for item in uploaded_ids)
        or not isinstance(review_ids, dict)
        or not all(
            isinstance(fixture_id, str) and isinstance(video_id, str)
            for fixture_id, video_id in review_ids.items()
        )
    ):
        raise PublisherError("Uploaded fixture state has an invalid format.")
    return set(uploaded_ids), review_ids


def save_upload_state(uploaded_ids, review_ids, path=STATE_PATH):
    temporary_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=".uploaded-fixtures-",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(
                {
                    "uploaded_fixture_ids": sorted(uploaded_ids),
                    "manual_review_fixture_ids": dict(sorted(review_ids.items())),
                },
                temporary,
                indent=2,
            )
            temporary.write("\n")
        os.replace(temporary_path, path)
    except OSError:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise PublisherError(
            "Unable to save uploaded fixture state after publishing."
        ) from None


def _load_font(size, bold=False):
    candidates = (
        (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        )
        if bold
        else (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/arial.ttf",
        )
    )
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _team_names(item):
    teams = item.get("teams")
    if not isinstance(teams, dict):
        raise PublisherError("API-Sports returned invalid team data.")
    names = []
    for side, fallback in (("home", "Home"), ("away", "Away")):
        team = teams.get(side)
        if not isinstance(team, dict):
            raise PublisherError("API-Sports returned invalid team data.")
        name = " ".join(str(team.get("name") or fallback).split())[:32]
        names.append(name or fallback)
    return names


def _goals(item):
    goals = item.get("goals")
    if goals is None:
        return {}
    if not isinstance(goals, dict):
        raise PublisherError("API-Sports returned invalid score data.")
    return goals


def _final_scores(item):
    status = item.get("fixture", {}).get("status", {}).get("short")
    score = item.get("score")
    if status == "PEN" and isinstance(score, dict):
        penalties = score.get("penalty")
        if (
            isinstance(penalties, dict)
            and penalties.get("home") is not None
            and penalties.get("away") is not None
        ):
            return penalties["home"], penalties["away"]

    goals = _goals(item)
    return goals.get("home"), goals.get("away")


def render_scoreboard(item, output_path):
    fixture = item["fixture"]
    home_name, away_name = _team_names(item)
    home_score, away_score = _final_scores(item)
    score = f"{home_score if home_score is not None else '-'}  -  "
    score += f"{away_score if away_score is not None else '-'}"
    status = fixture.get("status", {}).get("short", "FT")

    image = Image.new("RGB", (1280, 720), "#101827")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 1280, 16), fill="#34d399")
    draw.ellipse((-170, 390, 350, 910), fill="#142338")
    draw.ellipse((930, -300, 1440, 210), fill="#142338")
    draw.rounded_rectangle(
        (100, 145, 1180, 585),
        radius=36,
        fill="#182538",
        outline="#2d4058",
        width=3,
    )

    draw.text(
        (640, 205),
        "FINAL SCOREBOARD",
        font=_load_font(38, bold=True),
        fill="#f3f4f6",
        anchor="mm",
    )
    draw.text(
        (640, 260),
        f"FULL TIME  |  {status}",
        font=_load_font(20, bold=True),
        fill="#34d399",
        anchor="mm",
    )
    draw.text(
        (345, 390),
        home_name,
        font=_load_font(30, bold=True),
        fill="#f9fafb",
        anchor="mm",
    )
    draw.text(
        (935, 390),
        away_name,
        font=_load_font(30, bold=True),
        fill="#f9fafb",
        anchor="mm",
    )
    draw.text(
        (640, 405),
        score,
        font=_load_font(76, bold=True),
        fill="#ffffff",
        anchor="mm",
    )
    draw.text(
        (640, 520),
        "Football fixtures • Original graphics",
        font=_load_font(19),
        fill="#a8b4c5",
        anchor="mm",
    )

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image_path = None
    try:
        with tempfile.NamedTemporaryFile(
            suffix=".png", dir=output_path.parent, delete=False
        ) as temporary:
            image_path = Path(temporary.name)
        image.save(image_path, format="PNG")
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-y",
                "-loop",
                "1",
                "-framerate",
                "24",
                "-i",
                str(image_path),
                "-t",
                "5",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(output_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        output_path.unlink(missing_ok=True)
        raise PublisherError("Unable to render the scoreboard video.") from None
    finally:
        if image_path is not None:
            image_path.unlink(missing_ok=True)
    return output_path


def upload_public_video(youtube, item, video_path):
    home_name, away_name = _team_names(item)
    home_score, away_score = _final_scores(item)
    score = (
        f"{home_score if home_score is not None else '-'}"
        f" - "
        f"{away_score if away_score is not None else '-'}"
    )
    request = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": f"{home_name} vs {away_name} | Final Scoreboard",
                "description": (
                    f"Final score: {home_name} {score} {away_name}.\n"
                    "An original graphics-only scoreboard generated from "
                    "football fixture data."
                ),
                "categoryId": "17",
            },
            "status": {"privacyStatus": "public"},
        },
        media_body=MediaFileUpload(
            str(video_path),
            mimetype="video/mp4",
            resumable=True,
        ),
    )
    result = None
    while result is None:
        _, result = request.next_chunk()
    video_id = result.get("id") if isinstance(result, dict) else None
    if not video_id:
        raise PublisherError("YouTube did not confirm the video upload.")
    status = result.get("status")
    if not isinstance(status, dict) or status.get("privacyStatus") != "public":
        raise PublicVisibilityError(video_id)
    return video_id


def run_once(
    api_key,
    youtube,
    state_path=STATE_PATH,
    video_dir=VIDEO_DIR,
    today=None,
):
    uploaded_ids, review_ids = load_upload_state(state_path)
    fixtures = fetch_today_fixtures(api_key, today=today)
    count = 0

    for item in completed_fixtures(fixtures):
        fixture_id = item["fixture"].get("id")
        if (
            not isinstance(fixture_id, int)
            or isinstance(fixture_id, bool)
            or fixture_id < 1
        ):
            raise PublisherError("A completed fixture has an invalid ID.")
        fixture_id = str(fixture_id)
        if fixture_id in uploaded_ids or fixture_id in review_ids:
            continue

        video_path = Path(video_dir) / f"{fixture_id}.mp4"
        render_scoreboard(item, video_path)
        try:
            upload_public_video(youtube, item, video_path)
        except PublicVisibilityError as exc:
            review_ids[fixture_id] = exc.video_id
            save_upload_state(uploaded_ids, review_ids, state_path)
            raise PublisherError(
                f"{exc} Fixture {fixture_id} has been paused to prevent repeat "
                f"uploads; review video {exc.video_id} in YouTube Studio."
            ) from None
        uploaded_ids.add(fixture_id)
        save_upload_state(uploaded_ids, review_ids, state_path)
        count += 1
        print(f"Published completed fixture {fixture_id}.")

    if count == 0:
        print("No new completed fixtures to publish.")
    return count


def build_youtube_client(configuration):
    credentials = Credentials(
        token=None,
        refresh_token=configuration["YOUTUBE_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=configuration["YOUTUBE_CLIENT_ID"],
        client_secret=configuration["YOUTUBE_CLIENT_SECRET"],
        scopes=[YOUTUBE_UPLOAD_SCOPE],
    )
    try:
        credentials.refresh(Request())
        return build("youtube", "v3", credentials=credentials, cache_discovery=False)
    except (GoogleAuthError, HttpError, OSError, ValueError):
        raise PublisherError(
            "YouTube authorization check failed. Verify the OAuth secrets and "
            "channel access."
        ) from None
    except requests.exceptions.RequestException:
        raise PublisherError(
            "YouTube authorization check failed; check network connectivity."
        ) from None


def main():
    try:
        configuration = load_configuration()
        youtube = build_youtube_client(configuration)
        run_once(configuration["FOOTBALL_API_KEY"], youtube)
    except PublisherError as exc:
        print(f"❌ {exc}")
        raise SystemExit(1) from None
    except HttpError:
        print("❌ YouTube upload failed; check authorization, quota, and channel status.")
        raise SystemExit(1) from None
    except (
        GoogleAuthError,
        KeyError,
        OSError,
        TypeError,
        ValueError,
        requests.exceptions.RequestException,
    ):
        print("❌ YouTube operation failed; check authorization, quota, and network.")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
