"""Exercise recovery across real, separate CLI processes in disposable workspaces."""

import json

from test_state import GateCase, StateCase, TASK


ONE = dict(TASK, writes=[], session="first-session")
TWO = dict(ONE, id="two", name="writer-b", pane="pane-2", session="second-session")
THREE = dict(ONE, id="three", name="writer-c", pane="pane-3", session="third-session")


class RecoveryTests(StateCase):
    def test_closed_graph_validation_is_separate_from_read_only_previews(self):
        roster = self.begin()
        path = self.local / "state.json"
        before = path.read_bytes(), roster.read_bytes()
        one = dict(id="one", role="writer", objective="Inspect labels")
        two = dict(one, id="two", needs=["one"])
        self.assertIn("two", self.cli("plan", "feature", data=[two])["waiting"])
        self.cli("claim", "feature", data=[ONE], reject=True)
        for graph, reason in (
            ([dict(one, needs=["typo"])], "unknown dependencies: typo"),
            ([dict(one, needs=["one"])], "self-dependency"),
            ([dict(one, needs=["two"]), two], "dependency cycle"),
            ([one, dict(two, needs=["one", "one"])], "duplicate dependency"),
            ([dict(one, objective="line\nbreak")], "objective"),
            ([dict(one, transcript="do not retain")], "scope"),
            ([dict(one, id="other")], "missing required tasks: one"),
            ([one, dict(two, writes=["orchestrator"])], "outside"),
        ):
            with self.subTest(reason=reason):
                error = self.cli("approve", "feature", data=graph, reject=True)
                self.assertIn(reason, error)
        self.assertEqual((path.read_bytes(), roster.read_bytes()), before)
        self.cli("approve", "feature", data=[one, two])
        self.cli("approve", "feature", data=[one], reject=True)
        self.cli("claim", "feature", data=[TWO], reject=True)
        self.cli("claim", "feature", data=[TASK], reject=True)
        self.assertEqual(self.cli("progress")["ready"], ["one"])

    def test_preflight_replanning_and_rejected_handoffs_do_not_drop_work(self):
        self.begin()
        pre = dict(ONE, id="pre")
        work = dict(ONE, needs=["pre"])
        self.approve(pre, dict(work, deferred=True))
        self.cli("claim", "feature", data=[pre])
        self.handoff("pre")
        stalled = self.cli("progress")
        self.assertTrue(stalled["stalled"])
        self.assertEqual(stalled["next"], "approve")
        self.assertIn("scope", stalled["waiting"]["one"])
        self.cli("claim", "feature", data=[work], reject=True)
        self.approve(work)
        self.cli("claim", "feature", data=[ONE], reject=True)
        self.cli("claim", "feature", data=[work])
        self.cli("dispatch", "feature", "one")
        self.cli("delivery", "feature", "one", "reported", "--result", "Partial inspection",
                 "--evidence", "Only positive totals checked")
        self.cli("release", "feature", "one", reject=True)
        self.cli("release", "feature", "one", "--reason", "Check zero totals too")
        pending = self.cli("progress")
        self.assertEqual(pending["changes"], {"one": "Check zero totals too"})
        self.assertEqual(pending["ready"], ["one"])
        self.assertEqual(pending["accepted"]["pre"]["session"], ONE["session"])
        self.cli("finish", "feature", reject=True)
        self.cli("claim", "feature", data=[work])
        self.handoff("one")
        self.cli("amend", "feature", "--require", "two", "--revision", "v2", "--reason", "More cases")
        self.assertEqual(self.cli("progress")["unplanned"], ["two"])
        self.complete(TWO)
        result = self.cli("finish", "feature")["summary"]
        self.assertEqual(result["changes"], {})
        self.assertEqual(result["accepted"]["one"]["needs"], ["pre"])
        self.assertEqual(result["revision"], "v2")

    def test_takeover_distinguishes_unprompted_uncertain_running_and_reported(self):
        roster = self.begin()
        old = self.fence
        self.cli("set", "peers", "on")
        self.approve(ONE, TWO, THREE)
        self.cli("claim", "feature", data=[ONE, TWO, THREE])
        for key in ("two", "three"):
            self.cli("dispatch", "feature", key)
        self.cli("delivery", "feature", "three", "submitted", "--evidence", "Submission acknowledged")
        self.cli("delivery", "feature", "three", "running", "--evidence", "Worker reading invoice")
        path = self.local / "state.json"
        before = path.read_bytes(), roster.read_bytes()
        active = self.cli("progress")["active"]
        self.assertEqual({k: v["stage"] for k, v in active.items()},
                         {"one": "claimed", "two": "uncertain", "three": "running"})
        self.assertEqual(active["three"]["objective"], "Deliver three")
        self.assertEqual((path.read_bytes(), roster.read_bytes()), before)
        self.assertNotIn("invoice", roster.read_text())
        self.cli("resume", "feature", "--lead", "next", reject=True)
        self.cli("resume", "feature", "--lead", "next", "--confirmed")
        self.assertEqual(self.cli("progress")["active"], active)
        for key in active:
            self.cli("release", "feature", key, "--done", reject=True)
        for key in ("two", "three"):
            self.cli("release", "feature", key, reject=True)
            self.cli("dispatch", "feature", key, reject=True)
        self.cli("delivery", "feature", "two", "running", "--evidence", "Observed", fence=old, reject=True)
        self.cli("delivery", "feature", "two", "running", "--evidence", "Matched session and assignment")
        self.handoff("one")
        self.cli("delivery", "feature", "three", "blocked", "--evidence", "Fixture permission required")
        self.cli("delivery", "feature", "two", "reported", "--evidence", "Missing result", reject=True)
        self.cli("delivery", "feature", "two", "reported", "--result", "Boundary cases",
                 "--evidence", "invoice.py:42")
        self.cli("resume", "feature", "--lead", "third", "--confirmed")
        self.cli("release", "feature", "two", "--done")
        blocked = self.cli("progress")
        self.assertTrue(blocked["stalled"])
        self.assertEqual(blocked["blockers"], {"three": "blocked"})
        self.assertEqual(blocked["accepted"]["two"]["evidence"], "invoice.py:42")
        self.cli("delivery", "feature", "three", "running", "--evidence", "Fixture available")
        self.cli("delivery", "feature", "three", "reported", "--result", "Verified labels",
                 "--evidence", "Three cases passed")
        self.cli("release", "feature", "three", "--done")
        self.assertEqual(self.cli("progress")["next"], "finish")
        summary = self.cli("finish", "feature")["summary"]
        self.assertEqual(summary["outcome"], "completed")
        self.assertEqual(summary["accepted"]["three"]["last_blocker"], "Fixture permission required")
        self.assertFalse(roster.exists())
        self.assertEqual(set(json.loads(path.read_text())), {"preferences", "feature"})
        self.assertEqual(self.cli("progress")["outcome"], "idle")

    def test_uncertain_send_needs_confirmed_non_delivery_and_has_one_retry(self):
        self.begin()
        self.approve(ONE)
        self.cli("claim", "feature", data=[ONE])
        self.cli("delivery", "feature", "one", "submitted", "--evidence", "Not sent", reject=True)
        self.cli("dispatch", "feature", "one")
        self.cli("delivery", "feature", "one", "submitted", "--evidence", "Acknowledged")
        self.cli("delivery", "feature", "one", "claimed", "--confirmed", "--evidence", "Idle", reject=True)
        self.cli("delivery", "feature", "one", "uncertain", "--evidence", "Lost session")
        retry = ("delivery", "feature", "one", "claimed", "--evidence", "Confirmed not queued or started")
        self.cli(*retry, reject=True)
        self.cli(*retry, "--confirmed")
        self.cli("dispatch", "feature", "one")
        self.assertIn("exhausted", self.cli(*retry, "--confirmed", reject=True))
        self.assertEqual(self.cli("progress")["active"]["one"]["dispatches"], 2)
        self.cli("delivery", "feature", "one", "stopped", "--evidence", "Unverified", reject=True)
        self.cli("delivery", "feature", "one", "stopped", "--confirmed", "--evidence", "Session ended")
        self.cli("release", "feature", "one")
        retired = self.cli("retire", "feature", "--confirmed")["summary"]
        self.assertEqual(retired["outcome"], "retired")
        self.assertEqual(retired["changes"], {"one": "Session ended"})
        self.assertEqual(retired["accepted"], {})

    def test_disabling_recovery_forgets_notes_but_not_obligations_or_delivery(self):
        self.begin()
        self.approve(ONE, TWO, dict(THREE, objective="Private plan"))
        self.cli("claim", "feature", data=[ONE, TWO])
        self.handoff("one")
        self.cli("dispatch", "feature", "two")
        self.cli("delivery", "feature", "two", "blocked", "--evidence", "Private blocker")
        self.cli("checkpoint", "feature", data="Private checkpoint")
        self.cli("set", "recovery", "off")
        self.cli("approve", "feature", data=[THREE], reject=True)
        self.cli("dispatch", "feature", "two", reject=True)
        self.cli("delivery", "feature", "two", "reported", "--evidence", "Private evidence",
                 "--result", "Private result")
        self.cli("release", "feature", "two", "--done")
        path = self.local / "state.json"
        self.assertNotRegex(path.read_text(), "Private|Delivered one|Inspected owner output|first-session")
        self.cli("finish", "feature", reject=True)
        self.cli("set", "recovery", "on")
        progress = self.cli("progress")
        self.assertEqual(progress["unplanned"], ["three"])
        self.assertEqual(progress["accepted"], {"one": None, "two": None})
        self.complete(THREE)
        self.assertEqual(self.cli("finish", "feature")["summary"]["outcome"], "completed")

    def test_corruption_cannot_turn_an_interrupted_send_into_an_accepted_task(self):
        self.begin()
        self.approve(ONE)
        self.cli("claim", "feature", data=[ONE])
        self.cli("dispatch", "feature", "one")
        path = self.local / "state.json"
        state = json.loads(path.read_text())
        for patch in ({"delivery": {}}, {"delivery": {"one": {"stage": "reported", "dispatches": 1}}},
                      {"plan": {"one": dict(state["plan"]["one"], needs=["one"])}}):
            content = json.dumps(state | patch)
            path.write_text(content)
            self.assertFalse(self.cli("diagnose")["state_valid"])
            self.cli("release", "feature", "one", "--done", reject=True)
            self.assertEqual(path.read_text(), content)


