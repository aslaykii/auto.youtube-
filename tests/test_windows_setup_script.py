import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "start-dashboard.ps1").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")


class WindowsSetupScriptTests(unittest.TestCase):
    def test_setup_checks_python_and_installs_into_project_venv(self):
        self.assertIn('[version]"3.11"', SCRIPT)
        self.assertIn('".venv\\Scripts\\python.exe"', SCRIPT)
        self.assertIn("-m pip install -r", SCRIPT)
        self.assertIn("requirements.txt", SCRIPT)

    def test_oauth_secret_is_prompted_securely_and_never_used_as_argument(self):
        self.assertIn('Read-Host "Google OAuth Client Secret" -AsSecureString', SCRIPT)
        self.assertIn("SecureStringToBSTR", SCRIPT)
        self.assertIn("ZeroFreeBSTR", SCRIPT)
        self.assertIn("Remove-Item Env:\\GOOGLE_CLIENT_SECRET", SCRIPT)
        self.assertIn('$startInfo.Arguments = "-m football_bot.oauth_server"', SCRIPT)

    def test_script_starts_local_server_and_documents_exact_google_redirect(self):
        self.assertIn('$healthUrl = "$dashboardUrl/healthz"', SCRIPT)
        self.assertIn("http://localhost:8765", SCRIPT)
        self.assertIn(
            "http://localhost:8765/oauth/callback",
            README,
        )
        self.assertIn(".\\start-dashboard.ps1", README)
        self.assertIn("git clone https://github.com/aslaykii/auto.youtube-.git", README)


if __name__ == "__main__":
    unittest.main()
