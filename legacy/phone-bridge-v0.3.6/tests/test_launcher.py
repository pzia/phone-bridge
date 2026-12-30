import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from phone_bridge.launcher import install_launcher


class LauncherTests(unittest.TestCase):
    def test_launcher(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"XDG_DATA_HOME": td}):
            path = install_launcher("mobile-shokz")
            text = path.read_text()
            self.assertIn("phone-bridge toggle mobile-shokz", text)
            self.assertTrue(path.is_file())
