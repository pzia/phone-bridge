import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update_from_zip.py"
spec = importlib.util.spec_from_file_location("phone_bridge_updater", SCRIPT)
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)


class UpdaterTests(unittest.TestCase):
    def test_safe_extract_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            archive = Path(td) / "bad.zip"
            with zipfile.ZipFile(archive, "w") as z: z.writestr("../evil", "x")
            dest = Path(td) / "out"; dest.mkdir()
            with self.assertRaises(ValueError): mod.safe_extract(archive, dest)

    def test_versions(self):
        self.assertLess(mod.parse_version("0.1.0"), mod.parse_version("0.2.0"))
