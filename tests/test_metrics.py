import json
import os
import sqlite3

from test_state import StateCase, TASK
import metrics


class MetricsTests(StateCase):
    def test_effective_contacts_only_change_on_routing_changes(self):
        roster = self.begin()
        task = dict(TASK, writes=[], session="same-conversation")
        second = dict(task, id="two", needs=["one"])
        with roster.open() as original:
            self.approve(task, second)
            self.cli("claim", "feature", data=[task])
            self.cli("checkpoint", "feature", data="waiting")
            self.handoff("one")
            self.cli("resume", "feature", "--lead", "lead", "--confirmed")
            self.assertTrue(os.path.samefile(roster, original.fileno()))
            self.cli("set", "peers", "on")
            self.assertFalse(os.path.samefile(roster, original.fileno()))
        with roster.open() as enabled:
            self.cli("claim", "feature", data=[second])
            self.assertFalse(os.path.samefile(roster, enabled.fileno()))
        with roster.open() as assigned:
            self.cli("set", "peers", "on")
            self.cli("checkpoint", "feature", data="same contacts")
            self.cli("dispatch", "feature", "two")
            self.cli("delivery", "feature", "two", "reported", "--result", "Checked labels", "--evidence", "Tests passed")
            self.assertTrue(os.path.samefile(roster, assigned.fileno()))
            self.cli("release", "feature", "two", "--done", "--route", "lead")
            self.assertFalse(os.path.samefile(roster, assigned.fileno()))
        self.assertEqual(json.loads(roster.read_text())["members"], [])
        result = self.cli("finish", "feature")["summary"]["metrics"]
        self.assertEqual(result["reuse_rate"], 0.5)
        self.assertEqual(result["routes"], {"lead": 1})
        self.assertGreater(result["worker_ms"], 0)
        self.assertGreaterEqual(result["elapsed_ms"], result["worker_ms"])
        self.assertIsNone(result["tokens"])
        self.assertNotIn("timing", self.cli("status"))

    def test_direct_and_unavailable_routes_recorded_in_metrics(self):
        self.begin()
        one = dict(TASK, writes=[], session="s-one")
        two = dict(one, id="two", name="writer-b", pane="pane-2", session="s-two")
        self.approve(one, two)
        self.cli("claim", "feature", data=[one, two])
        for task, route in ((one, "direct"), (two, "unavailable")):
            self.cli("dispatch", "feature", task["id"])
            self.cli("delivery", "feature", task["id"], "reported", "--result", "Done", "--evidence", "Checked")
            self.cli("release", "feature", task["id"], "--done", "--route", route)
        result = self.cli("finish", "feature")["summary"]["metrics"]
        self.assertEqual(result["routes"], {"direct": 1, "unavailable": 1})

    def test_exact_omp_message_attribution_and_unknown_coverage(self):
        db = self.root / "stats.db"
        spans = [dict(start=10, end=20, session="/stats/a.jsonl"), dict(start=20, end=35, session="/stats/a.jsonl"),
                 dict(start=10, end=20, session="unknown")]
        self.assertIsNone(metrics.token_usage(spans, db))
        self.assertFalse(db.exists())
        with sqlite3.connect(db) as connection:
            connection.execute("CREATE TABLE messages(session_file,timestamp,total_tokens,input_tokens,output_tokens,cache_read_tokens,cache_write_tokens)")
            connection.executemany("INSERT INTO messages VALUES (?,?,?,?,?,?,?)", [
                ("/stats/a.jsonl", 9, 999, 0, 0, 0, 0), ("/stats/a.jsonl", 10, 40, 10, 5, 20, 5),
                ("/stats/a.jsonl", 20, 17, 10, 7, 0, 0), ("/stats/a.jsonl", 35, 888, 0, 0, 0, 0),
                ("/stats/b.jsonl", 15, 777, 0, 0, 0, 0)])
        self.assertEqual(metrics.token_usage(spans, db), dict(requests=2, total=57, input=20, output=12,
                         cache_read=20, cache_write=5, indexed_assignments=2, assignments=3))
        with connection:
            connection.execute("DROP TABLE messages")
        connection.close()
        self.assertIsNone(metrics.token_usage(spans, db))

    def test_recovery_disabled_erases_metrics_and_reenable_marks_partial_coverage(self):
        self.begin()
        task = dict(TASK, writes=[], session="private-session")
        self.complete(task)
        self.cli("set", "recovery", "off")
        self.assertNotIn("private-session", (self.local / "state.json").read_text())
        self.assertIsNone(self.cli("progress")["metrics"])
        self.cli("set", "recovery", "on")
        result = self.cli("finish", "feature")["summary"]["metrics"]
        self.assertTrue(result["partial"])
        self.assertIsNone(result["reuse_rate"])
        self.assertIsNone(result["correction_rate"])
