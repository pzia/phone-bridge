from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class UpdateIntegrationTests(unittest.TestCase):
    def run_command(self, command: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(command, text=True, capture_output=True, env=env, timeout=60)

    def git(self, repository: Path, *arguments: str) -> None:
        result = self.run_command(["git", "-C", str(repository), *arguments])
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_update_pulls_local_fixture_and_preserves_user_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            remote = base / "remote.git"
            work = base / "work"
            publisher = base / "publisher"
            install_root = base / "install"
            bin_dir = base / "bin"
            config_home = base / "config"
            state_dir = base / "runtime"
            result = self.run_command(["git", "init", "--bare", str(remote)])
            self.assertEqual(result.returncode, 0, result.stderr)
            result = self.run_command(["git", "clone", str(remote), str(work)])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.git(work, "config", "user.email", "fixture@example.invalid")
            self.git(work, "config", "user.name", "Fixture")
            self.git(work, "checkout", "-b", "main")
            shutil.copytree(ROOT / "src", work / "src")
            (work / "scripts").mkdir()
            shutil.copy2(ROOT / "scripts" / "install.py", work / "scripts" / "install.py")
            shutil.copy2(ROOT / "phone-bridge", work / "phone-bridge")
            (work / "phone-bridge").chmod(0o755)
            (work / "README.md").write_text("fixture\n", encoding="utf-8")
            self.git(work, "add", "--", "src", "scripts/install.py", "phone-bridge", "README.md")
            self.git(work, "commit", "-m", "fixture initial")
            self.git(work, "push", "-u", "origin", "main")

            installed = self.run_command([
                sys.executable, str(ROOT / "scripts" / "install.py"),
                "--repo", str(work), "--install-root", str(install_root), "--bin-dir", str(bin_dir),
            ])
            self.assertEqual(installed.returncode, 0, installed.stderr)
            config = config_home / "phone-bridge" / "profiles.toml"
            config.parent.mkdir(parents=True)
            config.write_text("# configuration utilisateur à conserver\n", encoding="utf-8")
            state_dir.mkdir(parents=True)
            state = state_dir / "state.json"
            state.write_text('{"backend":"mock","active":true,"profile":"demo"}\n', encoding="utf-8")
            config_before = config.read_bytes()
            state_before = state.read_bytes()

            result = self.run_command(["git", "clone", "--branch", "main", str(remote), str(publisher)])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.git(publisher, "config", "user.email", "fixture@example.invalid")
            self.git(publisher, "config", "user.name", "Fixture")
            version_file = publisher / "src" / "phone_bridge" / "__init__.py"
            version_file.write_text('__version__ = "0.1.1"\n', encoding="utf-8")
            self.git(publisher, "add", "--", "src/phone_bridge/__init__.py")
            self.git(publisher, "commit", "-m", "fixture update")
            self.git(publisher, "push", "origin", "main")

            environment = os.environ.copy()
            environment.update({
                "PHONE_BRIDGE_REPO": str(work),
                "PHONE_BRIDGE_INSTALL_ROOT": str(install_root),
                "PHONE_BRIDGE_BIN_DIR": str(bin_dir),
                "XDG_CONFIG_HOME": str(config_home),
                "XDG_DATA_HOME": str(base / "data"),
                "XDG_STATE_HOME": str(base / "state"),
                "PHONE_BRIDGE_STATE_DIR": str(state_dir),
                "GIT_TERMINAL_PROMPT": "0",
            })
            updated = self.run_command([
                sys.executable, str(ROOT / "phone-bridge"), "update", "--repo", str(work),
            ], env=environment)
            self.assertEqual(updated.returncode, 0, updated.stderr or updated.stdout)
            self.assertEqual(config.read_bytes(), config_before)
            self.assertEqual(state.read_bytes(), state_before)
            self.assertIn('"configuration_modifiee": false', updated.stdout)
            self.assertIn('"state_modifie": false', updated.stdout)
            version = self.run_command([str(bin_dir / "phone-bridge"), "--version"])
            self.assertEqual(version.returncode, 0, version.stderr)
            self.assertIn("0.1.1", version.stdout)


if __name__ == "__main__":
    unittest.main()
