from pathlib import Path
import json
import os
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
        self.config = self.lead / ".orc/config.yaml"
        self.knowledge = self.lead / ".orc/knowledge"
        for name in ("skills/orc", ".orc/roles"):
            shutil.copytree(repo / name, self.lead / name, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("bootstrap-quwa.py", "install-orc.py", "AGENTS.md", "RULES.md",
                     ".orc/config.yaml", ".orc/.gitignore"):
            shutil.copyfile(repo / name, self.lead / name)
        self.knowledge.mkdir()
        for name in ("frontend", "backend"):
            self.external(self.root, name)

    def external(self, root, role):
        path = root / role
        path.mkdir(exist_ok=True)
        (path / "AGENTS.md").write_text("Existing repo guide")
        (path / "STANDARDS.md").write_text(
            f"# {role}\n## Non-negotiables\n- Preserve external files\n## Required checks\n- Verify behavior\n"
        )

    def project(self, root, command):
        return subprocess.run([sys.executable, "-B", root / "orchestrator/skills/orc/scripts/project.py",
                               "--root", root, command], capture_output=True, text=True)

    def package(self, dest):
        return subprocess.run([sys.executable, "-IB", self.lead / "install-orc.py", "--package", dest],
                              capture_output=True, text=True)

    def add_topics(self):
        self.config.write_text(self.config.read_text().replace("knowledge: {}\n", """knowledge:
  common:
    roles: all
    when: Vocabulary
  checks:
    roles: [qa]
    when: Acceptance
""", 1))
        for path in ("common/nested/empty", "common/.hidden-tree", "checks", "unlisted", ".root-hidden"):
            (self.knowledge / path).mkdir(parents=True)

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
        return result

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
        context = self.project(self.root, "context")
        self.assertEqual(context.returncode, 0, context.stderr)
        context = json.loads(context.stdout)
        internal = {"reviewer", "qa", "code-standards-reviewer"}
        self.assertEqual(set(context["roles"]), internal | {"frontend", "backend"})
        for role, row in context["roles"].items():
            self.assertTrue(row["checks"])
            self.assertTrue(row["non_negotiables"])
            guides = [context["guides"][i] for i in row["guides"]]
            path = Path("orchestrator/.orc/roles") / role if role in internal else Path(role)
            self.assertEqual(row["card"], (path / "STANDARDS.md").as_posix())
            self.assertIn(str(path / "AGENTS.md"), guides)
            if role in internal:
                self.assertIn(str(path / "RULES.md"), guides)
            else:
                self.assertEqual((self.root / path / "AGENTS.md").read_text(), "Existing repo guide")
        self.assertFalse((self.lead / ".orc/local").exists())

    def test_portable_export_preserves_knowledge_and_only_registered_internal_policy(self):
        self.bootstrap()
        empty = self.root / "empty-export"
        initial = self.package(empty)
        self.assertEqual(initial.returncode, 0, initial.stderr)
        self.assertEqual(list((empty / "orchestrator/.orc/knowledge").iterdir()), [])
        self.add_topics()
        file = self.knowledge / "common/nested/raw"
        file.write_bytes(b"\x00\xff\x80\r\n")
        for path in ("common/nested/.private", "common/.hidden-tree/notes", "unlisted/notes", ".root-hidden/notes"):
            (self.knowledge / path).write_bytes(b"not exported")
        gitignore = self.lead / ".orc/.gitignore"
        gitignore.write_text("/local/\n# Keep project exclusions byte-for-byte\n")
        # Registered directory deliberately differs from the role ID.
        roles = self.lead / ".orc/roles"
        renamed = roles / "quality-desk"
        (roles / "qa").rename(renamed)
        (roles / "qa").mkdir()
        (roles / "qa/AGENTS.md").write_text("Unregistered policy")
        (renamed / "private.log").write_text("not policy")
        old = "cwd: orchestrator/.orc/roles/qa\n"
        self.config.write_text(self.config.read_text().replace(old, "cwd: orchestrator/.orc/roles/quality-desk\n"))
        runtime = self.lead / ".orc/local"
        runtime.mkdir(mode=0o700)
        state = runtime / "state.json"
        state.write_text('{"preferences":{"peers":true,"recovery":false},"feature":null}')
        state.chmod(0o600)
        (runtime / "history.json").write_text("private")
        dest = self.root / "portable"
        exported = self.package(dest)
        self.assertEqual(exported.returncode, 0, exported.stderr)
        self.assertEqual(exported.stdout.rpartition("(")[2], initial.stdout.rpartition("(")[2])
        config = dest / "orchestrator/.orc"
        self.assertEqual((config / "config.yaml").read_bytes(), self.config.read_bytes())
        self.assertEqual((config / ".gitignore").read_bytes(), gitignore.read_bytes())
        self.assertEqual(sorted(p.name for p in (config / "roles/quality-desk").iterdir()),
                         ["AGENTS.md", "RULES.md", "STANDARDS.md"])
        self.assertEqual((config / "roles/quality-desk/STANDARDS.md").read_bytes(),
                         (renamed / "STANDARDS.md").read_bytes())
        self.assertTrue((dest / "orchestrator/skills/orc/requirements.txt").is_file())
        self.assertTrue((dest / "setup.sh").stat().st_mode & 0o100)
        self.assertEqual((config / "knowledge/common/nested/raw").read_bytes(), file.read_bytes())
        self.assertEqual(list((config / "knowledge/common/nested/empty").iterdir()), [])
        self.assertEqual(list((config / "knowledge/checks").iterdir()), [])
        for name in ("local", "standards", "project.json", "roles/qa", "knowledge/unlisted", "knowledge/.root-hidden",
                     "knowledge/common/.hidden-tree", "knowledge/common/nested/.private"):
            self.assertFalse((config / name).exists())
        for name in ("frontend", "backend", "reviewer", "qa", "STANDARDS.md", ".agents"):
            self.assertFalse((dest / name).exists())

        self.assertNotEqual(self.project(dest, "validate").returncode, 0)
        for role in ("frontend", "backend"):
            self.external(dest, role)
        subprocess.run([sys.executable, "-IB", dest / "orchestrator/bootstrap-quwa.py"], check=True, capture_output=True)
        result = self.project(dest, "validate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["gates"], {"review": "reviewer", "qa": "qa"})
        scoped = json.loads(self.project(dest, "context").stdout)
        self.assertEqual(scoped["roles"]["qa"]["card"], "orchestrator/.orc/roles/quality-desk/STANDARDS.md")
        self.assertIn("orchestrator/.orc/roles/reviewer/AGENTS.md", scoped["guides"])
        self.assertNotEqual(self.package(dest).returncode, 0)
        self.assertEqual((dest / "frontend/AGENTS.md").read_text(), "Existing repo guide")

    def test_export_refuses_redirected_or_nonregular_knowledge_entries(self):
        self.bootstrap()
        self.add_topics()
        dest = self.root / "portable"
        entry = self.knowledge / "common/nested/unshareable"
        for creator in (lambda: entry.symlink_to(self.root / "frontend"),
                        lambda: entry.symlink_to("absent"), lambda: os.mkfifo(entry)):
            creator()
            result = self.package(dest)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(str(entry), result.stderr)
            self.assertFalse(dest.exists())
            entry.unlink()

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
        for policy in ("frontend/AGENTS.md", "backend/STANDARDS.md", "orchestrator/.orc/roles/qa/RULES.md",
                       "orchestrator/.orc/roles/code-standards-reviewer/AGENTS.md",
                       "orchestrator/.orc/roles/code-standards-reviewer/STANDARDS.md"):
            with self.subTest(policy=policy):
                path = self.root / policy
                saved = path.read_bytes()
                path.unlink()
                self.assertIn(path.name if policy != "frontend/AGENTS.md" else "frontend",
                              self.bootstrap(reject=True).stderr)
                self.assertFalse(path.exists())
                self.assertFalse(launcher.exists())
                path.write_bytes(saved)
