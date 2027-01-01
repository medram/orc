import json
import stat
import subprocess

from test_state import StateCase, TASK


class HistoryTests(StateCase):
    def setUp(self):
        super().setUp()
        self.env["HOME"] = str(self.root)
        self.archive = self.local / "history.json"

    def history(self, command, data=None, *, reject=False):
        result = subprocess.run(
            self.command(command, script="history"), input=json.dumps(data),
            text=True, capture_output=True, env=self.env,
        )
        if reject:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def finish_run(self):
        self.begin()
        self.complete(dict(TASK, writes=[], session="private-worker-session"))
        self.cli("checkpoint", "feature", data="private checkpoint")
        return self.cli("finish", "feature")

    def test_finish_does_not_save_until_explicit_opt_in(self):
        self.assertEqual(self.history("list"), [])
        self.assertFalse(self.local.exists())
        receipt = self.finish_run()
        self.assertEqual(self.history("list"), [])
        self.assertFalse(self.archive.exists())

        saved = self.history("save", receipt)
        self.assertEqual(saved["run"], receipt["summary"]["run"])
        self.assertEqual(saved["metrics"], {k: v for k, v in receipt["summary"]["metrics"].items() if k != "routes"})
        self.assertIsNone(saved["metrics"]["tokens"])
        self.assertEqual(set(saved), {"run", "saved_at_ms", "metrics"})
        self.assertEqual(json.loads(self.archive.read_text()), [saved])
        self.assertEqual(stat.S_IMODE(self.archive.stat().st_mode), 0o600)
        self.assertEqual(self.cli("progress"), {"feature": None, "outcome": "idle"})
        self.assertTrue(self.cli("diagnose")["healthy"])

    def test_retains_latest_distinct_saves_with_token_coverage(self):
        receipt = self.finish_run()
        summary = receipt["summary"]
        tokens = dict(requests=2, total=57, input=20, output=12, cache_read=20, cache_write=5,
                      indexed_assignments=1, assignments=1)
        summary["metrics"].update(partial=True, tokens=dict(tokens, session="private-session"))
        for number in range(51):
            summary["run"] = f"{number:032x}"
            self.history("save", receipt)
        rows = self.history("list")
        self.assertEqual([row["run"] for row in rows], [f"{n:032x}" for n in range(50, 0, -1)])
        self.assertEqual(rows[-1]["metrics"]["tokens"], tokens)
        self.assertTrue(rows[-1]["metrics"]["partial"])
        summary["run"] = rows[-1]["run"]
        self.assertEqual(self.history("save", receipt), rows[-1])
        self.assertEqual(self.history("list"), rows)
        self.assertEqual(json.loads(self.archive.read_text()), rows)

    def test_progress_retirement_and_unmeasured_runs_are_not_saved(self):
        self.begin()
        self.complete()
        self.assertIn("expected successful state finish output", self.history("save", self.cli("progress"), reject=True))
        self.cli("set", "recovery", "off")
        receipt = self.cli("finish", "feature")
        self.assertIn("finish summary has no metrics", self.history("save", receipt, reject=True))
        self.begin()
        receipt = self.cli("retire", "feature", "--confirmed")
        self.assertIn("expected successful state finish output", self.history("save", receipt, reject=True))
        self.assertFalse(self.archive.exists())

    def test_symlink_does_not_redirect_history_reads_or_writes(self):
        receipt = self.finish_run()
        unrelated = self.root / "unrelated.json"
        unrelated.write_text("[]")
        unrelated.chmod(0o600)
        self.archive.symlink_to(unrelated)
        self.assertIn("unsafe private path", self.history("list", reject=True))
        self.assertIn("unsafe private path", self.history("save", receipt, reject=True))
        self.assertTrue(self.archive.is_symlink())
        self.assertEqual(unrelated.read_text(), "[]")
