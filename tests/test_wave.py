import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills" / "orc" / "scripts")
)
from wave import require_passes, select_wave


def task(key, role="app", **fields):
    return {"id": key, "role": role, **fields}


class WaveTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for directory in ("app", "shared", "private"):
            (self.root / directory).mkdir()
        self.profile = {
            "max_workers": 3,
            "roles": {
                "app": dict(
                    template="implementer", cwd="app", extra_dirs=["shared"], write=True
                ),
                "audit": dict(template="reviewer", cwd=".", extra_dirs=[], write=False),
                "check": dict(template="qa", cwd=".", extra_dirs=[], write=False),
                "reader": dict(
                    template="specialist", cwd="app", extra_dirs=[], write=False
                ),
            },
            "gates": {"review": "audit", "qa": "check"},
        }

    def plan(self, *pending, active=(), done=()):
        return select_wave(
            self.root, self.profile, list(active), list(done), list(pending)
        )

    def test_priority_refills_slots_without_reserving_blocked_work(self):
        active = task("live", writes=["app/live"], resources=["port:1"])
        blocked = task("busy", resources=["port:1", "port:2"])
        first = task("first", writes=["app/a"], resources=["port:2"])
        second = task("second", writes=["app/ab"])
        plan = self.plan(
            blocked,
            first,
            task("collision", resources=["port:2"]),
            second,
            task("overflow"),
            active=[active],
        )
        self.assertEqual(plan["ready"], [first, second])
        self.assertEqual(set(plan["waiting"]), {"busy", "collision", "overflow"})

    def test_only_explicit_completion_satisfies_dependency(self):
        parent = task("parent")
        child = task("child", needs=["parent"])
        self.assertEqual(self.plan(parent, child)["ready"], [parent])
        self.assertIn("child", self.plan(child, active=[parent])["waiting"])
        self.assertEqual(self.plan(child, done=["parent"])["ready"], [child])

    def test_rejects_invalid_or_reused_ids(self):
        for key in ("", "two words", "../a", "running", "finished", "queued"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.plan(
                    task("queued"),
                    task(key),
                    active=[task("running")],
                    done=["finished"],
                )

    def test_canonical_subtree_conflicts_in_both_directions(self):
        (self.root / "alias").symlink_to(self.root / "app")
        live = task("live", writes=["app/src/file"])
        shared = task("shared", writes=["shared/package"])
        plan = self.plan(
            task("same", writes=["alias/src/file"]),
            task("parent", writes=["app/unused/../src"]),
            shared,
            task("child", writes=["shared/package/file"]),
            active=[live],
        )
        self.assertEqual(plan["ready"], [shared])
        self.assertEqual(set(plan["waiting"]), {"same", "parent", "child"})

    def test_rejects_unsafe_or_unauthorized_claims(self):
        (self.root / "app/link").symlink_to(self.root / "private")
        for path in (
            "app/link/file",
            "app/../private",
            "../outside",
            "/app",
            "app/*",
            "app/?",
            "app/[a]",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.plan(task("write", writes=[path], extra_dirs=["private"]))
        for role in ("unknown", "reader", "audit", "check"):
            with self.subTest(role=role), self.assertRaises(ValueError):
                self.plan(task("write", role, writes=["app/file"], candidate="v1"))

    def test_temporary_scope_survives_redaction_without_registration(self):
        worker = task(
            "temp",
            "specialist-css",
            cwd="app",
            purpose="Style forms",
            extra_dirs=["shared"],
            writes=["shared/style", "app/form"],
        )
        self.assertEqual(self.plan(worker)["ready"], [worker])
        self.assertNotIn(worker["role"], self.profile["roles"])
        for fields in (
            {"cwd": ""},
            {"purpose": " "},
            {"extra_dirs": []},
            {"writes": ["private"]},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.plan(worker | fields)
        del worker["purpose"]
        self.assertIn(
            "edit",
            self.plan(task("edit", writes=["app/form"]), active=[worker])["waiting"],
        )

    def test_gates_share_a_frozen_candidate_not_a_writer(self):
        review = task("review", "audit", candidate="v1")
        qa = task("qa", "check", candidate="v1")
        other = task("other", "check", candidate="v2")
        writer = task("edit", writes=["app/a"])
        self.assertEqual(self.plan(review, writer, other, qa)["ready"], [review, qa])
        self.assertEqual(self.plan(writer, other, qa, active=[review])["ready"], [qa])
        self.assertEqual(self.plan(review, qa, active=[writer])["ready"], [])
        self.assertEqual(self.plan(writer, qa)["ready"], [writer])
        with self.assertRaises(ValueError):
            self.plan(review | {"candidate": " "})

    def test_each_applicable_gate_needs_its_own_exact_current_pass(self):
        reports = {
            "review": dict(
                role="audit",
                candidate="v1",
                verdict="Review: PASS",
                evidence="Reviewed diff",
            ),
            "qa": dict(
                role="check",
                candidate="v1",
                verdict="QA: PASS",
                evidence="Replayed checkout",
            ),
        }
        result = dict(
            implementation=True, behavior=True, candidate="v1", reports=reports
        )
        require_passes(self.profile, result)
        for gate, flag in [("review", "implementation"), ("qa", "behavior")]:
            remaining = {k: v for k, v in reports.items() if k != gate}
            partial = result | {"reports": remaining}
            with self.assertRaises(ValueError):
                require_passes(self.profile, partial)
            require_passes(self.profile, partial | {flag: False})
            for change in (
                {"role": "app"},
                {"candidate": "old"},
                {"verdict": "PASS"},
                {"verdict": "FAIL"},
                {"evidence": "  "},
                {"evidence": True},
            ):
                invalid = remaining | {gate: reports[gate] | change}
                with (
                    self.subTest(gate=gate, change=change),
                    self.assertRaises(ValueError),
                ):
                    require_passes(self.profile, result | {"reports": invalid})

    def test_even_without_gate_roles_both_classifications_are_required(self):
        self.profile["gates"] = {}
        require_passes(self.profile, {"implementation": True, "behavior": True})
        for result in (
            {"implementation": False},
            {"behavior": False},
            {"implementation": 0, "behavior": False},
            {"implementation": True, "behavior": "false"},
        ):
            with self.subTest(result=result), self.assertRaises(ValueError):
                require_passes(self.profile, result)
