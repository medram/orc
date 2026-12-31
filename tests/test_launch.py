import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills" / "orc" / "scripts")
)
import launch


class LaunchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="project with spaces ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for path in ("orchestrator", "review desk", "client app", "api"):
            (self.root / path).mkdir()
        self.profile = {
            "name": "Example Project",
            "roles": {
                "review": {"cwd": "review desk", "extra_dirs": ["client app", "api"]},
                "client": {"cwd": "client app", "extra_dirs": []},
            },
        }

    def prepare(self, *args, **kwargs):
        return launch.prepare(self.root, self.profile, "w3", *args, **kwargs)

    def test_unmanaged_or_incomplete_context_never_invokes_cli(self):
        context = {
            "HERDR_ENV": "1",
            "HERDR_WORKSPACE_ID": "w3",
            "HERDR_TAB_ID": "w3:t1",
            "HERDR_PANE_ID": "w3:p1",
        }
        for key in context:
            with self.subTest(missing=key), patch.dict(os.environ, context, clear=True):
                del os.environ[key]
                with patch.object(launch.subprocess, "run", side_effect=AssertionError):
                    with self.assertRaisesRegex(ValueError, key):
                        launch.herdr(["agent", "list"])

    def test_lead_creates_labelled_workspace(self):
        create, extras = self.prepare("lead-2")
        self.assertEqual(
            create,
            [
                "workspace",
                "create",
                "--cwd",
                str(self.root / "orchestrator"),
                "--label",
                "Example Project",
            ],
        )
        self.assertEqual(extras, [])

    def test_review_access_and_fresh_sessions(self):
        create, extras = self.prepare("review-2", "review")
        self.assertEqual(
            create,
            [
                "tab",
                "create",
                "--workspace",
                "w3",
                "--cwd",
                str(self.root / "review desk"),
                "--label",
                "review-2",
                "--no-focus",
            ],
        )
        first = launch.start_command("review-2", "w3:p9", extras)
        self.assertEqual(
            first[:9],
            [
                "agent",
                "start",
                "review-2",
                "--kind",
                "omp",
                "--pane",
                "w3:p9",
                "--",
                "--session-id",
            ],
        )
        self.assertEqual(UUID(first[9]).version, 4)
        self.assertNotEqual(
            first[9], launch.start_command("review-2", "w3:p9", extras)[9]
        )
        self.assertEqual(
            first[10:],
            [
                "--add-dir",
                str(self.root / "client app"),
                "--add-dir",
                str(self.root / "api"),
            ],
        )
        _, client = self.prepare("client", "client")
        self.assertNotIn("--add-dir", launch.start_command("client", "w3:p8", client))

    def test_temporary_access_is_explicit(self):
        create, extras = self.prepare(
            "specialist-data-2", "specialist-data", "api", ["client app"]
        )
        self.assertEqual(create[5], str(self.root / "api"))
        self.assertEqual(extras, [str(self.root / "client app")])
        self.assertNotIn("specialist-data", self.profile["roles"])

    def test_invalid_or_unavailable_targets(self):
        (self.root / "escape").symlink_to(self.root.parent)
        for args in [
            ("client", "client", "api"),
            ("client", "client", None, ["api"]),
            ("client", "unknown"),
            ("data", "specialist-", "api"),
            ("data", "specialist-data"),
            ("data", "specialist-data", "escape"),
            ("data", "specialist-data", "../"),
            ("data", "specialist-data", "missing"),
            ("data", "specialist-data", "api", ["missing"]),
            ("--help",),
            ("bad name", "client"),
            ("x" * 33, "client"),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.prepare(*args)
        (self.root / "api").rmdir()
        with self.assertRaises(ValueError):
            self.prepare("review", "review")

    def test_no_start_without_returned_pane(self):
        for pane in (None, "", " ", "--current"):
            with self.subTest(pane=pane), self.assertRaises(ValueError):
                launch.start_command("lead", pane, [])
