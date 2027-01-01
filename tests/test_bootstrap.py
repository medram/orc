from pathlib import Path
import json
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="new quwa workspace ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        repo = Path(__file__).resolve().parents[1]
        self.lead = self.root / "orchestrator"
        self.lead.mkdir()
        for name in ("skills/orc", ".orc/roles", ".orc/standards"):
            shutil.copytree(repo / name, self.lead / name, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("bootstrap-quwa.py", "install-orc.py", "AGENTS.md", "RULES.md", ".orc/project.json"):
            shutil.copyfile(repo / name, self.lead / name)
        for name in ("frontend", "backend"):
            (self.root / name).mkdir()
            (self.root / name / "AGENTS.md").write_text("Existing repo guide")

    def bootstrap(self, *, reject=False):
        result = subprocess.run(
            [sys.executable, "-IB", self.lead / "bootstrap-quwa.py"],
            capture_output=True, text=True,
        )
        if reject:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("bootstrap-quwa:", result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_fresh_workspace_and_repeat_bootstrap(self):
        self.bootstrap()
        launcher = self.root / "setup.sh"
        self.assertTrue(launcher.stat().st_mode & 0o100)
        self.assertEqual(launcher.read_bytes(), (self.lead / "skills/orc/assets/setup.sh").read_bytes())
        policy = self.root / "qa/RULES.md"
        inode = policy.stat().st_ino
        self.bootstrap()
        self.assertEqual(policy.stat().st_ino, inode)
        context = json.loads(subprocess.check_output([
            sys.executable, "-B", self.lead / "skills/orc/scripts/project.py",
            "--root", self.root, "context",
        ]))
        for role in ("reviewer", "qa", "frontend", "backend"):
            row = context["roles"][role]
            self.assertTrue(row["checks"])
            self.assertTrue(row["non_negotiables"])
            if role in ("reviewer", "qa"):
                for name in ("AGENTS.md", "RULES.md"):
                    path = Path(role) / name
                    self.assertIn(str(path), [context["guides"][i] for i in row["guides"]])
                    self.assertEqual((self.root / path).read_bytes(), (self.lead / ".orc/roles" / path).read_bytes())
            else:
                self.assertEqual((self.root / role / "AGENTS.md").read_text(), "Existing repo guide")
        self.assertFalse((self.lead / ".orc/local").exists())

    def test_portable_export_excludes_private_state_and_external_repositories(self):
        self.bootstrap()
        runtime = self.lead / ".orc/local"
        runtime.mkdir(mode=0o700)
        state = runtime / "state.json"
        state.write_text('{"preferences":{"peers":true,"recovery":false},"feature":null}')
        state.chmod(0o600)
        (self.lead / ".orc/roles/qa/private.log").write_text("not policy")
        dest = self.root / "portable"
        command = [sys.executable, "-IB", self.lead / "install-orc.py", "--package", dest]
        subprocess.run(command, check=True, capture_output=True)
        self.assertFalse((dest / "orchestrator/.orc/local").exists())
        self.assertFalse((dest / "orchestrator/.orc/roles/qa/private.log").exists())
        self.assertFalse((dest / "frontend").exists())
        self.assertTrue((dest / "setup.sh").stat().st_mode & 0o100)
        for role in ("frontend", "backend"):
            (dest / role).mkdir()
            (dest / role / "AGENTS.md").write_text("adopted")
        subprocess.run([sys.executable, "-IB", dest / "orchestrator/bootstrap-quwa.py"], check=True, capture_output=True)
        result = subprocess.check_output([sys.executable, "-B", dest / "orchestrator/skills/orc/scripts/project.py",
                                          "--root", dest, "validate"])
        self.assertEqual(json.loads(result)["gates"], {"review": "reviewer", "qa": "qa"})
        self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
        self.assertEqual((dest / "frontend/AGENTS.md").read_text(), "adopted")

    def test_collision_redirect_or_missing_card_stops_before_publication(self):
        qa = self.root / "qa"
        qa.mkdir()
        policy = qa / "RULES.md"
        policy.write_text("Local policy")
        self.bootstrap(reject=True)
        self.assertEqual(policy.read_text(), "Local policy")
        self.assertFalse((self.root / "setup.sh").exists())
        policy.unlink()
        alias = self.root / "reviewer"
        alias.symlink_to(qa, target_is_directory=True)
        self.bootstrap(reject=True)
        self.assertEqual(list(qa.iterdir()), [])
        alias.unlink()
        (self.lead / ".orc/standards/backend.md").unlink()
        self.bootstrap(reject=True)
        self.assertFalse((self.root / "setup.sh").exists())
