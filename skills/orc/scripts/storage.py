"""Lock the stable workspace inode for both configuration and feature operations."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import tempfile


@contextmanager
def workspace_lock(root):
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def private(path, directory=False):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not kind(info.st_mode)
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600)
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError(f"unsafe private path or permissions: {path}")


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def read_private(path):
    private(path)
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


def atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def load_state(root):
    """Read without creating files, including when called by diagnose or setup."""
    local = root / "orchestrator/.orc/local"
    if local.resolve() != local:
        raise ValueError("unsafe private directory")
    state = dict(preferences=dict(peers=False, recovery=True), feature=None)
    if local.exists():
        private(local, directory=True)
        path = local / "state.json"
        if path.exists() or path.is_symlink():
            state = read_private(path)
        elif any(local.iterdir()):
            raise ValueError("state.json missing in nonempty private directory")
    if not isinstance(state, dict) or "feature" not in state:
        raise ValueError("cannot determine active feature")
    prefs = state.get("preferences")
    if (not isinstance(prefs, dict) or prefs.keys() != {"peers", "recovery"}
            or not all(type(flag) is bool for flag in prefs.values())):
        raise ValueError("invalid private preferences")
    if state["feature"] is None and state.keys() != {"feature", "preferences"}:
        raise ValueError("unexpected data in idle state")
    return local, state


def orphan_runs(local, state):
    if not local.exists():
        return []
    return sorted(p.name for p in local.iterdir()
                  if re.fullmatch("[a-f0-9]{32}", p.name) and p.name != state.get("run"))


def require_idle(root):
    local, state = load_state(root)
    if state["feature"] is not None:
        raise ValueError("cannot change project configuration during an active feature")
    if orphan_runs(local, state):
        raise ValueError("incomplete run cleanup; use state diagnose")
