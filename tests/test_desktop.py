import os
import unittest
from unittest.mock import patch

from football_bot import desktop


class DesktopLauncherTests(unittest.TestCase):
    def test_desktop_launcher_discards_inherited_secrets_and_hosting_settings(self):
        inherited = {
            name: "must-not-be-inherited"
            for name in desktop._INHERITED_SETTINGS_TO_CLEAR
        }
        with patch.dict(os.environ, inherited, clear=True), patch.object(
            desktop.oauth_server,
            "main",
        ) as server_main:
            desktop.main()
            self.assertTrue(
                all(name not in os.environ for name in inherited),
            )
            server_main.assert_called_once_with(open_browser=True)

    def test_desktop_launcher_supports_explicit_local_port_override(self):
        inherited = {
            "PORT": "8765",
            "FOOTBALL_DASHBOARD_PORT": "18765",
            "RENDER": "true",
        }
        with patch.dict(os.environ, inherited, clear=True), patch.object(
            desktop.oauth_server,
            "main",
            side_effect=lambda **kwargs: self.assertEqual(
                os.environ.get("PORT"),
                "18765",
            ),
        ) as server_main:
            desktop.main()

        server_main.assert_called_once_with(open_browser=True)
        self.assertNotIn("PORT", os.environ)
        self.assertNotIn("FOOTBALL_DASHBOARD_PORT", os.environ)
        self.assertNotIn("RENDER", os.environ)


if __name__ == "__main__":
    unittest.main()
