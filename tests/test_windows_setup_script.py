import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "start-dashboard.ps1").read_text(encoding="utf-8")
LAUNCHER = (ROOT / "start-dashboard.bat").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
BUILD_SCRIPT = (ROOT / "build-windows-exe.ps1").read_text(encoding="utf-8")
BUILD_REQUIREMENTS = (ROOT / "requirements-build.txt").read_text(encoding="utf-8")


class WindowsSetupScriptTests(unittest.TestCase):
    def test_setup_checks_python_and_installs_into_project_venv(self):
        self.assertIn('[version]"3.11"', SCRIPT)
        self.assertIn('".venv\\Scripts\\python.exe"', SCRIPT)
        self.assertIn("-m pip install -r", SCRIPT)
        self.assertIn("requirements.txt", SCRIPT)

    def test_launcher_does_not_prompt_or_pass_oauth_credentials(self):
        self.assertNotIn("Read-Host", SCRIPT)
        self.assertNotIn("GOOGLE_CLIENT_SECRET =", SCRIPT)
        self.assertIn('"GOOGLE_CLIENT_SECRET"', SCRIPT)
        self.assertIn("start-dashboard.ps1", LAUNCHER)
        self.assertIn('$startInfo.Arguments = "-m football_bot.oauth_server"', SCRIPT)

    def test_script_starts_local_server_and_documents_exact_google_redirect(self):
        self.assertIn('Invoke-WebRequest -Uri "$dashboardUrl/healthz"', SCRIPT)
        self.assertIn("http://localhost:8765", SCRIPT)
        self.assertIn(
            "http://localhost:8765/oauth/callback",
            README,
        )
        self.assertIn("start-dashboard.bat", README)
        self.assertIn("git clone https://github.com/aslaykii/auto.youtube-.git", README)

    def test_portable_executable_build_is_one_file_and_includes_dashboard_html(self):
        self.assertIn("--onefile", BUILD_SCRIPT)
        self.assertIn("--add-data", BUILD_SCRIPT)
        self.assertIn("football_bot\\dashboard.html;football_bot", BUILD_SCRIPT)
        self.assertIn("Close the running FootballBotDashboard.exe", BUILD_SCRIPT)
        self.assertIn("pyinstaller", BUILD_REQUIREMENTS.lower())
        self.assertIn("FootballBotDashboard.exe", README)

    def test_dashboard_automation_controls_require_review_and_preserve_manual_save(self):
        dashboard = (ROOT / "football_bot" / "dashboard.html").read_text(
            encoding="utf-8"
        )
        self.assertIn('id="automation-review-confirmation"', dashboard)
        self.assertIn('id="enable-automation" class="button" type="button" disabled', dashboard)
        self.assertIn('id="pause-automation"', dashboard)
        self.assertIn("This page does not change the setting or start an upload.", dashboard)
        self.assertIn("settings/variables/actions", dashboard)
        self.assertIn('          "true",\n', dashboard)
        self.assertIn('          "false",\n', dashboard)

    def test_dashboard_promotes_google_oauth_without_handling_gmail_passwords(self):
        dashboard = (ROOT / "football_bot" / "dashboard.html").read_text(
            encoding="utf-8"
        )
        self.assertIn('id="connect-button" class="button primary-action"', dashboard)
        self.assertIn('window.location.assign("/connect")', dashboard)
        self.assertIn("accounts.google.com", dashboard)
        self.assertIn("never asks for or sees it", dashboard)
        self.assertIn('type="checkbox"', dashboard)
        self.assertIn("automation-oauth-check", dashboard)
        self.assertIn("automation-secrets-check", dashboard)
        self.assertIn("window.confirm(approvalMessage)", dashboard)
        self.assertIn("Paste ${value} into YOUTUBE_AUTOMATION_ENABLED and click Save.", dashboard)

    def test_dashboard_lists_copyable_secret_names_and_collapsible_google_setup(self):
        dashboard = (ROOT / "football_bot" / "dashboard.html").read_text(
            encoding="utf-8"
        )
        for secret_name in (
            "FOOTBALL_API_KEY",
            "YOUTUBE_CLIENT_ID",
            "YOUTUBE_CLIENT_SECRET",
            "YOUTUBE_REFRESH_TOKEN",
        ):
            self.assertIn(f'data-copy="{secret_name}"', dashboard)
        self.assertIn("<details class=\"wizard-details\">", dashboard)
        self.assertIn("First-time Google setup (about 5 minutes)", dashboard)
        self.assertIn('data-copy="YOUTUBE_AUTOMATION_ENABLED"', dashboard)

    def test_publisher_job_is_skipped_when_automation_variable_is_not_true(self):
        workflow = (ROOT / ".github" / "workflows" / "run-bot.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("  tests:\n", workflow)
        self.assertIn("  publish:\n    needs: tests\n", workflow)
        self.assertIn("if: vars.YOUTUBE_AUTOMATION_ENABLED == 'true'", workflow)


if __name__ == "__main__":
    unittest.main()
