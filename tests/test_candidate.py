import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/orc/scripts"))
from candidate import capture


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    subprocess.run(
        ["git", "-c", "user.name=Orc fixture", "-c", "user.email=fixture@example.invalid",
         "-C", repo, *args], env=env, check=True, capture_output=True,
    )


def fixture_repo(repo):
    # A real, disposable Git history, never a product repository or worktree.
    git(repo, "init", "-q")
    (repo / "base").write_text("first\n")
    git(repo, "add", "base")
    git(repo, "commit", "-qm", "fixture base")


class CandidateTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="workspace with spaces ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.app = self.root / "app"
        self.app.mkdir()
        fixture_repo(self.app)
        self.scope = {"app": ["app/base"]}

    def snapshot(self, scope=None, revision="v1"):
        return capture(self.root, {"revision": revision}, scope or self.scope, ["app/base"])

    def test_staged_unstaged_and_head_are_separate_inputs(self):
        base = self.app / "base"
        first = self.snapshot()
        base.write_text("other\n")
        dirty = self.snapshot()
        self.assertNotEqual(first["id"], dirty["id"])
        git(self.app, "add", "base")
        staged = self.snapshot()
        self.assertNotEqual(dirty["id"], staged["id"])
        self.assertEqual(dirty["repositories"]["app"]["head"], staged["repositories"]["app"]["head"])
        base.write_text("first\n")
        self.assertNotEqual(first["id"], self.snapshot()["id"])
        git(self.app, "commit", "-qm", "new HEAD")
        self.assertNotEqual(staged["repositories"]["app"]["head"], self.snapshot()["repositories"]["app"]["head"])
        base.unlink()
        deleted = self.snapshot()
        git(self.app, "add", "-u")
        self.assertNotEqual(deleted["id"], self.snapshot()["id"])

    def test_literal_multi_repo_scope_is_deterministic_and_excludes_unrelated_changes(self):
        api = self.root / "api"
        api.mkdir()
        fixture_repo(api)
        route = self.app / "[id]"
        route.mkdir()
        file = route / "page.tsx"
        file.write_bytes(b"\0a")
        scope = {"app": ["app/[id]", "app/base"], "api": ["api/base"]}
        first = self.snapshot(scope)
        self.assertIn("[id]/page.tsx", first["repositories"]["app"]["untracked"])
        (self.app / "i").mkdir()
        (self.app / "i/page.tsx").write_text("unrelated")
        reordered = {"api": ["api/base"], "app": ["app/base", "app/[id]"]}
        self.assertEqual(first, self.snapshot(reordered))
        self.assertNotEqual(first["id"], self.snapshot(scope, "v2")["id"])
        file.write_bytes(b"\0b")
        self.assertNotEqual(first["id"], self.snapshot(scope)["id"])
        file.write_bytes(b"\0a")
        (api / "base").write_text("different")
        self.assertNotEqual(first["id"], self.snapshot(scope)["id"])

    def test_rejects_empty_escaped_ignored_and_incomplete_scope(self):
        (self.app / ".gitignore").write_text("hidden\n")
        (self.app / "hidden").write_text("ignored")
        (self.app / "folder").mkdir()
        (self.app / "external").symlink_to(self.root.parent)
        for scope in ({"app": []}, {"app": ["app/hidden"]}, {"app": ["app/external"]},
                      {"app": ["../x"]}, {"app": ["app/*"]}, {"app": ["app/.gitignore"]},
                      {"app/folder": ["app/folder"]}, {"app": ["app/base", "app/unknown"]}):
            with self.subTest(scope=scope), self.assertRaises(ValueError):
                self.snapshot(scope)
