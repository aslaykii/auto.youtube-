import os
from datetime import datetime

import requests


API_URL = "https://v3.football.api-sports.io/fixtures"
ERROR_MESSAGE = "❌ Error: Failed to fetch matches. Check your key and network."


def main():
    api_key = os.environ.get("FOOTBALL_API_KEY")
    if not api_key:
        print("❌ Error: FOOTBALL_API_KEY environment variable is not set.")
        raise SystemExit(1)

    today = datetime.now().date().isoformat()
    try:
        response = requests.get(
            API_URL,
            headers={
                "x-rapidapi-host": "v3.football.api-sports.io",
                "x-rapidapi-key": api_key,
            },
            params={"date": today},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.exceptions.RequestException, ValueError):
        print(ERROR_MESSAGE)
        raise SystemExit(1)

    if not isinstance(payload, dict) or payload.get("errors"):
        print(ERROR_MESSAGE)
        raise SystemExit(1)

    fixtures = payload.get("response")
    if not isinstance(fixtures, list):
        print(ERROR_MESSAGE)
        raise SystemExit(1)

    print(f"✅ API Success! Found {len(fixtures)} match(es) for {today}.")
    if not fixtures:
        print("⚠️ No matches found for the specified date.")
        return

    for index, item in enumerate(fixtures[:5], start=1):
        fixture = item.get("fixture", {})
        teams = item.get("teams", {})
        home = teams.get("home", {}).get("name", "Unknown")
        away = teams.get("away", {}).get("name", "Unknown")
        status = fixture.get("status", {}).get("short", "Unknown")
        print(f"   {index}. {home} vs {away} [Status: {status}]")


if __name__ == "__main__":
    main()
