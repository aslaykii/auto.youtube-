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
    for name in _INHERITED_SETTINGS_TO_CLEAR:
        os.environ.pop(name, None)
    oauth_server.main(open_browser=True)


if __name__ == "__main__":
    main()
