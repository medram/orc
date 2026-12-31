import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "orc" / "scripts"
TASK = dict(id="one", role="writer", writes=["src/a"], name="writer-a", pane="pane-1")
RESULT = dict(implementation=True, behavior=False, candidate="rev1", reports={})


class StateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project("init", "--name", "Demo")
        self.project(
            "add",
            "writer",
            "--template",
            "implementer",
            "--purpose",
            "Edit",
            "--create",
            "src",
        )
        self.local = self.root / "orchestrator" / ".orc" / "local"

    def command(self, *args, script="state", root=None):
        return [
            sys.executable,
            str(SCRIPTS / f"{script}.py"),
            "--root",
            str(root or self.root),
            *args,
        ]

    def project(self, *args, root=None):
        subprocess.run(
            self.command(*args, script="project", root=root),
            check=True,
            stdout=subprocess.DEVNULL,
        )

    def cli(self, *args, data=None, reject=False, root=None):
        text = data if isinstance(data, str) else json.dumps(data)
        result = subprocess.run(
            self.command(*args, root=root), input=text, text=True, capture_output=True
        )
        if reject:
            self.assertNotEqual(result.returncode, 0, args)
            self.assertTrue(result.stderr)
            self.assertNotIn("Traceback", result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def begin(self):
        return Path(self.cli("begin", "feature", "--lead", "lead")["peers_file"])

    def test_concurrent_begins_exclude_one_another(self):
        procs = [
            subprocess.Popen(
                self.command("begin", name, "--lead", "lead"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            for name in ("a", "b")
        ]
        outputs = [proc.communicate() for proc in procs]
        winners = [
            json.loads(out)["feature"]
            for proc, (out, _) in zip(procs, outputs)
            if not proc.returncode
        ]
        self.assertEqual(winners, [self.cli("status")["feature"]])
        self.cli("begin", winners[0], "--lead", "lead", reject=True)

    def test_claim_rechecks_plan_and_rejects_entire_group(self):
        self.begin()
        second = dict(TASK, id="two", name="writer-b", pane="pane-2", writes=["src/b"])
        self.assertEqual(self.cli("plan", "feature", data=[TASK])["ready"], [TASK])
        for invalid in (
            dict(second, name=TASK["name"]),
            dict(second, pane=TASK["pane"]),
            dict(second, pane="lead"),
            dict(second, writes=["src/a/sub"]),
            dict(second, writes=["orchestrator"]),
            dict(second, id="one"),
        ):
            self.cli("claim", "feature", data=[TASK, invalid], reject=True)
        self.assertEqual(self.cli("status")["active"], [])
        self.cli("claim", "feature", data=[dict(second, writes=["src"])])
        self.cli("claim", "feature", data=[TASK], reject=True)
        self.cli("release", "wrong", "two", reject=True)
        self.cli("release", "feature", "two")
        self.cli("claim", "feature", data=[TASK])
        self.cli("claim", "feature", data=[TASK], reject=True)
        dependent = [dict(second, needs=["one"])]
        self.assertIn("two", self.cli("plan", "feature", data=dependent)["waiting"])
        self.cli("release", "feature", "one", "--done")
        self.assertEqual(
            self.cli("plan", "feature", data=dependent)["ready"], dependent
        )
        self.cli("claim", "feature", data=[TASK], reject=True)

    def test_roster_resume_and_retirement(self):
        path = self.begin()
        self.assertTrue(path.is_absolute())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.local.stat().st_mode & 0o777, 0o700)
        self.cli("claim", "feature", data=[TASK])
        self.assertEqual(json.loads(path.read_text())["members"], [])
        self.cli("set", "peers", "on")
        member = {k: TASK[k] for k in ("id", "name", "role", "pane")}
        self.assertEqual(json.loads(path.read_text())["members"], [member])
        self.cli("checkpoint", "feature", data="Awaiting edit")
        self.cli("resume", "feature", "--lead", "new", reject=True)
        self.cli(
            "resume", "feature", "--lead", TASK["pane"], "--confirmed", reject=True
        )
        state = self.cli("resume", "feature", "--lead", "new", "--confirmed")
        self.assertEqual(state["checkpoint"], "Awaiting edit")
        self.assertEqual(state["active"], [TASK])
        self.assertEqual(json.loads(path.read_text())["lead"], "new")
        self.cli("set", "peers", "off")
        self.assertEqual(
            json.loads(path.read_text()),
            dict(feature="feature", enabled=False, lead="new", members=[]),
        )
        self.cli("retire", "feature", "--confirmed", reject=True)
        self.cli("finish", "feature", data=RESULT, reject=True)
        self.cli("set", "peers", "on")
        self.cli("release", "feature", "one")
        self.assertEqual(json.loads(path.read_text())["members"], [])
        self.cli("retire", "feature", reject=True)
        self.cli("retire", "feature", "--confirmed")
        self.assertFalse(path.exists())
        self.assertNotIn("checkpoint", self.cli("status"))
        self.assertNotEqual(path, self.begin())

    def test_private_preferences_and_minimum_state(self):
        other = self.root / "other"
        other.mkdir()
        self.project("init", "--name", "Other", root=other)
        self.begin()
        self.cli("checkpoint", "feature", data="private progress")
        self.cli("set", "recovery", "off")
        self.cli("set", "peers", "on")
        self.cli("checkpoint", "feature", data="another summary", reject=True)
        self.cli("resume", "feature", "--lead", "new", "--confirmed", reject=True)
        self.cli(
            "claim",
            "feature",
            data=[
                dict(
                    TASK, role="specialist-temp", cwd="src", purpose="private objective"
                )
            ],
        )
        for file in self.local.rglob("*"):
            if file.is_file():
                self.assertNotRegex(
                    file.read_text(),
                    "private progress|private objective|another summary",
                )
        self.cli("release", "feature", "one")
        self.cli("finish", "feature", data=RESULT)
        self.assertEqual(
            self.cli("status"),
            dict(feature=None, preferences=dict(peers=True, recovery=False)),
        )
        self.assertEqual(
            self.cli("status", root=other)["preferences"],
            dict(peers=False, recovery=True),
        )

    def test_gate_failure_preserves_run(self):
        self.project("add", "audit", "--template", "reviewer", "--purpose", "Review")
        self.project("gates", "--review", "audit")
        path = self.begin()
        self.cli("finish", "feature", data=RESULT, reject=True)
        self.assertTrue(path.exists())
        report = dict(
            role="audit",
            candidate="rev1",
            verdict="Review: PASS",
            evidence="Checked edit boundary",
        )
        self.cli("finish", "feature", data=dict(RESULT, reports={"review": report}))
        self.assertFalse(path.exists())
        self.assertIsNone(self.cli("status")["feature"])

    def test_failed_roster_update_revokes_contact(self):
        path = self.begin()
        self.cli("set", "peers", "on")
        self.cli("claim", "feature", data=[TASK])
        path.chmod(0o644)
        self.cli("set", "peers", "off", reject=True)
        self.assertFalse(path.exists())
        self.cli("set", "peers", "off")
        self.assertEqual(json.loads(path.read_text())["members"], [])

    def test_unsafe_paths_do_not_redirect_writes(self):
        outside = self.root / "outside"
        outside.mkdir(mode=0o700)
        self.local.symlink_to(outside)
        self.cli("set", "peers", "on", reject=True)
        self.assertFalse(list(outside.iterdir()))
        self.local.unlink()
        path = self.begin()
        target = outside / "file"
        target.write_text("untouched")
        path.unlink()
        path.symlink_to(target)
        self.cli("set", "peers", "on", reject=True)
        self.assertEqual(target.read_text(), "untouched")
