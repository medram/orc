"""Restore missing QUWA launcher and verify role policies and standards cards."""

from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "skills/orc/scripts"))
from project import ASSETS, CONFIG, STANDARDS, _destination, _publish


def bootstrap():
    root = HERE.parent
    if HERE.name != "orchestrator":
        raise ValueError("place this checkout at ROOT/orchestrator first")
    for repo in ("frontend", "backend"):
        if not _destination(root, f"{repo}/AGENTS.md").is_file():
            raise ValueError(f"missing sibling checkout: {repo}")
    for role in ("frontend", "backend", "reviewer", "qa"):
        card = _destination(root, STANDARDS / f"{role}.md")
        if not card.is_file():
            raise ValueError(f"missing standards card: {card}")

    for role in ("reviewer", "qa"):
        for guide in ("AGENTS.md", "RULES.md"):
            policy = _destination(root, Path(CONFIG) / "roles" / role / guide)
            if not policy.is_file():
                raise ValueError(f"missing role policy: {policy}")

    files = {Path("setup.sh"): (ASSETS / "setup.sh", 0o755)}

    # Check the complete set before publishing even one file. Never merge policies.
    missing = []
    for path, (source, mode) in files.items():
        target = _destination(root, path)
        data = _destination(root, source.relative_to(root)).read_bytes()
        if target.exists():
            if not target.is_file() or target.read_bytes() != data:
                raise ValueError(f"conflicting local file: {target}")
            if mode == 0o755 and not target.stat().st_mode & 0o100:
                raise ValueError(f"existing launcher is not executable: {target}")
        else:
            missing.append((target, data, mode))
    for target, data, mode in missing:
        target.parent.mkdir(exist_ok=True)
        _publish(target, data, mode)
        print(f"Created: {target}")
    if not missing:
        print("QUWA launcher and role policies already match")


if __name__ == "__main__":
    try:
        bootstrap()
    except (OSError, RuntimeError, ValueError) as error:
        raise SystemExit(f"bootstrap-quwa: {error}") from None
