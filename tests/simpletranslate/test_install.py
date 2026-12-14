from pathlib import Path
import os
import subprocess
import tempfile
import unittest


class InstallTest(unittest.TestCase):
    def test_staged_install_and_remove(self):
        root = Path(__file__).resolve().parents[2]
        binary = Path(os.environ.get("SIMPLETRANSLATE_BUILD_DIR", root/"build"))/"simpletranslate"
        if not binary.is_file():
            self.skipTest("Build with make simpletranslate first")
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, DESTDIR=tmp)
            local = Path(tmp)/"usr/local"
            subprocess.run(["./install-simpletranslate.sh", "--copy-built"], cwd=root,
                           env=env, check=True)
            executable = local/"bin/simpletranslate"
            self.assertEqual(executable.read_bytes(), binary.read_bytes())
            subprocess.run([str(executable), "--check"], cwd=tmp, env=env, check=True)
            desktop = local/"share/applications/org.simplesuite.Simpletranslate.desktop"
            assets = local/"share/simplesuite/simpletranslate"
            self.assertIn("Exec=simpletranslate %F", desktop.read_text())
            self.assertTrue((assets/"simpletranslate.svg").exists())
            other = local/"bin/unrelated"
            other.write_text("keep")
            subprocess.run(["./uninstall-simpletranslate.sh"], cwd=root, env=env, check=True)
            self.assertFalse(any(p.exists() for p in (assets, desktop, executable)))
            self.assertEqual(other.read_text(), "keep")
