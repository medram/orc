import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_project import project
import migrate


OLD_SETUP = b'''#!/bin/sh
set -eu
root=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)
exec python3 "$HOME/.agents/skills/orc/scripts/launch.py" --root "$root" lead "$@"
'''
OLD_AGENTS = b'''# Project lead

Read [RULES.md](RULES.md) and follow `skill://orc/references/run.md`. The workspace root is the parent of this directory. Resolve paths from there. [.orc/project.json](.orc/project.json) defines roles, access, capacity and gates.

Use scoped role context and standards cards before briefing owners. Keep the Fixed contract separate from Owner-owned decisions. Verify changes and evidence yourself. Report what passed, what could not be checked and why, and unresolved risk.
'''


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="orc migration ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "project"
        self.home = self.root.with_name("home")
        self.home.mkdir()
        self.legacy = self.root / project.LEGACY_PROFILE
        self.config = self.root / project.PROFILE
        self.legacy.parent.mkdir(parents=True)
        self.lead = self.root / "orchestrator"
        (self.lead / "AGENTS.md").write_bytes(OLD_AGENTS)
        (self.lead / "RULES.md").write_text("Human guide: see .orc/project.json and .orc/standards/.\n")
        self.old_dir = self.legacy.parent / "standards"
        self.launcher = self.root / "setup.sh"
        self.launcher.write_bytes(OLD_SETUP)
        self.launcher.chmod(0o750)
        self.data = dict(name="Atlas", max_workers=4, roles={}, gates={})
        self.write_legacy()

    def write_legacy(self):
        self.legacy.write_text(json.dumps(self.data))
        self.legacy.chmod(0o640)

    def role(self, name, cwd, *, template="implementer"):
        self.data["roles"][name] = dict(cwd=cwd, template=template, purpose="Prepare copy",
                                        extra_dirs=[], write=template == "implementer")
        self.write_legacy()
        base = self.root / cwd
        base.mkdir(exist_ok=True, parents=True)
        (base / "AGENTS.md").write_text("Human-owned role guide")
        self.old_dir.mkdir(mode=0o750, exist_ok=True)
        card = self.old_dir / f"{name}.md"
        card.write_bytes(f"# {name}\r\n## Required checks\r\n- Read proofs\r\n".encode())
        card.chmod(0o640)
        return card, base / "STANDARDS.md"

    def private_state(self, content):
        local = self.legacy.parent / "local"
        local.mkdir(mode=0o700, exist_ok=True)
        path = local / "state.json"
        path.write_text(content)
        path.chmod(0o600)
        return path

    def snapshot(self, root):
        files = {}
        for path in root.rglob("*"):
            mode = stat.S_IMODE(path.lstat().st_mode)
            body = path.readlink() if path.is_symlink() else path.read_bytes() if path.is_file() else None
            files[path.relative_to(root)] = (mode, body)
        return files

    def cli(self, flag, *, reject=False):
        result = subprocess.run([sys.executable, "-B", migrate.__file__, "--root", self.root, flag],
                                env={**os.environ, "HOME": str(self.home)}, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2 if reject else 0, result.stderr or result.stdout)
        return json.loads(result.stdout), result.stderr

    def test_rehearses_then_moves_cards_and_settings_without_touching_private_state(self):
        source, target = self.role("editor", ".")
        audit, qa_card = self.role("verify", "policy/checks", template="qa")
        self.data["gates"]["qa"] = "verify"
        self.write_legacy()
        qa_card.write_bytes(audit.read_bytes())
        audit_inode = qa_card.stat().st_ino
        state = self.private_state('{"feature":null,"preferences":{"peers":true,"recovery":false}}')
        history = state.with_name("history.json")
        history.write_bytes(b"[keep private history byte for byte]")
        history.chmod(0o600)
        old = self.snapshot(self.root)
        preview, _ = self.cli("--dry-run")
        self.assertEqual(preview["preferences"], {"peers": True, "recovery": False})
        self.assertEqual(preview["launcher"], "replace")
        self.assertEqual(preview["replace_guides"], ["orchestrator/AGENTS.md"])
        self.assertEqual(preview["guide_references"], [{"path": "orchestrator/RULES.md", "line": 1}])
        self.assertEqual([r["action"] for r in preview["cards"]], ["create", "reuse"])
        self.assertEqual(self.snapshot(self.root), old)
        self.assertFalse((self.home / ".agents").exists())

        applied, stderr = self.cli("--apply")
        backup = Path(applied["backup"])
        self.assertIn(f"Backup: {backup}", stderr)
        self.assertFalse(backup.is_relative_to(self.root))
        manifest = json.loads((backup / "manifest.json").read_text())
        self.assertIn("STANDARDS.md", manifest["created"])
        self.assertNotIn("policy/checks/STANDARDS.md", manifest["published"])
        for path in (self.legacy, source, audit, self.launcher, self.lead / "AGENTS.md"):
            relative = path.relative_to(self.root)
            saved = backup / "original" / relative
            self.assertEqual((stat.S_IMODE(saved.stat().st_mode), saved.read_bytes()), old[relative])
        self.assertFalse((backup / "original" / project.CONFIG / "local").exists())
        self.assertEqual(target.read_bytes(), old[source.relative_to(self.root)][1])
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
        self.assertEqual(qa_card.stat().st_ino, audit_inode)
        self.assertEqual(stat.S_IMODE(self.launcher.stat().st_mode), 0o750)
        self.assertEqual(self.launcher.read_bytes(), (project.ASSETS / "setup.sh").read_bytes())
        self.assertEqual((self.lead / "AGENTS.md").read_bytes(), (project.ASSETS / "AGENTS.md").read_bytes())
        for path in (state, history, self.lead / "RULES.md", self.root / "AGENTS.md"):
            self.assertEqual(path.read_bytes(), old[path.relative_to(self.root)][1])
        self.assertFalse(self.legacy.exists())
        self.assertFalse(self.old_dir.exists())
        self.assertIn("# To share topics", self.config.read_text())
        self.assertEqual(project.load_profile(self.root), {**self.data, "preferences": preview["preferences"],
                                                          "knowledge": {}})
        after = self.snapshot(self.root)
        repeat, _ = self.cli("--apply")
        self.assertEqual(repeat["status"], "already migrated")
        self.assertEqual(self.snapshot(self.root), after)
        self.assertEqual(list(backup.parent.iterdir()), [backup])

    def test_empty_roster_and_no_private_state_can_create_missing_launcher(self):
        self.launcher.unlink()
        preview, _ = self.cli("--dry-run")
        self.assertFalse(self.old_dir.exists())
        self.assertEqual(preview["launcher"], "create")
        self.assertEqual(preview["preferences"], {"peers": False, "recovery": True})
        self.cli("--apply")
        self.assertTrue(self.launcher.stat().st_mode & 0o100)
        self.assertEqual(list((self.root / project.KNOWLEDGE).iterdir()),
                         [self.root / project.KNOWLEDGE / ".gitkeep"])
        self.assertFalse((self.legacy.parent / "local").exists())

    def test_conflicts_fail_without_publishing_or_backing_up(self):
        source, target = self.role("editor", "documents")
        for path, data, message in ((target, b"Human card", "conflicting standards card"),
                                    (self.config, b"Already present", "ambiguous project profiles"),
                                    (self.old_dir / "unknown.md", b"Human material", "unregistered standards"),
                                    (self.launcher, b"Custom", "custom launcher")):
            with self.subTest(path=path):
                original = path.read_bytes() if path.exists() else None
                path.write_bytes(data)
                original_tree = self.snapshot(self.root)
                for mode in ("--dry-run", "--apply"):
                    report, _ = self.cli(mode, reject=True)
                    self.assertIn(message, report["conflicts"][0])
                    self.assertEqual(self.snapshot(self.root), original_tree)
                    self.assertFalse((self.home / ".agents").exists())
                if original is None:
                    path.unlink()
                else:
                    path.write_bytes(original)
        source.unlink()
        report, _ = self.cli("--apply", reject=True)
        self.assertIn(str(source), report["conflicts"][0])

    def test_profiles_and_migration_inputs_must_not_redirect(self):
        source, target = self.role("editor", "documents")
        for path in (target, source, self.config, self.legacy, self.launcher, self.root / project.KNOWLEDGE):
            with self.subTest(path=path):
                original = path.with_name(f"{path.name}.saved")
                existed = path.exists()
                # Keep a saved source outside the retired standards directory, avoiding a leftover collision.
                if path == source:
                    original = self.root / "card.saved"
                if existed:
                    path.rename(original)
                path.symlink_to(original)
                report, _ = self.cli("--apply", reject=True)
                self.assertIn("redirected", report["conflicts"][0])
                self.assertTrue(path.is_symlink())
                path.unlink()
                if existed:
                    original.rename(path)
        self.assertFalse((self.home / ".agents").exists())

    def test_idle_state_must_be_valid_and_have_no_orphans(self):
        for body, message in (("{}", "cannot determine active feature"),
                              ('{"feature":null,"preferences":{"peers":0,"recovery":true}}', "private preferences"),
                              ('{"feature":"running","preferences":{"peers":false,"recovery":true}}', "active feature")):
            with self.subTest(body=body):
                self.private_state(body)
                report, _ = self.cli("--dry-run", reject=True)
                self.assertIn(message, report["conflicts"][0])
        state = self.private_state('{"feature":null,"preferences":{"peers":false,"recovery":true}}')
        (state.parent / ("a" * 32)).mkdir(mode=0o700)
        report, _ = self.cli("--apply", reject=True)
        self.assertIn("incomplete run cleanup", report["conflicts"][0])
        self.assertFalse(self.config.exists())

    def test_rejects_missing_or_duplicate_legacy_contract(self):
        self.legacy.write_text('{"name":"Atlas","name":"other","max_workers":4,"roles":{},"gates":{}}')
        report, _ = self.cli("--dry-run", reject=True)
        self.assertIn("duplicate JSON key", report["conflicts"][0])
        self.legacy.unlink()
        report, _ = self.cli("--apply", reject=True)
        self.assertIn("no project profile", report["conflicts"][0])

    def test_publication_and_final_validation_failures_restore_files_and_modes(self):
        _, target = self.role("editor", ".")
        self.old_dir.chmod(0o751)
        original_tree = self.snapshot(self.root)
        publish = migrate._publish

        def fail_config(path, *args, **kwargs):
            if path == self.config:
                self.assertTrue(target.exists())
                self.assertNotEqual(self.launcher.read_bytes(), OLD_SETUP)
                raise OSError("injected publication failure")
            return publish(path, *args, **kwargs)

        failures = (patch.object(migrate, "_publish", side_effect=fail_config),
                    patch.object(migrate, "load_profile", side_effect=ValueError("injected final validation failure")))
        for failure in failures:
            with failure, patch.dict(os.environ, HOME=str(self.home)), self.assertRaisesRegex(
                    (OSError, ValueError), "injected"):
                migrate.migrate(self.root, apply=True)
            self.assertEqual(self.snapshot(self.root), original_tree)
        self.assertEqual(len(list((self.home / ".agents/backups").iterdir())), 2)

    def test_rollback_preserves_intervening_manual_edits(self):
        source, target = self.role("editor", ".")
        original = source.read_bytes()
        publish = migrate._publish

        def edit_then_fail(path, *args, **kwargs):
            if path == self.config:
                target.write_bytes(b"operator update")
                raise OSError("injected publication failure")
            return publish(path, *args, **kwargs)

        with patch.object(migrate, "_publish", side_effect=edit_then_fail), patch.dict(os.environ, HOME=str(self.home)):
            with self.assertRaisesRegex(ValueError, "intervening edit:.*STANDARDS.md"):
                migrate.migrate(self.root, apply=True)
        self.assertEqual(target.read_bytes(), b"operator update")
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(self.launcher.read_bytes(), OLD_SETUP)
        self.assertFalse(self.config.exists())