class FindingTests(GateCase):
    issue = dict(id="currency", owner="one", blocking=True, summary="Missing currency label")

    def test_only_failed_corrections_count_and_only_originating_gate_resolves(self):
        candidate = self.prepare()
        qa, audit = self.gate("verify", candidate), self.gate("audit", candidate)
        self.assign_gates(qa, audit)
        self.report(qa, "QA: FAIL", reject=True)
        self.report(qa, "QA: FAIL", findings=[dict(self.issue, owner="unknown")], reject=True)
        self.report(qa, "QA: FAIL", findings=[self.issue])
        self.report(audit, "Review: PASS", resolves={"currency": "Not QA"}, reject=True)
        self.report(audit, "Review: PASS")
        qa = self.gate("verify", candidate, 2)
        self.assign_gates(qa)
        self.report(qa, "QA: PASS", reject=True)
        self.report(qa, "QA: FAIL", findings=[self.issue])
        self.assertEqual(self.cli("progress")["findings"]["currency"]["failed_corrections"], 0)
        for i in (1, 2):
            fix = dict(TASK, id=f"fix-{i}", fixes=["currency"])
            self.complete(fix)
            self.file.write_text(f"Proposed fix {i}")
            candidate = self.freeze()
            qa = self.gate("verify", candidate, i + 2)
            self.assign_gates(qa)
            self.report(qa, "QA: FAIL", findings=[self.issue])
            progress = self.cli("progress")
            self.assertEqual(progress["findings"]["currency"]["failed_corrections"], i)
            self.assertEqual(progress["findings"]["currency"]["correction"], fix["id"])
            self.assertEqual(progress["gates"]["review"]["status"], "stale")
            self.cli("finish", "feature", reject=True)
        self.assertEqual(progress["escalate"], ["currency"])
        self.assertEqual(progress["next"], "escalate")
        fix = dict(TASK, id="final", fixes=["currency"])
        self.approve(fix)
        self.assertIn("escalate", self.cli("claim", "feature", data=[fix], reject=True))
        self.cli("claim", "feature", "--confirmed", data=[fix])
        self.handoff("final")
        self.file.write_text("EUR")
        candidate = self.freeze()
        audit, qa = self.gate("audit", candidate, 2), self.gate("verify", candidate, 5)
        self.assign_gates(audit, qa)
        self.report(qa, "QA: PASS", resolves={"currency": " "}, reject=True)
        self.report(qa, "QA: PASS", resolves={"currency": "EUR label verified"})
        self.report(audit, "Review: PASS")
        summary = self.cli("finish", "feature")["summary"]
        self.assertEqual(summary["candidate"], candidate)
        self.assertEqual(summary["gates"]["qa"]["attempt"], 5)
        self.assertEqual(summary["findings"]["currency"]["resolution"], "EUR label verified")
        self.assertEqual(summary["metrics"]["corrections"], 3)
        self.assertEqual(summary["metrics"]["correction_rate"], 0.75)
        self.assertEqual(summary["escalate"], [])
        self.assertEqual(summary["open_issues"], [])

    def test_drift_before_prompt_requires_reconciliation_not_dispatch(self):
        candidate = self.prepare()
        review = self.gate("audit", candidate)
        self.cli("claim", "feature", data=[review])
        self.report(review, "Review: PASS", reject=True)
        self.file.write_text("new contents")
        progress = self.cli("progress")
        self.assertEqual(progress["next"], "reconcile")
        self.assertTrue(progress["stalled"])
        self.assertIn("drift", self.cli("dispatch", "feature", review["id"], reject=True))
        self.file.write_text("ready")
        self.assertTrue(self.cli("progress")["drifted"])
        self.cli("release", "feature", review["id"])
        self.assertEqual(self.cli("progress")["next"], "freeze")

    def test_gate_blockers_and_drift_are_not_reported_as_passes(self):
        candidate = self.prepare()
        qa, review = self.gate("verify", candidate), self.gate("audit", candidate)
        self.assign_gates(review, qa)
        self.report(review, "Review: PASS")
        self.report(qa, "QA: BLOCKED", evidence="Cannot open local fixture")
        progress = self.cli("progress")
        self.assertEqual(progress["blockers"], {qa["id"]: "blocked"})
        self.assertTrue(progress["stalled"])
        self.assertEqual(progress["gates"]["review"]["status"], "passed")
        path = self.local / "state.json"
        before = path.read_bytes()
        self.file.write_text("unreviewed")
        drifted = self.cli("progress")
        self.assertTrue(drifted["drifted"])
        self.assertEqual(drifted["gates"]["review"]["status"], "stale")
        self.assertEqual(path.read_bytes(), before)
        self.cli("finish", "feature", reject=True)

    def test_recovery_off_cannot_erase_an_open_gate_obligation(self):
        candidate = self.prepare()
        audit = self.gate("audit", candidate)
        self.assign_gates(audit)
        self.report(audit, "Review: CHANGES_REQUESTED", findings=[self.issue])
        self.cli("set", "recovery", "off")
        self.assertNotIn(self.issue["summary"], (self.local / "state.json").read_text())
        retry = self.gate("audit", candidate, 2)
        self.assign_gates(retry)
        self.report(retry, "Review: PASS", reject=True)
        self.assertEqual(self.cli("progress")["open_issues"], ["currency"])
        self.cli("finish", "feature", reject=True)
