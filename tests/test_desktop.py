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


if __name__ == "__main__":
    unittest.main()
