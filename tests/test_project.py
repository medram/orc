import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills" / "orc" / "scripts")
)
import project


class ProjectTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "sample workspace"
        self.root.mkdir()
        self.registry = self.root / "orchestrator/.orc/project.json"

    def cli(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            project.main(["--root", str(self.root), *args])
        return json.loads(output.getvalue())

    def reject(self, *args):
        before = self.registry.read_bytes() if self.registry.is_file() else None
        errors = StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit) as raised:
            self.cli(*args)
        self.assertNotEqual(raised.exception.code, 0)
        self.assertTrue(errors.getvalue().strip())
        if before is not None:
            self.assertEqual(self.registry.read_bytes(), before)

    def test_single_repo_can_move_with_adopted_guide_and_scoped_specialists(self):
        guide = self.root / "AGENTS.md"
        guide.write_text("local rules")
        self.cli("init", "--name", "One repo", "--limit", "2")
        self.cli(
            "add",
            "app",
            "--template",
            "implementer",
            "--purpose",
            "Own app",
            "--adopt",
            ".",
        )
        self.assertEqual(guide.read_text(), "local rules")
        self.assertFalse((self.root / "RULES.md").exists())
        self.cli(
            "add",
            "research",
            "--template",
            "specialist",
            "--purpose",
            "Trace data",
            "--extra",
            ".",
        )
        self.cli(
            "add",
            "docs",
            "--template",
            "specialist",
            "--purpose",
            "Write docs",
            "--create",
            "staff/docs",
            "--write",
        )
        self.root = self.root.rename(self.root.parent / "moved")
        profile = self.cli("validate")
        self.assertEqual(profile["max_workers"], 2)
        app, research, docs = (
            profile["roles"][name] for name in ("app", "research", "docs")
        )
        self.assertEqual(app["cwd"], ".")
        self.assertTrue(app["write"])
        self.assertEqual(research["cwd"], "orchestrator/.orc/roles/research")
        self.assertEqual(research["extra_dirs"], ["."])
        self.assertFalse(research["write"])
        self.assertIn(
            "Trace data", (self.root / research["cwd"] / "AGENTS.md").read_text()
        )
        self.assertTrue(docs["write"])
        self.assertTrue((self.root / "staff/docs/RULES.md").is_file())
        self.assertTrue((self.root / "setup.sh").stat().st_mode & 0o100)
        self.assertIn(
            "/local/",
            (self.root / "orchestrator/.orc/.gitignore").read_text().splitlines(),
        )

    def test_sibling_repos_and_independent_custom_gates(self):
        self.cli("init", "--name", "Shop")
        for repo in ("web", "api"):
            path = self.root / repo
            path.mkdir()
            (path / "AGENTS.md").write_text(repo)
            self.cli(
                "add",
                repo,
                "--template",
                "implementer",
                "--purpose",
                repo,
                "--adopt",
                repo,
            )
            self.assertEqual(list(path.iterdir()), [path / "AGENTS.md"])
        for role, template in [("audit", "reviewer"), ("acceptance", "qa")]:
            profile = self.cli(
                "add",
                role,
                "--template",
                template,
                "--purpose",
                "Check work",
                "--extra",
                "./web",
                "--extra",
                "api",
            )
            self.assertEqual(profile["roles"][role]["extra_dirs"], ["web", "api"])
            self.assertFalse(profile["roles"][role]["write"])
        self.cli("gates", "--review", "audit", "--qa", "acceptance")
        self.cli("add", "ops", "--template", "specialist", "--purpose", "Inspect jobs")
        profile = project.load_profile(self.root)
        self.assertEqual(profile["gates"], {"review": "audit", "qa": "acceptance"})
        self.assertEqual(
            set(profile["roles"]), {"ops", "audit", "acceptance", "web", "api"}
        )
        for bad in (
            ["--review", "acceptance"],
            ["--qa", "web"],
            ["--qa", "missing"],
            ["--qa", ""],
        ):
            self.reject("gates", *bad)
        self.assertEqual(
            self.cli("gates", "--qa", "acceptance")["gates"], {"qa": "acceptance"}
        )
        self.assertEqual(
            self.cli("gates", "--review", "audit")["gates"], {"review": "audit"}
        )
        self.assertEqual(self.cli("gates")["gates"], {})

    def test_init_preserves_collisions_and_rejects_redirected_lead(self):
        args = ("init", "--name", "New")
        self.reject(*args, "--limit", "0")
        lead = self.root / "orchestrator"
        lead.symlink_to(self.root.parent, target_is_directory=True)
        self.reject(*args)
        self.assertFalse((self.root.parent / "AGENTS.md").exists())
        lead.unlink()
        lead.mkdir()
        existing = lead / "RULES.md"
        existing.write_text("Keep this")
        self.reject(*args)
        self.assertEqual(existing.read_text(), "Keep this")
        self.assertFalse((self.root / "setup.sh").exists())
        self.assertFalse(self.registry.exists())
        existing.unlink()
        self.cli(*args)
        self.reject("init", "--name", "Second")

    def test_rejects_bad_roles_and_scopes_before_creating_files(self):
        self.cli("init", "--name", "Shop")
        (self.root / "app").mkdir()
        (self.root / "alias").symlink_to("app", target_is_directory=True)
        args = ("--template", "specialist", "--purpose", "Inspect")
        for name in ("1x", "X", "a" * 33, "a b", "../x", "specialist-one"):
            self.reject("add", name, *args)
        self.reject("add", "app", *args, "--adopt", "app")
        self.reject("add", "app", *args, "--create", "app")
        self.reject("add", "app", *args, "--create", "alias/child")
        self.reject("add", "app", *args, "--create", "orchestrator/.orc/local/worker")
        self.reject("add", "app", *args, "--extra", "app", "--extra", "alias")
        self.reject("add", "app", *args, "--extra", "missing")
        self.reject(
            "add", "app", "--purpose", "Check", "--template", "reviewer", "--write"
        )
        self.assertFalse((self.registry.parent / "roles/app").exists())
        self.assertEqual(list((self.root / "app").iterdir()), [])
        (self.root / "app/AGENTS.md").touch()
        self.cli("add", "app", *args, "--adopt", "app")
        self.reject("add", "app", *args, "--create", "new")
        self.reject("add", "other", *args, "--adopt", "alias")
        self.assertFalse((self.root / "new").exists())

    def test_outside_paths_and_registry_symlinks_fail_closed(self):
        self.cli("init", "--name", "Shop")
        (self.root / "outside").symlink_to(self.root.parent, target_is_directory=True)
        self.assertEqual(project.within(self.root, "new/file"), self.root / "new/file")
        for relative in ("", "  ", "../x", "outside/x", str(self.root / "x")):
            with self.assertRaises(ValueError):
                project.within(self.root, relative)
            self.reject(
                "add",
                "writer",
                "--template",
                "implementer",
                "--purpose",
                "Build",
                "--create",
                relative,
            )
        self.assertFalse((self.root.parent / "x").exists())
        saved = self.registry.rename(self.root / "saved.json")
        self.registry.symlink_to(saved)
        self.reject("add", "writer", "--template", "implementer", "--purpose", "Build")
        self.assertTrue(self.registry.is_symlink())

    def test_hand_edited_registry_is_checked_before_updates(self):
        profile = self.cli("init", "--name", "Shop")
        role = {
            "cwd": ".",
            "template": "qa",
            "purpose": "Test",
            "write": False,
            "extra_dirs": [],
        }
        for changes in (
            {"max_workers": True},
            {"gates": {"unknown": "app"}},
            {"roles": {"app": {**role, "write": True}}},
            {"roles": {"app": {**role, "extra_dirs": ["../"]}}},
            {"roles": {"app": {**role, "purpose": "  "}}},
        ):
            self.registry.write_text(json.dumps({**profile, **changes}))
            self.reject("gates")
        self.registry.write_text(json.dumps(profile)[:-1] + ', "roles": {}}')
        self.reject("gates")
