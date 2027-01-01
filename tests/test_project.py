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
        self.registry = self.root / project.PROFILE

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
        return errors.getvalue()

    def test_init_writes_empty_yaml_contract(self):
        self.assertEqual(self.cli("init", "--name", "Atlas"), {
            "name": "Atlas", "max_workers": 4, "preferences": {"peers": False, "recovery": True},
            "roles": {}, "gates": {}, "knowledge": {},
        })
        text = self.registry.read_text()
        self.assertTrue(text.startswith("name: Atlas\nmax_workers: 4\npreferences:\n"))
        self.assertIn("knowledge: {}\n# To share topics", text)
        self.assertIn("#     roles: [editor, fact-checker]", text)
        self.assertEqual(list((self.root / project.KNOWLEDGE).iterdir()),
                         [self.root / project.KNOWLEDGE / ".gitkeep"])
        self.assertFalse((self.registry.parent / "roles").exists())
        self.assertFalse((self.registry.parent / "local").exists())
        self.assertEqual(self.cli("context")["knowledge"], [])

    def test_yaml_edits_keep_comments_quotes_order_and_mode(self):
        self.cli("init", "--name", "Atlas")
        self.cli("add", "audit", "--template", "reviewer", "--purpose", "Inspect", "--create", "audit")
        self.registry.write_text(
            "# Workspace label\nname: 'Atlas'  # keep label\nmax_workers: 4\n"
            "preferences:\n  peers: false  # consent\n  recovery: true\n"
            "roles:\n  audit:\n    cwd: audit\n    extra_dirs: []\n    template: reviewer\n"
            '    purpose: "Inspect"  # keep purpose\n    write: false\n'
            'gates:\n  # Gate selections\n  review: "audit"  # review policy\nknowledge: {}  # explicit opt-in\n'
        )
        self.registry.chmod(0o640)
        self.cli("add", "verify", "--template", "qa", "--purpose", "Run checks")
        self.cli("gates", "--qa", "verify")
        self.registry.write_text(self.registry.read_text().replace(
            "knowledge: {}", "# Human-maintained topics\nknowledge: {}", 1
        ))
        before = self.registry.read_bytes()
        self.cli("gates", "--remove", "qa", "--dry-run")
        self.cli("gates", "--qa", "verify")
        self.assertEqual(self.registry.read_bytes(), before)
        self.cli("gates", "--remove", "qa")
        text = self.registry.read_text()
        for marker in ("# Workspace label", "'Atlas'", "# keep label", "# consent",
                       '"Inspect"', "# keep purpose", '"audit"', "# review policy", "# explicit opt-in"):
            self.assertIn(marker, text)
        parsed = project.load_profile(self.root)
        self.assertEqual(list(parsed), ["name", "max_workers", "preferences", "roles", "gates", "knowledge"])
        self.assertEqual(list(parsed["roles"]["audit"]), ["cwd", "extra_dirs", "template", "purpose", "write"])
        self.assertEqual(parsed["gates"], {"review": "audit"})
        self.assertEqual(self.registry.stat().st_mode & 0o777, 0o640)
        self.assertLess(text.index("# Human-maintained topics"), text.index("knowledge:"))
        self.cli("gates", "--replace")
        self.assertEqual(self.cli("validate")["gates"], {})
        text = self.registry.read_text()
        self.assertLess(text.index("# Gate selections"), text.index("gates:"))
        self.assertLess(text.index("# Human-maintained topics"), text.index("knowledge:"))

    def test_legacy_and_ambiguous_profiles_do_not_trigger_writes(self):
        legacy = self.root / project.LEGACY_PROFILE
        legacy.parent.mkdir(parents=True)
        legacy.write_bytes(b"not parsed by regular commands")
        self.assertIn("run migrate.py --dry-run", self.reject("validate"))
        self.assertIn("already initialized", self.reject("init", "--name", "Atlas"))
        self.assertFalse((self.root / "setup.sh").exists())
        self.registry.write_text("not parsed either")
        self.assertIn("ambiguous project profiles", self.reject("validate"))
        self.registry.unlink()
        legacy.unlink()
        legacy.symlink_to("not-present")
        self.assertIn("redirected destination", self.reject("init", "--name", "Atlas"))
        self.assertTrue(legacy.is_symlink())

    def test_yaml_rejects_nonplain_and_malformed_documents(self):
        self.cli("init", "--name", "Atlas")
        valid = self.registry.read_text()
        cases = (
            (valid + "roles: {}\n", "DuplicateKey"),
            (valid.replace("name: Atlas", "name: !!str Atlas"), "tags, anchors and aliases"),
            (valid.replace("name: Atlas", "name: &label Atlas"), "tags, anchors and aliases"),
            (valid.replace("name: Atlas", "name: *label"), "tags, anchors and aliases"),
            (valid.replace("roles: {}", "roles:\n  <<: {}"), "merge keys"),
            (valid + "---\n{}\n", "invalid YAML"),
            (valid + "unclosed: [do-not-print-this", "invalid YAML"),
            ("- Atlas\n", "project must be a mapping"),
        )
        for text, message in cases:
            with self.subTest(message=message):
                self.registry.write_text(text)
                error = self.reject("add", "audit", "--template", "reviewer", "--purpose", "Inspect")
                self.assertIn(str(self.registry), error)
                self.assertIn(message, error)
                self.assertNotIn("do-not-print-this", error)
                self.assertFalse((self.registry.parent / "roles").exists())
        self.registry.write_text(valid.replace("name: Atlas", 'name: "<<"'))
        self.assertEqual(self.cli("validate")["name"], "<<")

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
            "--create-standards",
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
        self.assertEqual(self.cli("context", "app")["card"], "STANDARDS.md")
        self.assertEqual(research["cwd"], "orchestrator/.orc/roles/research")
        self.assertEqual(research["extra_dirs"], ["."])
        self.assertFalse(research["write"])
        self.assertIn(
            "Trace data", (self.root / research["cwd"] / "AGENTS.md").read_text()
        )
        self.assertTrue(docs["write"])
        self.assertTrue((self.root / "staff/docs/RULES.md").is_file())
        self.assertEqual(self.cli("context", "docs")["card"], "staff/docs/STANDARDS.md")
        self.assertEqual(self.cli("context", "research")["card"],
                         "orchestrator/.orc/roles/research/STANDARDS.md")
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
            (path / "STANDARDS.md").write_text(f"# {repo}\n")
            before = {p.name: p.read_bytes() for p in path.iterdir()}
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
            self.assertEqual({p.name: p.read_bytes() for p in path.iterdir()}, before)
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

    def test_custom_gates_validate_roles_keys_and_preserve_yaml(self):
        import acceptance

        self.cli("init", "--name", "Atlas")
        self.cli("add", "audit", "--template", "reviewer", "--purpose", "Review")
        self.cli("add", "writer", "--template", "implementer", "--purpose", "Build")
        self.cli("add", "style", "--template", "specialist", "--purpose", "Style")
        self.cli("add", "helper", "--template", "specialist", "--purpose", "Write helper", "--write")
        self.cli("gates", "--review", "audit")

        preview = self.cli("gates", "--set", "standards=style", "--dry-run")
        self.assertEqual(preview["gates"], {"review": "audit", "standards": "style"})
        self.assertEqual(self.cli("validate")["gates"], {"review": "audit"})

        profile = self.cli("gates", "--set", "standards=style")
        self.assertEqual(profile["gates"], {"review": "audit", "standards": "style"})
        text = self.registry.read_text()
        self.assertIn("  standards: style\n", text)
        self.assertIn("# To share topics", text)

        for bad in (
            ("gates", "--set", "security=writer"),
            ("gates", "--set", "security=helper"),
            ("gates", "--set", "security=missing"),
            ("gates", "--set", "review=style"),
            ("gates", "--set", "qa=audit"),
            ("gates", "--set", "BadKey=style"),
            ("gates", "--set", "../bad=style"),
            ("gates", "--set", "standards"),
            ("gates", "--set", "standards=style", "--set", "standards=style"),
            ("gates", "--set", "other=style"),
            ("gates", "--review", "audit", "--set", "review=audit"),
            ("gates", "--set", "security=style", "--remove", "security"),
            ("gates", "--remove", "Bad Key"),
            ("gates", "--remove", "security", "--replace"),
        ):
            with self.subTest(bad=bad):
                self.reject(*bad)

        before = self.registry.read_bytes()
        self.assertEqual(
            self.cli("gates", "--remove", "standards", "--dry-run")["gates"], {"review": "audit"}
        )
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(self.cli("gates", "--remove", "standards")["gates"], {"review": "audit"})

        self.assertEqual(
            acceptance.verdicts("review"),
            ("Review: PASS", "Review: CHANGES_REQUESTED", "Review: BLOCKED"),
        )
        self.assertEqual(
            acceptance.verdicts("qa"), ("QA: PASS", "QA: FAIL", "QA: BLOCKED")
        )
        self.assertEqual(
            acceptance.verdicts("standards"),
            ("Standards: PASS", "Standards: CHANGES_REQUESTED", "Standards: BLOCKED"),
        )
        self.assertEqual(
            acceptance.verdicts("security-review"),
            ("Security Review: PASS", "Security Review: CHANGES_REQUESTED", "Security Review: BLOCKED"),
        )

        raw = self.registry.read_text()
        self.registry.write_text(
            raw.replace("  review: audit\n", "  review: audit\n  security: style\n  lint: style\n")
        )
        self.reject("validate")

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
        (self.root / "app/STANDARDS.md").touch()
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
            {"max_workers": "4"},
            {"nickname": "other"},
            {"preferences": {"peers": "on", "recovery": True}},
            {"preferences": {"peers": False, "recovery": 1}},
            {"preferences": {"peers": False}},
            {"preferences": {"peers": False, "recovery": True, "new": False}},
            {"gates": {"unknown": "app"}},
            {"roles": {"app": {**role, "extra": []}}},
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
        (repo / "AGENTS.md").write_bytes(b"keep\r\n")
        role = ("add", "web", "--template", "implementer", "--purpose", "Build UI")
        card = repo / "STANDARDS.md"
        self.assertIn("--create-standards", self.reject(*role, "--adopt", "repo"))
        self.assertIn("requires --adopt", self.reject(*role, "--create-standards"))
        self.reject(*role, "--create", "new", "--create-standards")
        for target in ("AGENTS.md", "missing"):
            card.symlink_to(target)
            self.assertIn("redirected", self.reject(*role, "--adopt", "repo", "--create-standards"))
            self.assertTrue(card.is_symlink())
            card.unlink()
        card.mkdir()
        self.assertIn("regular standards card", self.reject(*role, "--adopt", "repo", "--create-standards"))
        card.rmdir()
        self.cli(*role, "--adopt", "repo", "--create-standards")
        text = card.read_text()
        for section in ("## Skill roots", "## Non-negotiables", "## Required checks"):
            self.assertIn(section, text)
        for fact in ("web", "Build UI", "implementer", "repo"):
            self.assertIn(fact, text)
        self.assertEqual(sorted(p.name for p in repo.iterdir()), ["AGENTS.md", "STANDARDS.md"])
        self.assertEqual((repo / "AGENTS.md").read_bytes(), b"keep\r\n")

        ops = self.root / "ops"
        ops.mkdir()
        (ops / "AGENTS.md").write_text("Human guide")
        ops_card = ops / "STANDARDS.md"
        custom = b"# Human card\r\n## Non-negotiables\r\n- Never rewrite me\r\n"
        ops_card.write_bytes(custom)
        self.cli("add", "ops", "--template", "qa", "--purpose", "Verify", "--adopt", "ops", "--create-standards")
        ctx = self.cli("context", "ops")
        self.assertEqual(ctx["card"], "ops/STANDARDS.md")
        self.assertEqual(ctx["non_negotiables"], ["Never rewrite me"])
        self.assertEqual(ops_card.read_bytes(), custom)

    def test_failed_card_publication_does_not_register_role_or_change_guides(self):
        self.cli("init", "--name", "Shop")
        repo = self.root / "repo"
        repo.mkdir()
        guide = repo / "AGENTS.md"
        guide.write_bytes(b"existing guide")
        publish = project._publish

        def fail_registry(path, *args, **kwargs):
            if path == self.registry:
                raise OSError("cannot publish registry")
            return publish(path, *args, **kwargs)

        with patch.object(project, "_publish", side_effect=fail_registry):
            self.assertIn("cannot publish registry", self.reject(
                "add", "web", "--template", "implementer", "--purpose", "Build",
                "--adopt", "repo", "--create-standards",
            ))
        self.assertEqual(list(repo.iterdir()), [guide])
        self.assertEqual(guide.read_bytes(), b"existing guide")
        self.assertEqual(self.cli("validate")["roles"], {})

    def test_atlas_routes_topics_without_changing_shared_work_scope(self):
        self.cli("init", "--name", "Atlas")
        (self.root / "documents").mkdir()
        for role in ("editor", "fact-checker"):
            self.cli("add", role, "--template", "implementer", "--purpose", "Prepare publication",
                     "--extra", "documents")
        knowledge = self.root / project.KNOWLEDGE
        for folder in ("common/reference", "publishing", "unlisted"):
            (knowledge / folder).mkdir(parents=True)
        (knowledge / "common/reference/guide").write_text("body-not-for-context")
        self.registry.write_text(self.registry.read_text().replace("knowledge: {}\n", """knowledge:
  publishing:
    roles: [editor]
    when: Preparing copy
  common:
    roles: all
    when: Vocabulary
""", 1))
        publishing = dict(name="publishing", when="Preparing copy",
                          path=(project.KNOWLEDGE / "publishing").as_posix())
        common = dict(name="common", when="Vocabulary", path=(project.KNOWLEDGE / "common").as_posix())
        for _ in range(2):
            profile = self.cli("validate")
            self.assertEqual(profile["name"], "Atlas")
            self.assertEqual(profile["gates"], {})
            self.assertEqual(project.knowledge_for(self.root, profile, None), [publishing, common])
            self.assertEqual(list(profile["knowledge"]), ["publishing", "common"])
            for role, topics in (("editor", [publishing, common]), ("fact-checker", [common])):
                inline = self.cli("context", role, "--scope", "documents/draft")
                self.assertEqual(inline["knowledge"], topics)
                self.assertEqual(inline["extra_dirs"], ["documents"])
            result = self.cli("context", "editor", "fact-checker", "--scope", "documents")
            self.assertEqual(result["knowledge"], [publishing, common])
            self.assertEqual(result["roles"]["editor"]["knowledge"], [0, 1])
            self.assertEqual(result["roles"]["fact-checker"]["knowledge"], [1])
            specialist = self.cli("context", "specialist-research", "--cwd", "documents", "--purpose", "Research")
            self.assertEqual(specialist["knowledge"], [common])
            self.assertEqual(specialist["extra_dirs"], [])
            for unwanted in ("body-not-for-context", "reference/guide", "unlisted"):
                self.assertNotIn(unwanted, json.dumps([result, specialist]))
            if self.root.name != "relocated atlas":
                self.root = self.root.rename(self.root.parent / "relocated atlas")
                self.registry = self.root / project.PROFILE

    def test_knowledge_validates_names_audiences_and_directories_before_writes(self):
        profile = self.cli("init", "--name", "Atlas")
        topic = dict(when="Useful", roles="all")
        knowledge = self.root / project.KNOWLEDGE
        (knowledge / "common").mkdir()
        (knowledge / "redirected").symlink_to("common", target_is_directory=True)
        for name, spec in [
            *((bad, topic) for bad in ("", " ", ".", "..", ".hidden", "../common", "/common",
                                        "common/other", "common\\other", "two\nlines", "missing", "redirected")),
            ("common", {**topic, "roles": []}),
            ("common", {**topic, "roles": ["unknown"]}),
            ("common", {**topic, "roles": ["all"]}),
            ("common", {**topic, "roles": "everyone"}),
            ("common", {**topic, "when": " "}),
            ("common", {**topic, "extra": "unknown"}),
        ]:
            with self.subTest(name=name, spec=spec):
                self.registry.write_text(json.dumps({**profile, "knowledge": {name: spec}}))
                self.reject("add", "editor", "--template", "implementer", "--purpose", "Edit")
                self.assertFalse((self.registry.parent / "roles").exists())
        self.registry.write_text(json.dumps(profile))
        profile = self.cli("add", "editor", "--template", "implementer", "--purpose", "Edit")
        self.registry.write_text(json.dumps({
            **profile, "knowledge": {"common": {**topic, "roles": ["editor", "editor"]}},
        }))
        self.assertIn("distinct registered role IDs", self.reject("validate"))
        self.registry.write_text(json.dumps(profile))
        knowledge.rename(knowledge.with_name("original"))
        knowledge.symlink_to("original", target_is_directory=True)
        self.assertIn("redirected", self.reject("validate"))

    def test_knowledge_is_not_a_work_directory_skill_root_or_scope(self):
        self.cli("init", "--name", "Atlas")
        topic = project.KNOWLEDGE / "common"
        (self.root / topic).mkdir()
        (self.root / "AGENTS.md").write_text("local")
        self.cli("add", "editor", "--template", "implementer", "--purpose", "Edit", "--adopt", ".",
                 "--create-standards")
        spec = ("--template", "specialist", "--purpose", "Read")
        for flag, path in (("--extra", topic), ("--create", topic / "new")):
            self.reject("add", "worker", *spec, flag, str(path))
        alias = self.root / "topic-alias"
        alias.symlink_to(topic)
        self.reject("context", "editor", "--scope", str(alias))
        self.reject("context", "specialist-research", "--cwd", str(topic), "--purpose", "Read")
        (self.root / "STANDARDS.md").write_text(f"## Skill roots\n- {topic}\n")
        self.assertIn("knowledge is not a skill root", self.reject("context", "editor"))

    def test_shared_context_scopes_and_temporary_specialist_do_not_expand_access(self):
        self.cli("init", "--name", "Shop")
        for repo in ("app", "api"):
            self.cli("add", repo, "--template", "implementer", "--purpose", "Build", "--create", repo)
            skill = self.root / repo / ".agents/skills/shared"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text(f"---\nname: shared\ndescription: {repo}\n---\n" + "body" * 20000)
        for role in ("qa", "reviewer"):
            self.cli("add", role, "--template", role, "--purpose", "Verify", "--extra", "app", "--extra", "api")
        profile = self.cli("validate")
        profile["knowledge"] = {
            "app-only": dict(roles=["app"], when="App work"),
            "qa-only": dict(roles=["qa"], when="Verification"),
        }
        for name in profile["knowledge"]:
            (self.root / project.KNOWLEDGE / name).mkdir()
        self.registry.write_text(json.dumps(profile))
        with patch.object(project, "_metadata", wraps=project._metadata) as read_header:
            scoped = self.cli("context", "app", "reviewer", "qa", "--scope", "app/path/[id]/file.ts")
        self.assertEqual(read_header.call_count, 1)
        self.assertEqual([s["description"] for s in scoped["skills"]], ["app"])
        self.assertEqual(scoped["guides"].count("app/AGENTS.md"), 1)
        self.assertNotIn("api/AGENTS.md", scoped["guides"])
        for role, row in scoped["roles"].items():
            self.assertEqual(row["skills"], [0])
            self.assertIn("app/RULES.md", [scoped["guides"][i] for i in row["guides"]])
            cwd = "app" if role == "app" else f"orchestrator/.orc/roles/{role}"
            self.assertEqual(row["card"], f"{cwd}/STANDARDS.md")
        self.assertEqual([topic["name"] for topic in scoped["knowledge"]], ["app-only", "qa-only"])
        self.assertEqual(scoped["roles"]["qa"]["knowledge"], [1])
        gates_only = self.cli("context", "reviewer", "qa", "--scope", "app")
        self.assertEqual([topic["name"] for topic in gates_only["knowledge"]], ["qa-only"])
        self.assertEqual(gates_only["roles"]["qa"]["knowledge"], [0])
        self.assertEqual(gates_only["roles"]["reviewer"]["knowledge"], [])
        self.assertEqual({s["description"] for s in self.cli("context", "app", "api")["skills"]}, {"app", "api"})
        self.assertNotIn("api", self.cli("context", "--scope", "app")["roles"])
        self.reject("context", "app", "--scope", "api")
        self.reject("context", "app", "--cwd", "api")
        self.reject("context", "qa", "--scope", "../outside")
        before = self.registry.read_bytes()
        specialist = ("context", "specialist-3d", "--cwd", "app", "--purpose", "Inspect scale")
        result = self.cli(*specialist)
        self.assertFalse(result["write"])
        self.assertIsNone(result["card"])
        self.assertEqual(result["owner_cards"], ["app/STANDARDS.md"])
        self.assertEqual(result["knowledge"], [])
        self.assertEqual(result["skills"][0]["description"], "app")
        self.assertNotIn("api/AGENTS.md", result["guides"])
        self.assertIn("api/AGENTS.md", self.cli(*specialist, "--extra", "api")["guides"])
        self.reject(*specialist, "--scope", "api")
        self.reject("context", "specialist-3d", "--cwd", "app")
        self.reject(*specialist, "--extra", "orchestrator/.orc/local")
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertFalse((self.registry.parent / "roles/specialist-3d").exists())
        self.assertFalse((self.registry.parent / "local").exists())

    def test_context_parses_card_derives_skills_and_rejects_unsafe_roots(self):
        self.cli("init", "--name", "Shop")
        (self.root / "app/.agents/skills/alpha").mkdir(parents=True)
        (self.root / "app/.agents/skills/zeta").mkdir()
        (self.root / "web/.agents/skills/alpha").mkdir(parents=True)
        (self.root / "app/AGENTS.md").write_text("guide")
        (self.root / "app/RULES.md").write_text("rules")
        (self.root / "app/STANDARDS.md").write_text("Local card")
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

        # Missing or redirected required cards invalidate the whole profile.
        card = self.root / ctx["card"]
        card.unlink()
        self.assertIn(str(card), self.reject("validate"))
        card.symlink_to("AGENTS.md")
        self.assertIn("redirected", self.reject("context", "app"))
        card.unlink()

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
