import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_candidate import fixture_repo

from project import PROFILE, load_profile

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "orc" / "scripts"
TASK = dict(id="one", role="writer", writes=["src/a"], name="writer-a", pane="pane-1")


class StateCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if k != "HERDR_PANE_ID"}
        self.fence = ()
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
        if script == "state" and args[0] == "begin" and "--revision" not in args:
            args += ("--revision", "v1", "--require", "one")
            gates = load_profile(root or self.root)["gates"]
            for gate in ("review", "qa"):
                if gate not in gates:
                    args += (f"--exclude-{gate}", "not configured for this fixture")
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

    def cli(self, *args, data=None, reject=False, root=None, fence=None):
        text = data if isinstance(data, str) else json.dumps(data)
        if args[0] not in ("begin", "status", "diagnose", "progress") and root is None:
            args += self.fence if fence is None else fence
        result = subprocess.run(
            self.command(*args, root=root), input=text, text=True, capture_output=True,
            env=self.env,
        )
        if reject:
            self.assertNotEqual(result.returncode, 0, args)
            self.assertTrue(result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        if args[0] in ("begin", "resume"):
            self.fence = ("--run", out["run"], "--generation", str(out["generation"]))
        if args[0] in ("finish", "retire"):
            self.fence = ()
        return out

    def begin(self, *options):
        out = self.cli("begin", "feature", "--lead", "lead", *options)
        return Path(out["peers_file"])

    def approve(self, *tasks):
        plan = []
        for task in tasks:
            row = {k: v for k, v in task.items() if k not in ("name", "pane", "session")}
            row.setdefault("objective", f"Deliver {task['id']}")
            plan.append(row)
        return self.cli("approve", "feature", data=plan)

    def handoff(self, key):
        self.cli("dispatch", "feature", key)
        self.cli("delivery", "feature", key, "reported", "--result", f"Delivered {key}",
                 "--evidence", "Inspected owner output")
        return self.cli("release", "feature", key, "--done")

    def complete(self, task=None, *remaining):
        task = task or dict(TASK, writes=[])
        self.approve(task, *remaining)
        self.cli("claim", "feature", data=[task])
        return self.handoff(task["id"])


class StateTest(StateCase):
    def test_concurrent_begins_exclude_one_another(self):
        procs = [
            subprocess.Popen(
                self.command("begin", name, "--lead", "lead"),
                env=self.env,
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

    def test_gate_changes_cannot_downgrade_a_running_feature(self):
        self.project("add", "audit", "--template", "reviewer", "--purpose", "Review")
        self.project("gates", "--review", "audit")
        self.begin()
        result = subprocess.run(
            self.command("gates", "--remove", "review", script="project"),
            capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("active feature", result.stderr)
        self.complete()
        self.cli("finish", "feature", reject=True)
        self.cli("retire", "feature", "--confirmed")
        self.project("gates", "--remove", "review")
        self.begin()
        self.complete()
        self.assertIsNone(self.cli("finish", "feature")["feature"])

    def test_roles_cannot_change_while_active(self):
        self.begin()
        args = ("add", "docs", "--template", "specialist", "--purpose", "Docs")
        result = subprocess.run(self.command(*args, script="project"), capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("active feature", result.stderr)
        self.assertFalse((self.local.parent / "roles/docs").exists())
        self.cli("retire", "feature", "--confirmed")
        self.project(*args)
        self.assertTrue((self.local.parent / "roles/docs/AGENTS.md").is_file())

    def test_takeover_fences_old_commands_even_in_the_same_pane(self):
        self.begin()
        old = self.fence
        self.approve(TASK)
        self.cli("claim", "feature", data=[TASK])
        self.cli("resume", "feature", "--lead", "lead", "--confirmed")
        self.assertNotEqual(old, self.fence)
        for command in (
            ("release", "feature", "one", "--done"), ("dispatch", "feature", "one"),
            ("set", "peers", "on"), ("checkpoint", "feature"),
            ("resume", "feature", "--lead", "another", "--confirmed"),
            ("claim", "feature"), ("finish", "feature"), ("retire", "feature", "--confirmed"),
        ):
            with self.subTest(command=command):
                error = self.cli(*command, fence=old, data=[TASK], reject=True)
                self.assertIn("stale leadership", error)
        self.cli("release", "feature", "one", fence=(), reject=True)
        self.env["HERDR_PANE_ID"] = "wrong"
        self.cli("dispatch", "feature", "one", reject=True)
        self.env["HERDR_PANE_ID"] = "lead"
        self.assertEqual(self.cli("dispatch", "feature", "one"), TASK)
        self.cli("delivery", "feature", "one", "stopped", "--confirmed", "--evidence", "Pane idle, no work")
        self.cli("release", "feature", "one")
        self.cli("retire", "feature", "--confirmed")
        self.cli("set", "peers", "on", fence=old, reject=True)
        self.begin()
        self.cli("retire", "feature", "--confirmed", fence=old, reject=True)
        self.assertFalse(self.cli("status")["preferences"]["peers"])

    def test_literal_route_survives_plan_claim_and_active_replay(self):
        route = "src/app/dashboard/employees/edit/[id]/page.tsx"
        task = dict(TASK, writes=[str(self.root / route)])
        self.cli("plan", "feature", data=[task], reject=True)
        self.begin()
        ready = self.cli("plan", "feature", data=[task])["ready"]
        self.assertEqual(ready, [dict(TASK, writes=[route])])
        self.approve(task)
        claimed = self.cli("claim", "feature", data=ready)
        self.assertEqual(claimed["active"], ready)
        parent = dict(id="parent", role="writer", writes=[str(Path(route).parent)])
        self.assertEqual(
            self.cli("plan", "feature", data=[parent])["waiting"],
            {"parent": "Overlapping write scope"},
        )

    def test_claim_rechecks_plan_and_rejects_entire_group(self):
        self.begin()
        second = dict(TASK, id="two", name="writer-b", pane="pane-2", writes=["src/b"])
        self.assertEqual(self.cli("plan", "feature", data=[TASK])["ready"], [TASK])
        self.approve(TASK, second)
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
        self.approve(TASK, dict(second, writes=["src"]))
        self.cli("claim", "feature", data=[dict(second, writes=["src"])])
        self.cli("claim", "feature", data=[TASK], reject=True)
        self.cli("release", "wrong", "two", reject=True)
        self.cli("release", "feature", "two")
        self.cli("claim", "feature", data=[TASK])
        self.cli("claim", "feature", data=[TASK], reject=True)
        dependent = [dict(second, needs=["one"])]
        self.assertIn("two", self.cli("plan", "feature", data=dependent)["waiting"])
        self.handoff("one")
        self.assertEqual(
            self.cli("plan", "feature", data=dependent)["ready"], dependent
        )
        self.cli("claim", "feature", data=[TASK], reject=True)

    def test_claim_preserves_lineage_and_normalizes_paths(self):
        self.begin()
        pre = dict(
            id="pre",
            role="writer",
            writes=[],
            name="writer-pre",
            pane="pane-pre",
            session="sess-pre-1",
        )
        spec = dict(
            id="spec",
            role="specialist-edge",
            purpose="Check rounding edges",
            cwd=str(self.root / "src"),
            writes=[],
            name="specialist-edge",
            pane="pane-spec",
        )
        self.approve(pre, spec, TASK)
        self.cli("claim", "feature", data=[pre, spec])
        active = {t["id"]: t for t in self.cli("status")["active"]}
        self.assertEqual(active["pre"]["session"], "sess-pre-1")
        self.assertEqual(active["spec"]["purpose"], "Check rounding edges")
        self.assertEqual(active["spec"]["cwd"], "src")
        self.cli("set", "peers", "on")
        roster = json.loads((self.local / "state.json").read_text())
        self.assertEqual({t["id"] for t in roster["active"]}, {"pre", "spec"})
        status = self.cli("status")
        members = json.loads(Path(status["peers_file"]).read_text())["members"]
        self.assertTrue(members)
        for member in members:
            self.assertEqual(set(member), {"id", "role", "name", "pane"})

        self.handoff("pre")
        self.handoff("spec")
        build = dict(
            id="build",
            role="writer",
            writes=[str(self.root / "src" / "from_abs")],
            needs=["pre"],
            name="writer-b",
            pane="pane-b",
            session="sess-pre-1",
        )
        self.approve(build, TASK)
        self.cli("claim", "feature", data=[build])
        status = self.cli("status")
        self.assertEqual(status["active"][0]["writes"], ["src/from_abs"])
        self.assertEqual(status["active"][0]["needs"], ["pre"])
        self.assertEqual(status["active"][0]["session"], "sess-pre-1")
        self.assertEqual(status["done"], ["pre", "spec"])

        for invalid in (
            dict(
                id="bad1", role="writer", name="writer-c", pane="pane-c", session="  "
            ),
            dict(
                id="bad2",
                role="writer",
                name="writer-c",
                pane="pane-c",
                purpose=123,
            ),
            dict(
                id="bad3",
                role="writer",
                name="writer-c",
                pane="pane-c",
                writes=[str(self.root.parent / "outside.py")],
            ),
        ):
            self.cli("claim", "feature", data=[invalid], reject=True)
        self.assertEqual([t["id"] for t in self.cli("status")["active"]], ["build"])

    def test_roster_resume_and_retirement(self):
        path = self.begin()
        self.assertTrue(path.is_absolute())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.local.stat().st_mode & 0o777, 0o700)
        self.approve(TASK)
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
        self.cli("finish", "feature", reject=True)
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
                    TASK, role="specialist-temp", cwd="src", purpose="private objective", writes=[]
                )
            ],
        )
        # Checkpoint text never reaches disk with recovery off. The active
        # specialist's purpose (its task authorization scope) stays in state.json
        # for lead audit, but is never published to worker-facing peers.json.
        self.assertIn("private objective", (self.local / "state.json").read_text())
        for file in self.local.rglob("*"):
            if file.is_file():
                self.assertNotRegex(
                    file.read_text(),
                    "private progress|another summary",
                )
                if file.name == "peers.json":
                    self.assertNotIn("private objective", file.read_text())
        self.handoff("one")
        self.assertNotIn("private objective", (self.local / "state.json").read_text())
        self.cli("finish", "feature")
        self.assertEqual(
            self.cli("status"),
            dict(feature=None, preferences=dict(peers=False, recovery=True)),
        )
        self.assertEqual(
            self.cli("status", root=other)["preferences"],
            dict(peers=False, recovery=True),
        )

    def test_idle_set_updates_yaml_not_private_state_and_keeps_fences(self):
        profile = self.root / PROFILE
        profile.write_text(profile.read_text().replace("peers: false", "peers: false  # owner consent"))
        self.cli("set", "peers", "on", fence=("--run", "old", "--generation", "1"), reject=True)
        self.assertFalse(self.local.exists())
        self.assertEqual(self.cli("set", "peers", "on")["preferences"], dict(peers=True, recovery=True))
        self.assertIn("peers: true", profile.read_text())
        self.assertIn("# owner consent", profile.read_text())
        self.assertFalse(self.local.exists())
        before = profile.read_bytes()
        self.cli("set", "peers", "on")
        self.assertEqual(profile.read_bytes(), before)
        self.assertTrue(self.cli("status")["preferences"]["peers"])

        self.begin()
        self.cli("retire", "feature", "--confirmed")
        private = self.local / "state.json"
        saved = private.read_bytes()
        orphan = self.local / ("a" * 32)
        orphan.mkdir(mode=0o700)
        self.assertIn("incomplete publication", self.cli("set", "recovery", "off", reject=True))
        self.assertEqual(profile.read_bytes(), before)
        orphan.rmdir()
        self.cli("set", "recovery", "off")
        self.assertEqual(private.read_bytes(), saved)
        self.assertFalse(self.cli("status")["preferences"]["recovery"])

    def test_hand_edits_apply_at_begin_and_after_finish_or_retire(self):
        profile = self.root / PROFILE
        self.local.mkdir(mode=0o700)
        private = self.local / "state.json"
        private.write_text('{"feature":null,"preferences":{"peers":false,"recovery":true}}')
        private.chmod(0o600)
        saved = private.read_bytes()
        profile.write_text(profile.read_text().replace("peers: false", "peers: true")
                           .replace("recovery: true", "recovery: false"))
        config = profile.read_bytes()
        defaults = dict(peers=True, recovery=False)
        self.assertEqual(self.cli("status")["preferences"], defaults)
        self.assertEqual(private.read_bytes(), saved)
        for end in ("finish", "retire"):
            with self.subTest(end=end):
                roster = self.begin()
                self.assertEqual(self.cli("status")["preferences"], defaults)
                self.assertTrue(json.loads(roster.read_text())["enabled"])
                self.cli("set", "peers", "off")
                self.assertFalse(json.loads(roster.read_text())["enabled"])
                self.cli("set", "recovery", "on")
                self.cli("checkpoint", "feature", data="Run-only recovery")
                self.complete()
                result = self.cli(end, "feature", *(("--confirmed",) if end == "retire" else ()))
                self.assertEqual(result["preferences"], defaults)
                self.assertIsNotNone(result["summary"]["metrics"])
                self.assertEqual(json.loads(private.read_text())["preferences"], defaults)
                self.assertEqual(profile.read_bytes(), config)
        self.begin()
        self.assertEqual(self.cli("status")["preferences"], defaults)

    def test_active_profile_digest_ignores_comments_not_semantics(self):
        self.begin()
        profile = self.root / PROFILE
        source = profile.read_text()
        profile.write_text("# Cosmetic edit\n" + source)
        self.assertTrue(self.cli("diagnose")["healthy"])
        self.cli("set", "peers", "on")
        profile.write_text(source.replace("max_workers: 4", "max_workers: 5"))
        error = self.cli("set", "peers", "off", reject=True)
        self.assertIn("project profile changed", error)
        info = self.cli("diagnose")
        self.assertFalse(info["healthy"])
        self.assertTrue(info["profile_valid"] and info["state_valid"])
        profile.write_text(source)
        self.assertTrue(self.cli("status")["preferences"]["peers"])

    def test_diagnosis_is_read_only_even_when_configuration_is_broken(self):
        self.assertTrue(self.cli("diagnose")["healthy"])
        self.assertFalse(self.local.exists())
        self.begin()
        self.approve(TASK)
        self.cli("claim", "feature", data=[TASK])
        before = (self.local / "state.json").read_bytes()
        (self.root / "src").rename(self.root / "moved")
        info = self.cli("diagnose")
        self.assertFalse(info["profile_valid"])
        self.assertTrue(info["state_valid"])
        self.assertEqual(info["active"][0]["writes"], TASK["writes"])
        self.assertEqual(info["roster"], "consistent")
        self.cli("release", "feature", "one", reject=True)
        self.assertEqual((self.local / "state.json").read_bytes(), before)

    def test_malformed_state_blocks_mutations_without_leaking_contents(self):
        self.begin()
        path = self.local / "state.json"
        valid = json.loads(path.read_text())
        for patch_data in ({"generation": True}, {"run": "../redirect"}, {"active": [None]},
                           {"done": ["a", "a"]}, {"attempts": {}}, {"contract": None},
                           {"preferences": {"peers": 0, "recovery": True}}):
            with self.subTest(patch_data=patch_data):
                content = json.dumps(valid | patch_data)
                path.write_text(content)
                self.assertFalse(self.cli("diagnose")["state_valid"])
                self.cli("set", "peers", "on", reject=True)
                self.assertEqual(path.read_text(), content)

    def test_missing_and_inconsistent_rosters_require_confirmed_repair(self):
        path = self.begin()
        path.unlink()
        self.assertEqual(self.cli("diagnose")["roster"], "missing")
        self.assertFalse(path.exists())
        self.cli("status", reject=True)
        self.cli("claim", "feature", data=[TASK], reject=True)
        self.cli("repair", reject=True)
        self.cli("repair", "--confirmed")
        self.assertTrue(self.cli("diagnose")["healthy"])
        path.write_text("{}")
        self.assertEqual(self.cli("diagnose")["roster"], "inconsistent")
        self.cli("repair", "--confirmed")
        self.assertEqual(json.loads(path.read_text())["lead"], "lead")

    def test_committed_state_survives_publication_and_cleanup_failure(self):
        import state
        path = self.begin()
        old = state.atomic
        def fail_roster(target, data):
            if target == path:
                raise OSError("publication interrupted")
            old(target, data)

        args = self.command("set", "peers", "on", *self.fence)[1:]
        with patch.object(state, "atomic", fail_roster), patch.object(sys, "argv", args), \
                patch.dict(os.environ, self.env, clear=True), self.assertRaises(SystemExit):
            state.main()
        self.assertEqual(self.cli("diagnose")["roster"], "missing")
        self.cli("repair", "--confirmed")
        self.assertTrue(json.loads(path.read_text())["enabled"])
        extra = path.parent / "unrelated"
        extra.write_text("untouched")
        error = self.cli("retire", "feature", "--confirmed", reject=True)
        self.assertIn("feature cleared", error)
        info = self.cli("diagnose")
        self.assertIsNone(info["feature"])
        self.assertEqual(info["cleanup"], [path.parent.name])
        self.cli("repair", "--confirmed", fence=(), reject=True)
        self.assertEqual(extra.read_text(), "untouched")
        extra.unlink()
        self.cli("repair", "--confirmed", fence=())
        self.assertTrue(self.cli("diagnose")["healthy"])

    def test_failed_roster_update_revokes_contact(self):
        path = self.begin()
        self.cli("set", "peers", "on")
        self.approve(TASK)
        self.cli("claim", "feature", data=[TASK])
        path.chmod(0o644)
        self.cli("set", "peers", "off", reject=True)
        self.assertFalse(path.exists())
        self.cli("repair", "--confirmed")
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


class GateCase(StateCase):
    def setUp(self):
        super().setUp()
        self.repo = self.root / "src"
        fixture_repo(self.repo)
        for role, template in (("audit", "reviewer"), ("verify", "qa")):
            self.project("add", role, "--template", template, "--purpose", "Check", "--extra", "src")
        self.project("gates", "--review", "audit", "--qa", "verify")
        self.file = self.repo / "a"

    def freeze(self):
        result = self.cli("freeze", "feature", data={"src": ["src/a"]})
        return result["manifest"]["id"]

    def prepare(self, *options):
        self.begin(*options)
        self.file.write_text("ready")
        self.complete(TASK)
        return self.freeze()

    def gate(self, role, candidate, attempt=1):
        return dict(id=f"{role}-{attempt}", role=role, candidate=candidate, name=role,
                    pane=f"{role}-pane", session=f"{role}-session")

    def report(self, task, verdict, *, reject=False, **overrides):
        body = dict(task, verdict=verdict, evidence="Inspected the scoped invoice behavior")
        return self.cli("report", "feature", task["id"], data=body | overrides, reject=reject)

    def assign_gates(self, *tasks):
        self.cli("claim", "feature", data=list(tasks))
        for task in tasks:
            self.cli("dispatch", "feature", task["id"])


class AcceptanceTests(GateCase):
    defect = dict(id="zero", owner="one", summary="Zero label missing", blocking=True)

    def test_reports_require_actual_assignments_and_current_evidence(self):
        candidate = self.prepare()
        audit = self.gate("audit", candidate)
        qa = self.gate("verify", candidate)
        self.report(audit, "Review: PASS", reject=True)
        self.cli("finish", "feature", data={"implementation": False, "behavior": False}, reject=True)
        self.cli("claim", "feature", data=[dict(audit, candidate="invented")], reject=True)
        self.assign_gates(audit, qa)
        self.cli("release", "feature", audit["id"], "--done", reject=True)
        for field, value in (("id", "other"), ("role", "writer"), ("candidate", "old"), ("session", "other"),
                             ("pane", "wrong"), ("name", "other"), ("evidence", "  "),
                             ("evidence", True)):
            with self.subTest(field=field):
                self.report(audit, "Review: PASS", reject=True, **{field: value})
        for verdict in ("PASS", "FAIL", "QA: PASS"):
            self.report(audit, verdict, reject=True)
        self.report(audit, "Review: PASS")
        failed = self.report(qa, "QA: FAIL", findings=[self.defect])
        self.assertEqual(failed["attempts"]["qa"][0]["session"], qa["session"])
        self.assertNotIn(qa["id"], failed["done"])
        self.cli("finish", "feature", data={"reports": {"qa": {"verdict": "QA: PASS"}}}, reject=True)
        self.cli("claim", "feature", data=[qa], reject=True)
        retry = self.gate("verify", candidate, 2)
        self.assign_gates(retry)
        passed = self.report(retry, "QA: PASS", resolves={"zero": "Confirmed zero label in fixture"})
        self.assertEqual(passed["attempts"]["qa"][-1]["attempt"], 2)
        self.assertIsNone(self.cli("finish", "feature")["feature"])

    def test_drift_blocks_gate_acceptance_and_invalidates_previous_passes(self):
        candidate = self.prepare()
        audit = self.gate("audit", candidate)
        qa = self.gate("verify", candidate)
        self.assign_gates(audit, qa)
        self.report(audit, "Review: PASS")
        self.file.write_text("drift")
        self.report(qa, "QA: PASS", reject=True)
        self.cli("delivery", "feature", qa["id"], "stopped", "--confirmed", "--evidence", "QA stopped")
        self.cli("release", "feature", qa["id"])
        self.file.write_text("ready")
        self.assertEqual(candidate, self.freeze())
        retry = self.gate("verify", candidate, 2)
        self.assign_gates(retry)
        self.report(retry, "QA: PASS")
        self.cli("finish", "feature", reject=True)
        audit = self.gate("audit", candidate, 2)
        self.assign_gates(audit)
        self.report(audit, "Review: PASS")
        self.file.write_text("new content")
        self.assertIn("drift", self.cli("finish", "feature", reject=True))
        self.file.write_text("ready")
        self.cli("finish", "feature", reject=True)
        self.assertTrue(self.cli("status")["drifted"])

    def test_required_work_cannot_be_skipped_and_fixes_need_fresh_gates(self):
        self.begin("--require", "two")
        self.file.write_text("initial")
        self.complete(TASK, dict(TASK, id="two", writes=[]))
        scope = {"src": ["src/a"]}
        self.cli("freeze", "feature", data=scope, reject=True)
        self.cli("finish", "feature", reject=True)
        self.complete(dict(TASK, id="two", writes=[]))
        candidate = self.freeze()
        audit = self.gate("audit", candidate)
        qa = self.gate("verify", candidate)
        self.assign_gates(audit, qa)
        self.report(audit, "Review: PASS")
        self.report(qa, "QA: FAIL", findings=[self.defect])
        fix = dict(TASK, id="fix", fixes=["zero"])
        self.approve(fix)
        self.cli("claim", "feature", data=[fix])
        self.cli("release", "feature", "fix")
        self.cli("freeze", "feature", data=scope, reject=True)
        self.complete(fix)
        self.file.write_text("fixed")
        candidate = self.freeze()
        qa = self.gate("verify", candidate, 2)
        self.assign_gates(qa)
        self.report(qa, "QA: PASS", resolves={"zero": "Zero label passes"})
        self.assertIn("Review: PASS", self.cli("finish", "feature", reject=True))

    def test_exclusions_require_reasons_and_amendments_only_strengthen_obligations(self):
        self.cli("begin", "feature", "--lead", "lead", "--exclude-qa", " ", reject=True)
        candidate = self.prepare("--exclude-qa", "internal only", "--exclude-review", "analysis")
        contract = self.cli("status")["contract"]
        self.assertEqual(contract["gates"], {"review": "audit"})
        self.assertEqual(contract["excluded"], {"qa": "internal only"})
        self.cli("amend", "feature", "--revision", "v2", "--reason", "behavior added",
                 "--include", "qa", "--require", "more")
        self.cli("finish", "feature", reject=True)
        self.complete(dict(TASK, id="more", writes=[]))
        self.assertNotEqual(self.freeze(), candidate)
        self.assertEqual(self.cli("status")["contract"]["gates"], {"review": "audit", "qa": "verify"})
        self.cli("finish", "feature", reject=True)


class CustomGateTests(GateCase):
    def setUp(self):
        super().setUp()
        self.project("add", "style", "--template", "specialist", "--purpose", "Check style",
                     "--extra", "src")
        self.project("gates", "--set", "standards=style")

    def test_custom_gate_applies_by_default_and_gates_finish_on_its_own_verdicts(self):
        candidate = self.prepare()
        status = self.cli("status")
        self.assertEqual(status["contract"]["gates"],
                         {"review": "audit", "qa": "verify", "standards": "style"})
        self.assertEqual(status["contract"]["excluded"], {})
        self.assertEqual(set(status["attempts"]), {"review", "qa", "standards"})
        self.assertEqual(status["attempts"]["standards"], [])
        self.assertEqual(self.cli("progress")["gates"]["standards"]["status"], "pending")
        self.assertTrue(self.cli("diagnose")["healthy"])
        style = self.gate("style", candidate)
        audit = self.gate("audit", candidate)
        qa = self.gate("verify", candidate)

        self.cli("claim", "feature", data=[dict(style, candidate="invented")], reject=True)
        without_candidate = {k: v for k, v in style.items() if k != "candidate"}
        self.cli("claim", "feature", data=[without_candidate], reject=True)
        self.assign_gates(audit, qa, style)
        self.cli("finish", "feature", reject=True)

        self.report(audit, "Review: PASS")
        self.report(qa, "QA: PASS")
        for verdict in ("Standards: FAIL", "Review: PASS", "QA: PASS", "PASS"):
            self.report(style, verdict, reject=True)
        self.report(style, "Standards: CHANGES_REQUESTED", reject=True)

        finding = dict(id="naming", owner="one", summary="Naming rule mismatch", blocking=True)
        failed = self.report(style, "Standards: CHANGES_REQUESTED", findings=[finding])
        self.assertEqual(failed["attempts"]["standards"][-1]["verdict"], "Standards: CHANGES_REQUESTED")
        self.assertEqual(failed["findings"]["naming"]["gate"], "standards")
        self.assertNotIn(style["id"], failed["done"])
        progress = self.cli("progress")
        self.assertEqual(progress["gates"]["standards"]["status"], "failed")
        self.assertEqual(progress["blockers"][style["id"]], "failed")
        self.assertIn("naming", progress["open_issues"])
        self.assertIn("unresolved blocking findings", self.cli("finish", "feature", reject=True))

        fix = dict(TASK, id="fix", fixes=["naming"])
        self.approve(fix)
        self.cli("claim", "feature", data=[fix])
        self.cli("release", "feature", "fix")
        self.complete(fix)
        self.file.write_text("fixed")
        candidate2 = self.freeze()

        audit2, qa2, style2 = (self.gate(role, candidate2, 2)
                               for role in ("audit", "verify", "style"))
        self.assign_gates(audit2, qa2, style2)
        self.assertIn("resolve blocking findings", self.report(style2, "Standards: PASS", reject=True))
        self.assertIn(style2["id"], [t["id"] for t in self.cli("status")["active"]])

        passed = self.report(style2, "Standards: PASS", resolves={"naming": "Naming rule verified"})
        self.assertIn(style2["id"], passed["done"])
        self.assertEqual(passed["findings"]["naming"]["resolved_by"], style2["id"])
        self.cli("finish", "feature", reject=True)
        self.report(audit2, "Review: PASS")
        self.cli("finish", "feature", reject=True)
        self.report(qa2, "QA: PASS")
        finished = self.cli("finish", "feature")
        self.assertIsNone(finished["feature"])
        self.assertEqual(finished["summary"]["outcome"], "completed")
        self.assertTrue(self.cli("diagnose")["healthy"])

    def test_custom_gate_exclusion_amend_and_idle_config_change(self):
        self.cli("begin", "feature", "--lead", "lead", "--exclude-standards", " ", reject=True)
        self.begin("--exclude-standards", "documentation only")
        status = self.cli("status")
        self.assertEqual(status["contract"]["gates"], {"review": "audit", "qa": "verify"})
        self.assertEqual(status["contract"]["excluded"], {"standards": "documentation only"})
        self.assertEqual(status["attempts"]["standards"], [])
        self.assertEqual(self.cli("progress")["excluded"], {"standards": "documentation only"})

        self.cli("approve", "feature", data=[
            {"id": "sty", "role": "style", "objective": "Check style"}
        ], reject=True)
        self.cli("claim", "feature", data=[self.gate("style", "candidate")], reject=True)

        amended = self.cli("amend", "feature", "--revision", "v2", "--reason", "Code added",
                           "--include", "standards")
        self.assertEqual(amended["contract"]["gates"]["standards"], "style")
        self.assertEqual(amended["contract"]["excluded"], {})
        self.assertIsNone(self.cli("retire", "feature", "--confirmed")["feature"])

        self.project("gates", "--remove", "standards")
        self.assertEqual(load_profile(self.root)["gates"], {"review": "audit", "qa": "verify"})
        self.assertTrue(self.cli("diagnose")["healthy"])
        self.cli("begin", "feature", "--lead", "lead", "--exclude-unknown", "reason", reject=True)
