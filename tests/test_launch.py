import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills" / "orc" / "scripts")
)
import launch
from project import KNOWLEDGE
from wave import select_wave


class LaunchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="project with spaces ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for path in ("orchestrator", "review desk", "client app", "api"):
            (self.root / path).mkdir()
        self.profile = {
            "name": "Example Project",
            "max_workers": 2,
            "knowledge": {},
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
        requested = str(uuid4())
        first = launch.start_command("review-2", "w3:p9", extras, requested)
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
        self.assertEqual(first[9], requested)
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
        self.assertNotIn("--add-dir", launch.start_command("client", "w3:p8", client, str(uuid4())))

    def test_knowledge_add_dirs_are_audience_scoped_and_not_duplicated(self):
        self.profile["knowledge"] = dict(
            common=dict(roles="all", when="Vocabulary"),
            review_only=dict(roles=["review"], when="Assess a diff"),
        )
        for name in ("common", "review_only", "not-listed"):
            (self.root / KNOWLEDGE / name).mkdir(parents=True)
        common, review_only = (str(self.root / KNOWLEDGE / name) for name in ("common", "review_only"))
        _, extras = self.prepare("audit", "review")
        args = launch.start_command("audit", "w3:p8", extras, str(uuid4()))
        self.assertEqual(args[10:], [
            "--add-dir", str(self.root / "client app"), "--add-dir", str(self.root / "api"),
            "--add-dir", common, "--add-dir", review_only,
        ])
        self.assertEqual(self.prepare("client", "client")[1], [common])
        self.assertEqual(self.prepare("temp", "specialist-research", "api")[1], [common])
        self.assertEqual(self.prepare("temp", "specialist-research", ".")[1], [])
        self.assertEqual(self.prepare("lead")[1], [])

    def test_temporary_access_is_explicit(self):
        create, extras = self.prepare(
            "specialist-data-2", "specialist-data", "api", ["client app"]
        )
        self.assertEqual(create[5], str(self.root / "api"))
        self.assertEqual(extras, [str(self.root / "client app")])
        self.assertNotIn("specialist-data", self.profile["roles"])

    def test_planned_specialist_scope_is_launchable(self):
        task = dict(
            id="render", role="specialist-3d", name="specialist-3d-2",
            purpose="Inspect the viewer", cwd=str(self.root / "client app"),
            extra_dirs=["./api"], writes=["client app/new/[id]/page.tsx"],
        )
        ready = select_wave(self.root, self.profile, [], [], [task])["ready"][0]
        self.assertEqual((ready["cwd"], ready["extra_dirs"]), ("client app", ["api"]))
        create, extras = self.prepare(
            ready["name"], ready["role"], ready["cwd"], ready["extra_dirs"]
        )
        self.assertEqual(create[5], str(self.root / "client app"))
        self.assertEqual(extras, [str(self.root / "api")])

    def test_plan_and_launch_reject_the_same_invalid_worker_access(self):
        (self.root / "file").touch()
        (self.root / "alias").symlink_to(self.root / "api")
        (self.root / "orchestrator/.orc/local").mkdir(parents=True)
        (self.root / KNOWLEDGE / "common").mkdir(parents=True)
        (self.root / "topic-alias").symlink_to(KNOWLEDGE / "common")
        for role, cwd, extra in (
            ("specialist-", "api", []),
            ("specialist-9" + "x" * 21, "api", []),
            ("specialist-3d", None, []),
            ("specialist-3d", "missing", []),
            ("specialist-3d", "api", ["missing"]),
            ("specialist-3d", "file", []),
            ("specialist-3d", "api", ["alias"]),
            ("specialist-3d", "api", ["orchestrator/.orc/local"]),
            ("specialist-3d", "api", ["topic-alias"]),
            ("specialist-3d", (KNOWLEDGE / "common").as_posix(), []),
            ("specialist-3d", "../", []),
            ("client", "api", []),
            ("client", None, ["api"]),
        ):
            with self.subTest(role=role, cwd=cwd, extra=extra):
                task = dict(id="a", role=role, cwd=cwd, extra_dirs=extra, purpose="Test")
                with self.assertRaises(ValueError):
                    select_wave(self.root, self.profile, [], [], [task])
                with self.assertRaises(ValueError):
                    self.prepare("worker", role, cwd, extra)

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
                launch.start_command("lead", pane, [], str(uuid4()))
