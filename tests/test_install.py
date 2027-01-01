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

    def install(self, *args, conflict=False):
        result = subprocess.run(
            [sys.executable, "-IB", self.script, *args],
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
        return result

    def test_check_is_read_only_and_describes_drift(self):
        result = self.install("--check", conflict=True)
        self.assertIn("Not installed", result.stderr)
        self.assertFalse((self.home / ".agents").exists())
        (self.kit / "helper").write_text("ignored contents")
        self.install()
        (self.target / "__pycache__").mkdir()
        self.assertIn("In sync", self.install("--check").stdout)
        (self.target / "helper").chmod(0o755)
        (self.target / "SKILL.md").write_text("local")
        (self.target / "notes").write_text("private")
        (self.kit / "new").touch()
        result = self.install("--check", conflict=True)
        self.assertEqual(result.stderr.splitlines()[1:], [
            "changed: SKILL.md", "changed: helper", "missing: new", "extra: notes",
        ])
        self.assertEqual((self.target / "SKILL.md").read_text(), "local")
        self.assertFalse((self.target / "new").exists())
        self.assertEqual((self.target / "notes").read_text(), "private")
        self.assertEqual((self.target / "helper").stat().st_mode & 0o777, 0o755)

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

    def test_approved_update_requires_idle_and_keeps_the_exact_previous_tree(self):
        source = Path(__file__).resolve().parents[1] / "skills/orc"
        shutil.copytree(source, self.kit, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        root = self.home / "project"
        root.mkdir()
        subprocess.run([sys.executable, "-B", self.kit / "scripts/project.py", "--root", root,
                        "init", "--name", "Demo"], stdout=subprocess.DEVNULL, check=True)
        self.install()
        local = self.target / "local"
        local.write_text("keep local changes")
        (self.target / "SKILL.md").write_text("operator-edited")
        check = self.install("--check", conflict=True)
        version = check.stderr.splitlines()[0].split("bundled: ")[1]
        args = ("--root", str(root), "--update", version)
        self.install("--root", str(root), "--update", "wrong", conflict=True)
        runtime = root / "orchestrator/.orc/local"
        runtime.mkdir(mode=0o700)
        state = runtime / "state.json"
        state.write_text('{"preferences":{"peers":false,"recovery":true},"feature":"running"}')
        state.chmod(0o600)
        self.assertIn("active feature", self.install(*args, conflict=True).stderr)
        self.assertEqual(local.read_text(), "keep local changes")
        state.unlink()
        config = root / "orchestrator/.orc/config.yaml"
        saved = config.read_bytes()
        config.write_bytes(saved + b"invalid-key: true\n")
        self.assertIn("unknown keys", self.install(*args, conflict=True).stderr)
        self.assertEqual((self.target / "SKILL.md").read_text(), "operator-edited")
        config.write_bytes(saved)
        result = self.install(*args)
        backup = Path(result.stdout.splitlines()[0].removeprefix("Backup: "))
        self.assertEqual((backup / "local").read_text(), "keep local changes")
        self.assertEqual((backup / "SKILL.md").read_text(), "operator-edited")
        self.assertFalse(local.exists())
        self.assertIn("In sync", self.install("--check").stdout)
        self.assertIn("Already installed", self.install(*args).stdout)
        self.assertEqual(list(backup.parent.parent.iterdir()), [backup.parent])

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
                self.install("--check", conflict=True)
                self.install(conflict=True)
                self.assertTrue(link.is_symlink())
                self.assertEqual(list(outside.iterdir()), [])
                link.unlink()
