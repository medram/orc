import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
import sys
from unittest.mock import patch
from uuid import uuid4

from test_state import StateCase, TASK
import launch
import project


class DiscoveryTests(StateCase):
    def setUp(self):
        super().setUp()
        self.session = str(uuid4())
        self.path = f"/data/2026-01-01T12-00-00_{self.session}.jsonl"
        self.context = {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_TAB_ID": "t1",
                        "HERDR_PANE_ID": "lead"}
        self.worker = dict(name=TASK["name"], pane_id=TASK["pane"], workspace_id="w1", agent="omp",
                           cwd=str(self.root / "src"), foreground_cwd=str(self.root / "src"),
                           agent_session={"kind": "path", "value": self.path}, agent_status="idle",
                           interactive_ready=True)
        self.argv = ["omp", "--session-id", self.session]
        self.rows = [self.worker]
        self.caller = dict(workspace_id="w1", tab_id="t1", pane_id="lead")

    def transport(self, command):
        if command == ["pane", "current", "--current"]:
            return {"pane": self.caller}
        if command == ["agent", "list"]:
            return {"agents": self.rows}
        if command == ["pane", "process-info", "--pane", TASK["pane"]]:
            return {"process_info": {"pane_id": TASK["pane"], "foreground_processes": [
                {"name": "omp", "argv": self.argv}]}}
        self.fail(f"unexpected control operation: {command}")

    def discover(self):
        with patch.dict(os.environ, self.context), patch.object(launch, "herdr", self.transport):
            return launch.discover(self.root, project.load_profile(self.root), "w1", "writer", None, [])

    def add_topics(self):
        profile = self.root / project.PROFILE
        topics = self.root / project.KNOWLEDGE
        for name in ("common", "unlisted"):
            (topics / name).mkdir()
        profile.write_text(profile.read_text().replace(
            "knowledge: {}\n", "knowledge:\n  common:\n    roles: all\n    when: Shared context\n", 1
        ))
        return topics

    def test_only_compatible_same_run_sessions_are_candidates(self):
        topics = self.add_topics()
        self.argv += ["--add-dir", str(topics / "common")]
        roster = self.begin()
        self.cli("set", "peers", "on")
        task = dict(TASK, writes=[], session=self.path)
        self.approve(task)
        self.cli("claim", "feature", data=[task])
        self.assertIn("already claimed", self.discover()["workers"][0]["reasons"])
        self.assertEqual(json.loads(roster.read_text())["members"],
                         [{k: task[k] for k in ("id", "role", "name", "pane")}])
        self.assertEqual(self.cli("status")["active"], [task])
        self.handoff(task["id"])
        self.rows += [dict(self.worker, workspace_id="w2", name="writer"),
                      dict(self.worker, workspace_id="w2", name="writer-2")]
        snapshot = (self.local / "state.json").read_bytes()
        found = self.discover()
        self.assertEqual(found["next_name"], "writer-3")
        self.assertEqual(len(found["workers"]), 1)
        self.assertEqual(found["workers"][0]["claim"], {k: task[k] for k in ("role", "name", "pane", "session")})
        self.assertEqual((self.local / "state.json").read_bytes(), snapshot)
        for change in ({"agent_session": None}, {"agent_session": {"value": str(uuid4())}},
                       {"agent_status": "blocked"}, {"interactive_ready": False},
                       {"foreground_cwd": "/other"}, {"name": "replacement"}, {"agent": "other"}):
            with self.subTest(change=change):
                self.rows = [dict(self.worker, **change)]
                row = self.discover()["workers"][0]
                self.assertFalse(row["eligible"])
                self.assertNotIn("claim", row)
                self.assertTrue(row["reasons"])
        self.rows = [self.worker]
        correct = self.argv.copy()
        for argv in (correct[:3], correct + ["--add-dir", str(topics / "unlisted")],
                     correct[:3] + [f"--add-dir={topics}"]):
            self.argv = argv
            self.assertIn("directories", self.discover()["workers"][0]["reasons"][0])
        self.argv = ["omp"]
        self.cli("finish", "feature")
        self.assertFalse(self.discover()["workers"][0]["eligible"])
        self.caller["tab_id"] = "elsewhere"
        with self.assertRaisesRegex(ValueError, "caller changed"):
            self.discover()

    def test_launch_compares_live_session_and_never_retries_or_resets(self):
        topics = self.add_topics()
        requested = []
        def start(command):
            if command[:2] == ["tab", "create"]:
                return {"root_pane": {"pane_id": TASK["pane"]}}
            if command[:2] == ["agent", "start"]:
                value = command[command.index("--session-id") + 1]
                requested.append(value)
                if len(requested) == 1:
                    self.worker["agent_session"]["value"] = f"/data/now_{value}.jsonl"
                args = command[command.index("--") + 1:]
                self.assertEqual(args[2:], ["--add-dir", str(topics / "common")])
                self.argv = ["omp", *args]
                return {"agent": self.worker}
            return self.transport(command)

        args = ["launch.py", "--root", str(self.root), "worker", TASK["name"], "--role", "writer"]
        with patch.dict(os.environ, self.context), patch.object(launch, "herdr", start), patch.object(sys, "argv", args):
            output = StringIO()
            with redirect_stdout(output):
                launch.main()
            confirmed = json.loads(output.getvalue())
            self.assertTrue(confirmed["eligible"])
            self.assertEqual(confirmed["requested_session"], requested[0])
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                launch.main()
            rejected = json.loads(output.getvalue())
            self.assertIn("requested session mismatch", rejected["reasons"])
            self.assertNotIn("claim", rejected)
            self.assertEqual(len(requested), 2)
            self.assertNotEqual(requested[0], requested[1])
