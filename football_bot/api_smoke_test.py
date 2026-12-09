import os
from datetime import date

import requests

from football_bot.api_errors import request_error_message, response_error_message

API_URL = "https://v3.football.api-sports.io/fixtures"


class ApiCheckError(Exception):
    """A safe-to-display API check failure that excludes credential values."""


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
        raise ApiCheckError(
            "API-Sports returned an unreadable response. Check the service and try again."
        ) from None
    except requests.exceptions.RequestException as error:
        raise ApiCheckError(request_error_message(error)) from None

    if not isinstance(payload, dict) or payload.get("errors"):
        errors = payload.get("errors") if isinstance(payload, dict) else None
        raise ApiCheckError(response_error_message(errors))

    fixtures = payload.get("response")
    if not isinstance(fixtures, list):
        raise ApiCheckError("API-Sports returned an unexpected fixtures response.")
    return fixtures


def format_fixture(item):
    if not isinstance(item, dict):
        return "Unknown vs Unknown [Status: unknown]"

    teams = item.get("teams")
    teams = teams if isinstance(teams, dict) else {}
    home = teams.get("home")
    away = teams.get("away")
    home_name = home.get("name") if isinstance(home, dict) else None
    away_name = away.get("name") if isinstance(away, dict) else None

    fixture = item.get("fixture")
    fixture = fixture if isinstance(fixture, dict) else {}
    status = fixture.get("status")
    status = status if isinstance(status, dict) else {}
    short_status = status.get("short")
    return (
        f"{home_name if isinstance(home_name, str) else 'Unknown'} vs "
        f"{away_name if isinstance(away_name, str) else 'Unknown'} "
        f"[Status: {short_status if isinstance(short_status, str) else 'unknown'}]"
    )


def main():
    api_key = os.environ.get("FOOTBALL_API_KEY")
    if not api_key:
        print(
            "API check stopped: configure TESTTEST or the legacy "
            "FOOTBALL_API_KEY Actions secret."
        )
        raise SystemExit(1)

    today = date.today().isoformat()
    try:
        fixtures = fetch_today_fixtures(api_key, today=today)
    except ApiCheckError as error:
        print(f"API check failed: {error}")
        raise SystemExit(1) from None

    print(f"API-Sports check succeeded for {today}. Found {len(fixtures)} fixture(s).")
    for index, item in enumerate(fixtures[:5], start=1):
        print(f"{index}. {format_fixture(item)}")
    if not fixtures:
        print("No fixtures found for today.")


if __name__ == "__main__":
    main()
