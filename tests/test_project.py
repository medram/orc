import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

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
        both = {"qa": "acceptance", "review": "audit"}
        self.assertEqual(self.cli("gates", "--qa", "acceptance")["gates"], both)
        self.assertEqual(self.cli("gates", "--review", "audit")["gates"], both)
        self.assertEqual(self.cli("gates")["gates"], both)

    def test_gate_changes_preserve_omitted_gates_until_explicit_removal(self):
        self.cli("init", "--name", "Gates")
        for role, template in (("audit", "reviewer"), ("verify", "qa"), ("second", "qa")):
            self.cli("add", role, "--template", template, "--purpose", "Check work")
        self.cli("gates", "--review", "audit")
        self.cli("gates", "--qa", "verify")
        self.cli("gates", "--qa", "second")
        both = {"review": "audit", "qa": "second"}
        self.assertEqual(self.cli("validate")["gates"], both)
        remove = ("gates", "--remove", "qa")
        before = self.registry.read_bytes()
        self.assertEqual(self.cli(*remove, "--dry-run")["gates"], {"review": "audit"})
        self.assertEqual(self.registry.read_bytes(), before)
        self.reject(*remove, "--qa", "verify")
        self.reject(*remove, "--replace")
        self.reject("gates", "--rep")
        self.reject("gates", "--replace", "--qa", "audit", "--dry-run")
        self.assertEqual(self.cli(*remove)["gates"], {"review": "audit"})
        self.assertEqual(
            self.cli("gates", "--replace", "--qa", "verify")["gates"], {"qa": "verify"}
        )
        self.assertEqual(self.cli("gates", "--replace")["gates"], {})

    def test_gate_changes_require_known_idle_state(self):
        self.cli("init", "--name", "Idle")
        self.cli("add", "audit", "--template", "reviewer", "--purpose", "Check work")
        self.cli("gates", "--review", "audit")
        state = self.registry.parent / "local/state.json"
        state.parent.mkdir(mode=0o700)
        state.write_text("{}")
        state.chmod(0o600)
        self.reject("gates", "--remove", "review")
        state.chmod(0o644)
        state.write_text('{"feature": null}')
        self.reject("gates", "--replace")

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

    def test_add_creates_standards_cards_and_preserves_human_cards(self):
        self.cli("init", "--name", "Shop")
        repo = self.root / "repo"
        repo.mkdir()
        (repo / "AGENTS.md").write_text("keep")
        self.cli(
            "add",
            "web",
            "--template",
            "implementer",
            "--purpose",
            "Build UI",
            "--adopt",
            "repo",
        )
        card = self.root / "orchestrator/.orc/standards/web.md"
        text = card.read_text()
        for section in ("## Skill roots", "## Non-negotiables", "## Required checks"):
            self.assertIn(section, text)
        for fact in ("web", "Build UI", "implementer", "repo"):
            self.assertIn(fact, text)
        self.assertEqual(sorted(p.name for p in repo.iterdir()), ["AGENTS.md"])
        self.assertFalse((self.root / "repo/AGENTS.md").is_symlink())

        custom = "# Human card\n## Non-negotiables\n- Never rewrite me\n"
        card.write_text(custom)
        self.cli("add", "ops", "--template", "qa", "--purpose", "Verify")
        ops_card = self.root / "orchestrator/.orc/standards/ops.md"
        ops_card.write_bytes(ops_card.read_bytes())
        before = card.read_bytes(), ops_card.read_bytes()
        self.cli("gates")
        context = self.cli("context")["roles"]
        self.assertEqual(set(context), {"web", "ops"})
        self.assertEqual(context["web"]["non_negotiables"], ["Never rewrite me"])
        self.cli("context", "web")
        self.assertEqual((card.read_bytes(), ops_card.read_bytes()), before)

    def test_shared_context_scopes_and_temporary_specialist_do_not_expand_access(self):
        self.cli("init", "--name", "Shop")
        for repo in ("app", "api"):
            self.cli("add", repo, "--template", "implementer", "--purpose", "Build", "--create", repo)
            skill = self.root / repo / ".agents/skills/shared"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text(f"---\nname: shared\ndescription: {repo}\n---\n" + "body" * 20000)
        for role in ("qa", "reviewer"):
            self.cli("add", role, "--template", role, "--purpose", "Verify", "--extra", "app", "--extra", "api")
        with patch.object(project, "_metadata", wraps=project._metadata) as read_header:
            scoped = self.cli("context", "app", "reviewer", "qa", "--scope", "app/path/[id]/file.ts")
        self.assertEqual(read_header.call_count, 1)
        self.assertEqual([s["description"] for s in scoped["skills"]], ["app"])
        self.assertEqual(scoped["guides"].count("app/AGENTS.md"), 1)
        self.assertNotIn("api/AGENTS.md", scoped["guides"])
        for role, row in scoped["roles"].items():
            self.assertEqual(row["skills"], [0])
            self.assertIn("app/RULES.md", [scoped["guides"][i] for i in row["guides"]])
            self.assertTrue(row["card"].endswith(f"{role}.md"))
        self.assertEqual({s["description"] for s in self.cli("context", "app", "api")["skills"]}, {"app", "api"})
        self.assertNotIn("api", self.cli("context", "--scope", "app")["roles"])
        self.reject("context", "app", "--scope", "api")
        self.reject("context", "app", "--cwd", "api")
        self.reject("context", "qa", "--scope", "../outside")
        before = self.registry.read_bytes()
        specialist = ("context", "specialist-3d", "--cwd", "app", "--purpose", "Inspect scale")
        result = self.cli(*specialist)
        self.assertFalse(result["write"])
        self.assertEqual(result["owner_cards"], ["orchestrator/.orc/standards/app.md"])
        self.assertEqual(result["skills"][0]["description"], "app")
        self.assertNotIn("api/AGENTS.md", result["guides"])
        self.assertIn("api/AGENTS.md", self.cli(*specialist, "--extra", "api")["guides"])
        self.reject(*specialist, "--scope", "api")
        self.reject("context", "specialist-3d", "--cwd", "app")
        self.reject(*specialist, "--extra", "orchestrator/.orc/local")
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertFalse((self.registry.parent / "standards/specialist-3d.md").exists())
        self.assertFalse((self.registry.parent / "local").exists())

    def test_context_parses_card_derives_skills_and_rejects_unsafe_roots(self):
        self.cli("init", "--name", "Shop")
        (self.root / "app/.agents/skills/alpha").mkdir(parents=True)
        (self.root / "app/.agents/skills/zeta").mkdir()
        (self.root / "web/.agents/skills/alpha").mkdir(parents=True)
        (self.root / "app/AGENTS.md").write_text("guide")
        (self.root / "app/RULES.md").write_text("rules")
        (self.root / "web/AGENTS.md").write_text("web guide")

        def snapshot():
            return {
                str(p.relative_to(self.root)): p.read_bytes()
                for base in ("app", "web")
                for p in (self.root / base).rglob("*")
                if p.is_file()
            }

        before_adopt = snapshot()
        self.cli(
            "add",
            "app",
            "--template",
            "implementer",
            "--purpose",
            "Build",
            "--adopt",
            "app",
            "--extra",
            "web",
        )
        self.assertEqual(snapshot(), before_adopt)
        skill_a = self.root / "app/.agents/skills/alpha/SKILL.md"
        skill_a.write_text('---\ndescription: "Build: fast, safe"\n---\n# Alpha\n')
        (self.root / "app/.agents/skills/zeta/SKILL.md").write_text(
            "---\nname: zeta\ndescription: >-\n  Folded multiline\n  summary here\n---\n"
        )
        (self.root / "web/.agents/skills/alpha/SKILL.md").write_text(
            "---\ndescription: second root loser\n---\n"
        )

        ctx = self.cli("context", "app")
        self.assertIsNotNone(ctx["card"])
        self.assertEqual(ctx["non_negotiables"], [])
        self.assertEqual(ctx["checks"], [])
        self.assertEqual(
            ctx["skill_roots"], ["app/.agents/skills", "web/.agents/skills"]
        )
        self.assertEqual(
            ctx["guides"], ["app/AGENTS.md", "app/RULES.md", "web/AGENTS.md"]
        )
        self.assertEqual([s["name"] for s in ctx["skills"]], ["alpha", "zeta"])
        self.assertEqual(ctx["skills"][0]["description"], "Build: fast, safe")
        self.assertEqual(
            ctx["skills"][1]["description"], "Folded multiline summary here"
        )

        # Missing card still derives defaults and skills.
        card = self.root / ctx["card"]
        card.unlink()
        ctx = self.cli("context", "app")
        self.assertIsNone(ctx["card"])
        self.assertEqual(len(ctx["skills"]), 2)

        # Explicit skill roots override defaults; comments are ignored.
        custom = self.root / "custom-skills/tool"
        custom.mkdir(parents=True)
        (custom / "SKILL.md").write_text("---\nname: tool\n---\n")
        card.write_text(
            "## Non-negotiables\n<!-- - ignore me -->\n- Keep APIs stable\n"
            "## Required checks\n- Run unit tests\n"
            "## Skill roots\n- custom-skills\n- missing-skills\n"
        )
        ctx = self.cli("context", "app")
        self.assertEqual(ctx["non_negotiables"], ["Keep APIs stable"])
        self.assertEqual(ctx["checks"], ["Run unit tests"])
        self.assertEqual(ctx["skill_roots"], ["custom-skills", "missing-skills"])
        self.assertEqual([s["name"] for s in ctx["skills"]], ["tool"])

        self.reject("context", "missing")
        card.write_text("## Skill roots\n- ../outside\n")
        self.reject("context", "app")
        with self.assertRaises(ValueError):
            project.role_context(self.root, project.load_profile(self.root), "app")
        card.unlink()

        # Escaping skill roots are rejected and symlinked skill entries are skipped.
        outside = self.root.parent / "external"
        (outside / "evil").mkdir(parents=True)
        (outside / "evil/SKILL.md").write_text("---\nname: evil\n---\n")
        skills = self.root / "app/.agents/skills"
        (skills / "linked-dir").symlink_to(outside / "evil", target_is_directory=True)
        (skills / "linked-doc").mkdir()
        (skills / "linked-doc/SKILL.md").symlink_to(outside / "evil/SKILL.md")
        (skills / "linked-internal").mkdir()
        (skills / "linked-internal/SKILL.md").symlink_to(skill_a)
        link_root = self.root / "linked-root"
        link_root.symlink_to(outside, target_is_directory=True)
        card.write_text("## Skill roots\n- linked-root\n")
        self.reject("context", "app")
        with self.assertRaises(ValueError):
            project.role_context(self.root, project.load_profile(self.root), "app")
        card.write_text("## Skill roots\n- app/.agents/skills\n")
        self.assertEqual(
            [s["name"] for s in self.cli("context", "app")["skills"]],
            ["alpha", "zeta"],
        )
