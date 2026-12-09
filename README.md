# Football Bot

**API Key must be stored in GitHub Secrets, never hardcoded.**

This project polls API-Sports and publishes one original, graphics-only scoreboard video for each completed fixture. It does not use match footage, team logos, or copyrighted audio.

## 1. Run the dashboard locally

### Portable Windows app

Download `FootballBotDashboard.exe` from the [latest GitHub Release](https://github.com/aslaykii/auto.youtube-/releases/latest), then double-click it. A console window runs the local server and opens the setup page in your browser. Keep the console window open while connecting your channel; close it to stop the server. The app binds only to this computer and contains no API keys, Google credentials, refresh tokens, or GitHub credentials. It does not configure GitHub or upload videos. The executable is not code-signed, so Windows may show an unknown-publisher warning.

If it says the dashboard port is already in use, close the other Football Bot dashboard window and start this one again.

To build the same executable from source on Windows with Python 3.11, run `.\build-windows-exe.ps1`. The script uses an isolated `.build-venv` and writes the executable to `dist\FootballBotDashboard.exe`; close any running copy first.

### Start from source

1. **Start the app:** install Git and Python 3.11 or newer. After cloning the repository, double-click `start-dashboard.bat`. Or clone and start it from PowerShell:
   ```powershell
   git clone https://github.com/aslaykii/auto.youtube-.git "$HOME\football-bot"
   Set-Location "$HOME\football-bot"
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\start-dashboard.bat
   ```
   The launcher creates `.venv`, installs dependencies, starts the server on this computer, and opens the page. Keep its window open; press Ctrl+C there to stop it. No Google credentials are typed into PowerShell.
2. In the page, follow the guided steps:
   - Open the linked Google Cloud page and enable **YouTube Data API v3** for your project.
   - Open Google's consent setup, choose the audience, and add your account as a test user if the app is in testing.
   - Open **Credentials → Create credentials → OAuth client ID → Web application**. Add the exact redirect URI shown on the page: `http://localhost:8765/oauth/callback`.
   - Google must create the OAuth client for you. Paste its Client ID and Client Secret into the page, then choose **Save on this computer**. These values stay only in the local server's memory until you stop it; the dashboard does not save them to browser storage, files, logs, or the repository.
3. Choose the prominent **Connect YouTube with Google** button. It opens Google's standard consent/sign-in page in your browser. Enter your Google password only on `accounts.google.com`; the app never asks for or sees it. Personally approve Google's consent screen. This approval cannot be completed automatically by the dashboard.
4. After returning to the dashboard, choose **Reveal refresh token once** only when ready to copy it into the GitHub Actions secret `YOUTUBE_REFRESH_TOKEN`. The token is held in server memory for up to ten minutes, shown only after that explicit action, and not saved to disk. The page cannot add the GitHub secret for you; add it manually in the repository's **Settings → Secrets and variables → Actions**. Do not paste credentials into chat or commit them.

The OAuth flow requests only the `youtube.upload` scope. Google refresh tokens for an external OAuth consent screen left in **Testing** may expire after seven days; publish/configure the consent screen appropriately for unattended use, and complete any Google verification it requires.

For a manual Python setup instead of the Windows launcher:
   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```
   Then run `python -m football_bot.oauth_server` from the repository root.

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
| `YOUTUBE_REFRESH_TOKEN` | Refresh token revealed once by the local dashboard |

Add the Actions **variable** `YOUTUBE_AUTOMATION_ENABLED` with value `true` only after all four secrets are set and verified. Until then, the publishing job is skipped; it makes no API calls or uploads. The workflow never prints secret values.

The football API key may be stored as the repository secret `TESTTEST` (the current setup); the publishing workflow maps it to `FOOTBALL_API_KEY` and falls back to the legacy `FOOTBALL_API_KEY` secret if `TESTTEST` is not present. Use the **Test API-Sports key** workflow in the Actions tab → **Run workflow** for a safe fixtures-only check. It requests today's fixtures and prints the count plus up to five team/status lines. It has read-only repository permission and no YouTube credentials or upload code. The key is passed only through the Actions secret environment; diagnostic messages classify HTTP authorization/quota errors, network problems, malformed responses, and API-reported errors without printing the key, headers, or raw response.

If the test reports **401/403**, replace `TESTTEST` with an active API-Sports key and confirm the account/plan permits the fixtures endpoint. **429** indicates a rate/quota limit; check the plan allowance and retry after it resets. Network timeout/connection errors require checking the runner's network or API-Sports availability. After addressing the likely cause, run the manual workflow again.

`TESTTEST` enables only API-Sports fixture access. It does not connect YouTube or enable uploads. YouTube publishing still requires all three YouTube secrets (`YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, and `YOUTUBE_REFRESH_TOKEN`) as well as `YOUTUBE_AUTOMATION_ENABLED=true`, which stays unset until you explicitly configure it.

The dashboard's **Enable automation in GitHub** action requires separate confirmations that you connected YouTube and saved its refresh token, checked all four secrets, and approve scheduled public uploads. It then asks for a final confirmation, copies `true`, and opens GitHub's Actions variables settings; you must paste it into `YOUTUBE_AUTOMATION_ENABLED` and save there. **Pause automation in GitHub** similarly asks for confirmation, copies `false`, and opens the same settings page; save the value there to stop publishing. These actions do not authenticate to GitHub, change the setting, trigger a workflow, or upload a video. The checklist is your confirmation—the dashboard cannot inspect GitHub secrets or validate the pasted values. With the variable set to `false` or unset, the publisher exits before making API calls. Once enabled, scheduled runs may publish public videos automatically without another per-video confirmation.

One-click activation is intentionally not available: changing repository variables through an app would require GitHub authorization with repository write access. This dashboard does not request or store GitHub credentials or tokens; the final variable save is performed directly by you in GitHub.

The workflow runs every 15 minutes and can also be started manually from the Actions tab. Unit tests run each time; the publishing job is skipped (not failed) unless `YOUTUBE_AUTOMATION_ENABLED` is exactly `true`. Fixture polling may therefore lag a final status by up to about 15 minutes, plus queue time. When enabled, it makes up to 96 API-Sports date queries per day. Check your API-Sports plan for its request allowance.

Runs are serialized. After each successful public upload, the fixture ID is saved to `state/uploaded-fixtures.json`; a final workflow step commits that state to `main`, including when a later fixture fails. This prevents normal subsequent runs from uploading the same fixture again. If YouTube accepts an upload but does not confirm public visibility, the fixture and video ID are instead recorded for manual review and automatic retries stop, avoiding repeated private uploads. Resolve the visibility issue in Google/YouTube, review the video in YouTube Studio, then remove its entry from `manual_review_fixture_ids` to retry. If an upload succeeds but state persistence fails, manually check the channel before retrying.

Videos are explicitly requested as **public**, and an upload is recorded as complete only when YouTube confirms public visibility. Visibility is never silently changed. YouTube quota, channel eligibility, or Google's API-project verification and audit restrictions may prevent public uploads. In particular, videos uploaded through an unaudited YouTube API project may be restricted to private visibility until the project passes Google's audit; restricted uploads are not silently retried as public. Review current YouTube Data API quota, OAuth consent-screen verification, and publishing requirements before enabling the workflow. Each upload consumes YouTube quota; a busy day may exceed a project's allowance.

To try the renderer locally without making an upload, use the unit tests: `python -m unittest discover -s tests`.
