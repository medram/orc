import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills" / "orc" / "scripts")
)
from project import CONFIG, KNOWLEDGE
from wave import select_wave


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

    def test_readonly_preflight_waves_and_capacity(self):
        preflight = task("preflight", writes=[])
        neighbor = task("neighbor", writes=["shared/pkg"])
        plan = self.plan(preflight, neighbor)
        self.assertEqual(plan["ready"], [preflight, neighbor])
        self.assertEqual(plan["waiting"], {})

        # Claimed preflight consumes a worker slot without reserving write paths.
        busy = task("busy", writes=["app/a"])
        self.profile["max_workers"] = 2
        plan = self.plan(task("next", writes=["app/b"]), active=[preflight, busy])
        self.assertEqual(plan["ready"], [])
        self.assertIn("Worker limit", plan["waiting"]["next"])
        self.assertEqual(
            self.plan(task("next", writes=["app/b"]), active=[preflight])["ready"][0][
                "id"
            ],
            "next",
        )

    def test_preflight_gates_execution_and_owner_writes_conflict(self):
        preflight = task("preflight")
        execution = task("exec", needs=["preflight"], writes=["app/src"])
        self.assertEqual(self.plan(preflight, execution)["ready"], [preflight])
        self.assertIn(
            "preflight", self.plan(execution, active=[preflight])["waiting"]["exec"]
        )
        plan = self.plan(
            execution,
            task("overlap", writes=["app/src/deep"]),
            done=["preflight"],
        )
        self.assertEqual(plan["ready"], [execution])
        self.assertEqual(plan["waiting"], {"overlap": "Overlapping write scope"})
        self.assertEqual(
            self.plan(
                execution,
                active=[task("live", writes=["app/src/file"])],
                done=["preflight"],
            )["waiting"],
            {"exec": "Overlapping write scope"},
        )

    def test_rejects_invalid_or_reused_ids(self):
        for key in ("", "two words", "../a", "running", "finished", "queued"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.plan(
                    task("queued"),
                    task(key),
                    active=[task("running")],
                    done=["finished"],
                )

    def test_accepts_absolute_paths_inside_root_and_rejects_outside(self):
        inside = str(self.root / "app" / "pkg")
        plan = self.plan(task("abs", writes=[inside]))
        self.assertEqual([t["id"] for t in plan["ready"]], ["abs"])
        with self.assertRaises(ValueError):
            self.plan(task("escape", writes=[str(self.root.parent / "outside")]))
        # Overlap detection still works when one claim is absolute and one relative.
        plan = self.plan(
            task("relative", writes=["app/pkg/sub"]),
            active=[task("running", writes=[inside])],
        )
        self.assertEqual(plan["ready"], [])
        self.assertEqual(plan["waiting"]["relative"], "Overlapping write scope")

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

    def test_dynamic_route_segments_are_literal_not_character_classes(self):
        paths = ["[id]", "[a]", "[...slug]", "[[...slug]]", "i", "d"]
        tasks = [task(str(i), writes=[f"app/{p}/page.tsx"]) for i, p in enumerate(paths)]
        self.profile["max_workers"] = len(tasks)
        self.assertEqual(self.plan(*tasks)["ready"], tasks)
        (self.root / "alias").symlink_to(self.root / "app")
        alias = task("alias", writes=["alias/[id]/page.tsx"])
        self.assertEqual(self.plan(alias, active=[tasks[0]])["ready"], [])

    def test_bad_claim_metadata_is_caught_at_plan_time(self):
        for fields in (
            {"name": "not a name"}, {"pane": "--current"}, {"pane": "bad pane"},
            {"purpose": "a" * 501}, {"session": "a" * 201}, {"session": " "},
            {"purpose": None}, {"session": "two\nlines"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.plan(task("invalid", **fields))
        boundary = task("ok", purpose="a" * 500, session="a" * 200)
        self.assertEqual(self.plan(boundary)["ready"], [boundary])

    def test_knowledge_is_not_write_scope_even_under_workspace_root(self):
        topic = KNOWLEDGE / "common"
        (self.root / topic).mkdir(parents=True)
        (self.root / "shared/alias").symlink_to(self.root / topic)
        self.profile["knowledge"] = {"common": {"when": "Useful", "roles": "all"}}
        with self.assertRaisesRegex(ValueError, "write outside app scope"):
            self.plan(task("outside", writes=[str(topic)]))
        self.profile["roles"]["app"]["cwd"] = "."
        permanent = task("permanent", writes=["shared/pkg"])
        temporary = task("temporary", "specialist-research", cwd=".", purpose="Research",
                         extra_dirs=["shared"], writes=["shared/other"])
        review = task("audit", "audit", candidate="one")
        self.assertEqual(self.plan(permanent, temporary, review)["ready"], [permanent, temporary])
        self.assertIn("stable candidate", self.plan(permanent, temporary, review)["waiting"]["audit"])
        for work in (permanent, temporary):
            for path in (".", "orchestrator", CONFIG, KNOWLEDGE, topic, topic / "file", "shared/alias/file"):
                illegal = {**work, "writes": [str(path)]}
                with self.subTest(role=work["role"], path=path):
                    with self.assertRaisesRegex(ValueError, "overlaps human-owned knowledge"):
                        self.plan(illegal)
                    with self.assertRaisesRegex(ValueError, "overlaps human-owned knowledge"):
                        self.plan(active=[illegal])

    def test_rejects_unsafe_or_unauthorized_claims(self):
        (self.root / "app/link").symlink_to(self.root / "private")
        for path in (
            "app/link/file",
            "app/../private",
            "../outside",
            "/app",
            "app/*",
            "app/?",
            "app/*/../file",
            "app/file[ab].py",
            "app/[!a]",
            "app/[id",
            "app/[id]/../../private",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.plan(task("write", writes=[path]))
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

    def test_custom_gate_roles_require_candidate_and_stay_independent(self):
        self.profile["roles"]["style"] = dict(
            template="specialist", cwd="app", extra_dirs=[], write=False
        )
        self.profile["gates"]["standards"] = "style"
        review = task("review", "audit", candidate="v1")
        style = task("style", "style", candidate="v1")
        qa = task("qa", "check", candidate="v1")
        writer = task("edit", writes=["app/a"])

        self.assertEqual(self.plan(review, style, qa, writer)["ready"], [review, style, qa])
        self.assertIn("stable candidate", self.plan(writer, style)["waiting"]["style"])
        self.assertIn("stable candidate", self.plan(style, writer)["waiting"]["edit"])
        self.assertIn("stable candidate", self.plan(style, active=[writer])["waiting"]["style"])
        self.assertIn(
            "Different gate candidate",
            self.plan(task("s2", "style", candidate="v2"), active=[style])["waiting"]["s2"],
        )
        for bad in (
            task("no-candidate", "style"),
            task("blank-candidate", "style", candidate=" "),
            task("writes", "style", candidate="v1", writes=["app/b"]),
        ):
            with self.subTest(task=bad), self.assertRaises(ValueError):
                self.plan(bad)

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

