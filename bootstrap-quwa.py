"""Restore missing QUWA launcher and verify role policies and standards cards."""

from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "skills/orc/scripts"))
from project import ASSETS, CONFIG, _destination, _publish, load_profile, role_guides, standards_path
from storage import workspace_lock


def bootstrap():
    root = HERE.parent
    if HERE.name != "orchestrator":
        raise ValueError("place this checkout at ROOT/orchestrator first")
    with workspace_lock(root):
        for repo in ("frontend", "backend"):
            if not _destination(root, f"{repo}/AGENTS.md").is_file():
                raise ValueError(f"missing sibling checkout: {repo}")
        profile = load_profile(root)
        policies = root / CONFIG / "roles"
        for spec in profile["roles"].values():
            if (root / spec["cwd"]).is_relative_to(policies):
                directory = standards_path(root, spec).parent
                if len(role_guides(root, directory)) != 2:
                    raise ValueError(f"missing role policy: {directory / 'RULES.md'}")

        target = _destination(root, "setup.sh")
        data = _destination(root, (ASSETS / "setup.sh").relative_to(root)).read_bytes()
        if target.exists():
            if not target.is_file() or target.read_bytes() != data:
                raise ValueError(f"conflicting local file: {target}")
            if not target.stat().st_mode & 0o100:
                raise ValueError(f"existing launcher is not executable: {target}")
            print("QUWA launcher and role policies already match")
        else:
            _publish(target, data, 0o755)
            print(f"Created: {target}")


if __name__ == "__main__":
    try:
        bootstrap()
    except (OSError, RuntimeError, ValueError) as error:
        raise SystemExit(f"bootstrap-quwa: {error}") from None
