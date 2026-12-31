import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        repo = self.home / "source tree"
        self.kit = repo / "skills" / "orc"
        self.kit.mkdir(parents=True)
        self.script = repo / "install-orc.py"
        shutil.copyfile(
            Path(__file__).resolve().parents[1] / self.script.name, self.script
        )
        (self.kit / "SKILL.md").write_text("skill")
        self.target = self.home / ".agents" / "skills" / "orc"

    def install(self, *, conflict=False):
        result = subprocess.run(
            [sys.executable, "-I", self.script],
            cwd=self.home,
            env={**os.environ, "HOME": str(self.home)},
            capture_output=True,
            text=True,
        )
        if conflict:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("install-orc:", result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_standalone_and_repeatable_after_use(self):
        scripts = self.kit / "scripts"
        (scripts / "__pycache__").mkdir(parents=True)
        (scripts / "__pycache__" / "cached.pyc").write_bytes(b"cache")
        (scripts / "helper.py").write_text("print(42)")
        (self.kit.parent / "unrelated").mkdir()
        self.install()
        helper = self.target / "scripts" / "helper.py"
        self.assertEqual(list(helper.parent.iterdir()), [helper])
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])
        self.assertFalse(helper.samefile(scripts / "helper.py"))
        cache = helper.parent / "__pycache__"
        cache.mkdir()
        self.install()
        self.assertTrue(cache.is_dir())
        shutil.rmtree(self.script.parent)
        self.assertEqual(helper.read_text(), "print(42)")
        self.assertEqual((self.target / "SKILL.md").read_text(), "skill")

    def test_existing_file_or_unrelated_directory(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_text("mine")
        self.install(conflict=True)
        self.assertEqual(self.target.read_text(), "mine")
        self.target.unlink()
        self.target.mkdir()
        (self.target / "notes").write_text("keep")
        self.install(conflict=True)
        self.assertEqual((self.target / "notes").read_text(), "keep")
        self.assertFalse((self.target / "SKILL.md").exists())

    def test_same_size_local_edit_is_not_overwritten(self):
        self.install()
        guide = self.target / "SKILL.md"
        guide.write_text("local")
        self.install(conflict=True)
        self.assertEqual(guide.read_text(), "local")

    def test_linked_source_entry_is_not_copied(self):
        (self.kit / "extra").symlink_to(self.script)
        self.install(conflict=True)
        self.assertFalse(self.target.exists())

    def test_linked_destinations_are_not_followed(self):
        outside = self.home / "outside"
        outside.mkdir()
        for link in (self.home / ".agents", self.target.parent, self.target):
            with self.subTest(link=link):
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(outside)
                self.install(conflict=True)
                self.assertTrue(link.is_symlink())
                self.assertEqual(list(outside.iterdir()), [])
                link.unlink()
