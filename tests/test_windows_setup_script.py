import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "start-dashboard.ps1").read_text(encoding="utf-8")
LAUNCHER = (ROOT / "start-dashboard.bat").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")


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


if __name__ == "__main__":
    unittest.main()
