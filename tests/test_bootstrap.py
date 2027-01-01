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
        policy = self.lead / ".orc/roles/qa/RULES.md"
        inode = policy.stat().st_ino
        self.bootstrap()
        self.assertEqual(policy.stat().st_ino, inode)
        self.assertFalse((self.root / "qa").exists())
        self.assertFalse((self.root / "reviewer").exists())
        context = json.loads(subprocess.check_output([
            sys.executable, "-B", self.lead / "skills/orc/scripts/project.py",
            "--root", self.root, "context",
        ]))
        for role in ("reviewer", "qa", "frontend", "backend"):
            row = context["roles"][role]
            self.assertTrue(row["checks"])
            self.assertTrue(row["non_negotiables"])
            guides = [context["guides"][i] for i in row["guides"]]
            if role in ("reviewer", "qa"):
                for name in ("AGENTS.md", "RULES.md"):
                    path = Path("orchestrator/.orc/roles") / role / name
                    self.assertIn(str(path), guides)
                    self.assertEqual((self.root / path).read_bytes(), (self.lead / ".orc/roles" / role / name).read_bytes())
            else:
                self.assertIn(f"{role}/AGENTS.md", guides)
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
        self.assertFalse((dest / "reviewer").exists())
        self.assertFalse((dest / "qa").exists())
        self.assertTrue((dest / "setup.sh").stat().st_mode & 0o100)
        for role in ("frontend", "backend"):
            (dest / role).mkdir()
            (dest / role / "AGENTS.md").write_text("adopted")
        subprocess.run([sys.executable, "-IB", dest / "orchestrator/bootstrap-quwa.py"], check=True, capture_output=True)
        result = subprocess.check_output([sys.executable, "-B", dest / "orchestrator/skills/orc/scripts/project.py",
                                          "--root", dest, "validate"])
        self.assertEqual(json.loads(result)["gates"], {"review": "reviewer", "qa": "qa"})
        dest_context = json.loads(subprocess.check_output([
            sys.executable, "-B", dest / "orchestrator/skills/orc/scripts/project.py",
            "--root", dest, "context",
        ]))
        for role in ("reviewer", "qa"):
            guides = [dest_context["guides"][i] for i in dest_context["roles"][role]["guides"]]
            self.assertIn(f"orchestrator/.orc/roles/{role}/AGENTS.md", guides)
        self.assertFalse((dest / "reviewer").exists())
        self.assertFalse((dest / "qa").exists())
        self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
        self.assertEqual((dest / "frontend/AGENTS.md").read_text(), "adopted")

    def test_collision_redirect_or_missing_policy_stops_before_publication(self):
        launcher = self.root / "setup.sh"
        launcher.write_text("Local launcher")
        self.bootstrap(reject=True)
        self.assertEqual(launcher.read_text(), "Local launcher")
        launcher.unlink()
        target = self.root / "outside.sh"
        target.write_text("Target")
        launcher.symlink_to(target)
        self.bootstrap(reject=True)
        self.assertEqual(target.read_text(), "Target")
        self.assertFalse((self.root / "qa").exists())
        self.assertFalse((self.root / "reviewer").exists())
        launcher.unlink()
        (self.lead / ".orc/roles/qa/RULES.md").unlink()
        self.bootstrap(reject=True)
        self.assertFalse(launcher.exists())
        shutil.copyfile(
            Path(__file__).resolve().parents[1] / ".orc/roles/qa/RULES.md",
            self.lead / ".orc/roles/qa/RULES.md",
        )
        (self.lead / ".orc/standards/backend.md").unlink()
        self.bootstrap(reject=True)
        self.assertFalse(launcher.exists())
