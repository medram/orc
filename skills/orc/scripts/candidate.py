"""Content identity for a scoped, uncommitted delivery across Git repositories."""

from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess

from project import CONFIG, within


def digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode()).hexdigest()


def _git(repo, *args):
    # Do not let inherited index/worktree overrides redirect the snapshot.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    result = subprocess.run(
        ["git", "--no-optional-locks", "--literal-pathspecs", "-C", repo, *args],
        env=env, capture_output=True,
    )
    if result.returncode:
        raise ValueError(f"cannot read Git {args[0]} for {repo}: {os.fsdecode(result.stderr).strip()}")
    return result.stdout


def _fingerprint(path):
    if path.parent.resolve() != path.parent:
        raise ValueError(f"redirected candidate path: {path}")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None  # Deletion relative to the index.
    if stat.S_ISLNK(info.st_mode):
        return ["link", sha256(os.readlink(os.fsencode(path))).hexdigest()]
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"expected a regular candidate file: {path}")
    h = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(128 * 1024), b""):
            h.update(chunk)
    return [info.st_mode & 0o111, h.hexdigest()]


def _snapshot(root, name, paths):
    repo = within(root, name)
    if repo != root / name or not repo.is_dir():
        raise ValueError(f"invalid repository: {name}")
    top = os.fsdecode(_git(repo, "rev-parse", "--show-toplevel").rstrip(b"\n"))
    if Path(top) != repo:
        raise ValueError(f"not a repository root: {name}")
    head = _git(repo, "rev-parse", "--verify", "HEAD").decode().strip()
    specs = []
    for relative in paths:
        path = within(root, relative, task=True)
        local = root / CONFIG / "local"
        if (
            path.relative_to(root).as_posix() != relative
            or not path.is_relative_to(repo)
            or path.is_relative_to(local) or local.is_relative_to(path)
            or ".git" in path.parts
        ):
            raise ValueError(f"invalid candidate scope for {name}: {relative}")
        specs.append(path.relative_to(repo).as_posix())

    # HEAD → index captures staged changes (including deletions). Index →
    # exact file bytes captures unstaged changes even when Git's stat cache lies.
    index = _git(repo, "ls-files", "--stage", "-z", "--", *specs)
    worktree = {}
    for row in index.split(b"\0")[:-1]:
        metadata, filename = row.split(b"\t", 1)
        if not metadata.endswith(b" 0"):
            raise ValueError(f"unmerged candidate: {name}")
        file = os.fsdecode(filename)
        worktree[file] = _fingerprint(repo / file)
    others = _git(repo, "ls-files", "--others", "--exclude-standard", "-z", "--", *specs)
    untracked = {}
    for filename in others.split(b"\0")[:-1]:
        file = os.fsdecode(filename)
        value = _fingerprint(repo / file)
        if value is None:
            raise ValueError(f"candidate changed during capture: {file}")
        untracked[file] = value
    # Do not silently accept a misspelling, ignored file or nested repository.
    known = worktree.keys() | untracked.keys()
    for spec in specs:
        if spec not in known and not any(Path(f).is_relative_to(spec) for f in known):
            if not _git(repo, "ls-tree", "-r", "--name-only", "-z", head, "--", spec):
                raise ValueError(f"no versioned or included files in {name}: {spec}")
    return dict(head=head, staged=sha256(index).hexdigest(), unstaged=digest(worktree),
                untracked=untracked)


def capture(root, contract, scope, writes):
    """Scope maps repository roots to explicit ROOT-relative files or subtrees."""
    if not isinstance(scope, dict) or not scope:
        raise ValueError("expected a nonempty repository scope")
    canonical, repositories = {}, {}
    covered = []
    for name, paths in sorted(scope.items()):
        if (not isinstance(paths, list) or not paths
                or not all(isinstance(path, str) for path in paths)
                or not isinstance(name, str) or Path(name).as_posix() != name):
            raise ValueError("expected repository names and nonempty path lists")
        canonical[name] = sorted(set(paths))
        repositories[name] = _snapshot(root, name, canonical[name])
        covered.extend(canonical[name])
    for write in writes:
        if not any(Path(write).is_relative_to(path) for path in covered):
            raise ValueError(f"candidate does not cover claimed write: {write}")
    manifest = dict(contract=digest(contract), scope=canonical, repositories=repositories)
    return dict(id=digest(manifest), **manifest)


class Drift(ValueError):
    """A previously frozen delivery can no longer be verified."""


def verify(root, state):
    manifest = state.get("manifest")
    if not manifest:
        raise ValueError("freeze a candidate first")
    if state["drifted"]:
        raise ValueError("candidate invalidated; release gates and freeze again")
    try:
        current = capture(root, state["contract"], manifest["scope"], state["writes"])
    except (OSError, ValueError, RuntimeError) as exc:
        raise Drift(f"candidate unavailable; freeze again: {exc}") from exc
    if current != manifest:
        raise Drift("candidate drift; release gates, freeze again and repeat checks")
    return manifest["id"]
