# Football Bot

**API Key must be stored in GitHub Secrets, never hardcoded.**

This project polls API-Sports and publishes one original, graphics-only scoreboard video for each completed fixture. It does not use match footage, team logos, or copyrighted audio.

## 1. Create a local YouTube connection

1. In Google Cloud, enable YouTube Data API v3 and configure the OAuth consent screen. Add your Google account as a test user if the app is in testing.
2. Create an OAuth client ID of type **Web application** and add `http://localhost:8765/oauth/callback` as an authorized redirect URI. Do not commit the client secret or a downloaded client file.
3. Install Python 3.11 or newer, create a virtual environment, then install `requirements.txt`. In PowerShell:
   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```
4. The dashboard can start before OAuth is configured and will show a disabled connect button. To connect, set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in your local environment, then start the dashboard:
   ```powershell
   $env:GOOGLE_CLIENT_ID = "YOUR_GOOGLE_OAUTH_CLIENT_ID"
   $env:GOOGLE_CLIENT_SECRET = "YOUR_GOOGLE_OAUTH_CLIENT_SECRET"
   python -m football_bot.oauth_server
   ```
   Replace the placeholders locally; never send the values in chat. Open `http://localhost:8765` and connect your channel.
5. The refresh token is saved only in the Git-ignored `.local/youtube-token.json`. Open that file locally and copy its `refresh_token` into the repository secret below; the dashboard never displays it. Do not paste credentials into chat or commit them.

The OAuth flow requests only the `youtube.upload` scope. The publisher validates the refresh token before contacting API-Sports and does not request channel-read access. Keep the local token file private.
Google refresh tokens for an external OAuth consent screen left in **Testing** may expire after seven days; publish/configure the consent screen appropriately for unattended use, and complete any Google verification it requires.

## 2. Configure GitHub Actions

In repository **Settings → Secrets and variables → Actions**, add these repository secrets:

| Secret | Value to provide |
| --- | --- |
| `FOOTBALL_API_KEY` | Your API-Sports key (not a RapidAPI key) |
| `YOUTUBE_CLIENT_ID` | OAuth client ID from Google Cloud |
| `YOUTUBE_CLIENT_SECRET` | OAuth client secret from Google Cloud |
| `YOUTUBE_REFRESH_TOKEN` | Refresh token from the local ignored file |

Add the Actions **variable** `YOUTUBE_AUTOMATION_ENABLED` with value `true` only after all four secrets are set and verified. Until then, the publisher fails before making API calls. The workflow never prints secret values.

The workflow runs every 15 minutes and can also be started manually from the Actions tab. Fixture polling may therefore lag a final status by up to about 15 minutes, plus queue time. It makes up to 96 API-Sports date queries per day. Check your API-Sports plan for its request allowance.

Runs are serialized. After each successful public upload, the fixture ID is saved to `state/uploaded-fixtures.json`; a final workflow step commits that state to `main`, including when a later fixture fails. This prevents normal subsequent runs from uploading the same fixture again. If YouTube accepts an upload but does not confirm public visibility, the fixture and video ID are instead recorded for manual review and automatic retries stop, avoiding repeated private uploads. Resolve the visibility issue in Google/YouTube, review the video in YouTube Studio, then remove its entry from `manual_review_fixture_ids` to retry. If an upload succeeds but state persistence fails, manually check the channel before retrying.

Videos are explicitly requested as **public**, and an upload is recorded as complete only when YouTube confirms public visibility. Visibility is never silently changed. YouTube quota, channel eligibility, or Google's API-project audit restrictions may prevent public uploads. In particular, videos uploaded through an unaudited YouTube API project may be restricted to private visibility until the project passes Google's audit. Review current YouTube Data API quota and publishing requirements before enabling the workflow. Each upload consumes YouTube quota; a busy day may exceed a project's allowance.

To try the renderer locally without making an upload, use the unit tests: `python -m unittest discover -s tests`.
