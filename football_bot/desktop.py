import os

from football_bot import oauth_server


_INHERITED_SETTINGS_TO_CLEAR = (
    "DASHBOARD_PASSWORD",
    "DASHBOARD_SESSION_SECRET",
    "FOOTBALL_API_KEY",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "OAUTH_REDIRECT_URI",
    "PORT",
    "PUBLIC_BASE_URL",
    "RENDER",
    "RENDER_EXTERNAL_URL",
    "YOUTUBE_AUTOMATION_ENABLED",
    "YOUTUBE_CLIENT_ID",
    "YOUTUBE_CLIENT_SECRET",
    "YOUTUBE_REFRESH_TOKEN",
)


def main():
    local_port = os.environ.get("FOOTBALL_DASHBOARD_PORT", "").strip()
    for name in _INHERITED_SETTINGS_TO_CLEAR:
        os.environ.pop(name, None)
    if local_port:
        os.environ["PORT"] = local_port
    try:
        oauth_server.main(open_browser=True)
    finally:
        os.environ.pop("PORT", None)
        os.environ.pop("FOOTBALL_DASHBOARD_PORT", None)


if __name__ == "__main__":
    main()
