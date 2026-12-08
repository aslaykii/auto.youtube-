# Football Bot

**API Key must be stored in GitHub Secrets, never hardcoded.**

This project polls API-Sports and publishes one original, graphics-only scoreboard video for each completed fixture. It does not use match footage, team logos, or copyrighted audio.

## 1. Run the dashboard locally

1. In Google Cloud, enable YouTube Data API v3 and configure the OAuth consent screen. Add your Google account as a test user if the app is in testing.
2. Create an OAuth client ID of type **Web application** and add `http://localhost:8765/oauth/callback` as an authorized redirect URI. Do not commit the client secret or a downloaded client file.
3. **Quick setup on Windows:** install Git and Python 3.11 or newer, then paste these commands into PowerShell. The script creates `.venv`, installs dependencies, asks for your OAuth Client ID and masked Client Secret, starts the dashboard, and opens it in your browser. The credentials stay in process memory only and are cleared when the dashboard exits.
   ```powershell
   git clone https://github.com/aslaykii/auto.youtube-.git "$HOME\football-bot"
   Set-Location "$HOME\football-bot"
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\start-dashboard.ps1
   ```
   Before running it, create the Google Cloud OAuth **Web application** credentials yourself and configure the redirect URI exactly as shown in step 2. Keep the PowerShell window open; press Ctrl+C there to stop the dashboard.
4. Or install Python 3.11 or newer, create a virtual environment, then install `requirements.txt` manually. In PowerShell:
   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```
5. The local dashboard can start before OAuth is configured and will show a disabled connect button. To connect manually, set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in your local environment, then start the dashboard:
   ```powershell
   $env:GOOGLE_CLIENT_ID = "YOUR_GOOGLE_OAUTH_CLIENT_ID"
   $env:GOOGLE_CLIENT_SECRET = "YOUR_GOOGLE_OAUTH_CLIENT_SECRET"
   python -m football_bot.oauth_server
   ```
   Replace the placeholders locally; never send the values in chat. Open `http://localhost:8765` and connect your channel.
6. The refresh token is saved only in the Git-ignored `.local/youtube-token.json`. Open that file locally and copy its `refresh_token` into the repository secret below; the dashboard never displays it. Do not paste credentials into chat or commit them.

The OAuth flow requests only the `youtube.upload` scope. The publisher validates the refresh token before contacting API-Sports and does not request channel-read access. Keep the local token file private.
Google refresh tokens for an external OAuth consent screen left in **Testing** may expire after seven days; publish/configure the consent screen appropriately for unattended use, and complete any Google verification it requires.

## 2. Host the dashboard on Render

The Render service hosts only the password-protected OAuth dashboard; it does not run the football publisher or upload videos. From Render, create a **Blueprint** for this repository and use `render.yaml`. The service is configured as a free web service with automatic deploys disabled. In Render's environment settings, provide `DASHBOARD_PASSWORD` (at least 24 characters), `GOOGLE_CLIENT_ID`, and `GOOGLE_CLIENT_SECRET`. The Blueprint generates `DASHBOARD_SESSION_SECRET`; keep it private and do not replace it with a short value.

After Render creates the service, copy its HTTPS URL and add `<service-url>/oauth/callback` as an authorized redirect URI on the Google OAuth **Web application** client. The app uses Render's `RENDER_EXTERNAL_URL` automatically. If you use a custom domain, set `PUBLIC_BASE_URL` to its HTTPS origin; set `OAUTH_REDIRECT_URI` only when you need an explicit callback URL, and keep its path `/oauth/callback`. Restart/redeploy after changing these values.

The dashboard, status API, OAuth start, and callback require the owner password. Sessions use signed, `HttpOnly`, `Secure`, `SameSite=Lax` cookies over Render TLS. OAuth state is signed, bound to the owner session, and short-lived. The server disables request-line logging and never prints authorization codes, client secrets, or tokens. The refresh token is held in process memory for at most ten minutes, not saved to Render's ephemeral filesystem. After authorization, deliberately choose **Reveal refresh token once**, then copy it directly to the GitHub Actions secret `YOUTUBE_REFRESH_TOKEN`. The server erases its in-memory copy as soon as the one-time response is served. If it expires or the Render process restarts before reveal, reconnect YouTube.

Render's free service may sleep when idle, so the first dashboard request can take time; its filesystem and process memory are ephemeral. Keep the service to one instance during OAuth setup: scaling or restarting before reveal loses the in-memory transfer. A paid always-on service can improve availability, but this design still does not persist OAuth tokens on Render. GitHub secrets and the Actions enablement variable must be configured separately as described below. Do not set `YOUTUBE_AUTOMATION_ENABLED=true` until all four GitHub secrets are present and checked.

## 3. Configure GitHub Actions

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
