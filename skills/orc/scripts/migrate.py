"""Preview or explicitly convert an idle Orc workspace to the YAML layout."""

import argparse
from contextlib import ExitStack
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import re
import stat
import sys
from tempfile import mkdtemp

from project import (
    ASSETS, CONFIG, KNOWLEDGE, _destination, _keys, _profile_paths, _publish,
    _read_yaml, _validate, _yaml_bytes, load_profile, role_guides, standards_path,
)
from storage import load_state, private, require_idle, unique_keys, workspace_lock


OLD_STANDARDS = CONFIG / "standards"
OLD_LAUNCHER = b'''#!/bin/sh
set -eu
root=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)
exec python3 "$HOME/.agents/skills/orc/scripts/launch.py" --root "$root" lead "$@"
'''
OLD_LEAD = {
    "AGENTS.md": "3c1627038f4a59f4f02eab7f797137d798cb501605c68a52831c2ad9435cb982",
    "RULES.md": "98d6417bd6871444f73445f916bae648e12784b478308f3eef4766afd40e0eb6",
}
STALE = re.compile(r"\bproject\.json\b|\.orc/standards\b|\bstandards/[^\s`)]*\.md\b")
File = tuple[bytes, int]


@dataclass
class Layout:
    originals: dict[Path, File] = field(default_factory=dict)
    outputs: dict[Path, File] = field(default_factory=dict)
    cards: dict[Path, Path] = field(default_factory=dict)
    old_directory_mode: int | None = None
    create_knowledge: bool = False


def _file(root, path, *, required=False):
    path = _destination(root, path.relative_to(root))
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        if not required:
            return None
    else:
        if stat.S_ISREG(mode):
            return path.read_bytes(), stat.S_IMODE(mode)
    raise ValueError(f"expected a regular file: {path}")


def _prepare(root, config, legacy, report):
    plan = Layout()
    old = plan.originals[legacy] = _file(root, legacy, required=True)
    try:
        data = json.loads(old[0].decode("utf-8"), object_pairs_hook=unique_keys)
        _keys(data, "legacy profile", "name", "max_workers", "roles", "gates")
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{legacy}: {exc}") from None
    _, state = load_state(root)
    preferences = {key: state["preferences"][key] for key in ("peers", "recovery")}
    report["preferences"] = preferences
    report["warnings"] = ["Idle peers and recovery settings become shareable in config.yaml."]
    profile = dict(name=data["name"], max_workers=data["max_workers"], preferences=preferences,
                   roles=data["roles"], gates=data["gates"], knowledge={})
    _validate(root, profile)

    def relative(path):
        return path.relative_to(root).as_posix()

    directory = _destination(root, OLD_STANDARDS)
    if directory.exists():
        if not directory.is_dir():
            raise ValueError(f"expected the legacy standards directory: {directory}")
        plan.old_directory_mode = stat.S_IMODE(directory.stat().st_mode)
        registered = {f"{role}.md" for role in profile["roles"]}
        leftovers = sorted(p.name for p in directory.iterdir() if p.name not in registered)
        if leftovers:
            raise ValueError(f"{directory}: unregistered standards entries: {', '.join(leftovers)}")

    guides = {root / "orchestrator" / name for name in OLD_LEAD}
    extras = set()
    for role, spec in profile["roles"].items():
        guides.update(role_guides(root, root / spec["cwd"]))
        extras.update(root / path / name for path in spec["extra_dirs"] for name in OLD_LEAD)
        source = directory / f"{role}.md"
        card = plan.originals[source] = _file(root, source, required=True)
        target = standards_path(root, spec)
        existing = _file(root, target)
        if existing is not None and existing[0] != card[0]:
            raise ValueError(f"conflicting standards card: {target} differs from {source}")
        if existing is None:
            plan.outputs[target] = card
        plan.cards[source] = target
        report["cards"].append(dict(role=role, source=relative(source), destination=relative(target),
                                    action="create" if existing is None else "reuse"))

    for path in sorted(guides | extras):
        guide = _file(root, path, required=path in guides)
        if guide is None:
            continue
        text, mode = guide
        if (path.parent == root / "orchestrator"
                and sha256(text).hexdigest() == OLD_LEAD[path.name]):
            plan.originals[path] = guide
            plan.outputs[path] = (ASSETS.joinpath(path.name).read_bytes(), mode)
            report["replace_guides"].append(relative(path))
        else:
            for line, value in enumerate(text.decode("utf-8", errors="replace").splitlines(), 1):
                if STALE.search(value):
                    report["guide_references"].append(dict(path=relative(path), line=line))

    launcher = root / "setup.sh"
    new = (ASSETS / "setup.sh").read_bytes()
    current = _file(root, launcher)
    if current is None:
        plan.outputs[launcher] = (new, 0o755)
        report["launcher"] = "create"
    else:
        content, mode = current
        if content not in (new, OLD_LAUNCHER):
            raise ValueError(f"custom launcher: {launcher}; reconcile before migration")
        if not mode & 0o100:
            raise ValueError(f"existing launcher is not executable: {launcher}")
        report["launcher"] = "reuse"
        if content == OLD_LAUNCHER:
            plan.originals[launcher] = current
            plan.outputs[launcher] = (new, mode)
            report["launcher"] = "replace"

    knowledge = root / KNOWLEDGE  # _validate has checked the destination.
    keep = knowledge / ".gitkeep"
    plan.create_knowledge = not knowledge.exists()
    if not plan.create_knowledge and any(p != keep for p in knowledge.iterdir()):
        raise ValueError(f"expected empty knowledge directory: {knowledge}")
    existing = _file(root, keep)
    if existing is None:
        plan.outputs[keep] = (b"", 0o644)
    elif existing[0]:
        raise ValueError(f"expected an empty tracking file: {keep}")

    yaml = _yaml_bytes(config, profile, example=True)
    restored = _read_yaml(config, source=yaml.decode("utf-8"))
    _validate(root, restored)
    if restored != profile:
        raise ValueError(f"YAML serialization changed the project contract: {config}")
    plan.outputs[config] = (yaml, old[1])  # Publish the validated registry last.
    return plan


def _signature(file):
    return dict(mode=file[1], sha256=sha256(file[0]).hexdigest())


def _backup(root, legacy, plan):
    parent = Path.home() / ".agents/backups"
    if parent.resolve() != parent or parent.is_relative_to(root):
        raise ValueError(f"backup path must be unredirected and outside the workspace: {parent}")
    parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    private(parent, directory=True)
    backup = Path(mkdtemp(prefix="orc-layout-", dir=parent))
    print(f"Backup: {backup}", file=sys.stderr, flush=True)
    for path, (content, mode) in plan.originals.items():
        target = backup / "original" / path.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        _publish(target, content, mode)
    manifest = dict(
        workspace=str(root),
        originals={path.relative_to(root).as_posix(): _signature(file) for path, file in plan.originals.items()},
        published={path.relative_to(root).as_posix(): _signature(file) for path, file in plan.outputs.items()},
        created=[path.relative_to(root).as_posix() for path in plan.outputs if path not in plan.originals],
        retired=[path.relative_to(root).as_posix() for path in (*plan.cards, legacy)],
        created_directories=[KNOWLEDGE.as_posix()] if plan.create_knowledge else [],
        retired_directories={} if plan.old_directory_mode is None else {OLD_STANDARDS.as_posix(): plan.old_directory_mode},
    )
    _publish(backup / "manifest.json", (json.dumps(manifest, indent=2) + "\n").encode(), 0o600)
    return backup


def _expect(root, path, expected):
    if _file(root, path) != expected:
        raise ValueError(f"intervening edit: {path}")


def _restore_file(root, path, original, published):
    _expect(root, path, published)
    if original is None:
        path.unlink()
    else:
        _publish(path, *original, replace=published is not None)


def _restore_directory(root, path, mode):
    _destination(root, path.relative_to(root)).mkdir(mode=mode)
    path.chmod(mode)


def _apply(root, config, legacy, plan):
    with ExitStack() as rollback:
        def publish(path, file):
            original = plan.originals.get(path)
            _expect(root, path, original)
            _publish(path, *file, replace=original is not None)
            rollback.callback(_restore_file, root, path, original, file)

        def retire(path):
            original = plan.originals[path]
            _expect(root, path, original)
            path.unlink()
            rollback.callback(_restore_file, root, path, original, None)

        if plan.create_knowledge:
            knowledge = _destination(root, KNOWLEDGE)
            knowledge.mkdir()
            rollback.callback(knowledge.rmdir)
        for path, file in plan.outputs.items():
            if path != config:
                publish(path, file)
        for source, destination in plan.cards.items():
            if _file(root, destination, required=True)[0] != plan.originals[source][0]:
                raise ValueError(f"standards bytes changed at {destination}; refusing to retire {source}")
        publish(config, plan.outputs[config])
        for source in plan.cards:
            retire(source)
        if plan.old_directory_mode is not None:
            directory = _destination(root, OLD_STANDARDS)
            directory.rmdir()
            rollback.callback(_restore_directory, root, directory, plan.old_directory_mode)
        retire(legacy)
        load_profile(root)
        rollback.pop_all()


def migrate(root: Path, *, apply: bool) -> dict:
    root = root.resolve(strict=True)
    report = dict(status="preview", conflicts=[], cards=[], replace_guides=[], guide_references=[])
    with workspace_lock(root):
        try:
            require_idle(root)
            config, legacy = _profile_paths(root)
            if config.exists():
                load_profile(root)
                return {**report, "status": "already migrated"}
            if not legacy.exists():
                raise ValueError(f"no project profile: expected {config} or {legacy}")
            report.update(source=legacy.relative_to(root).as_posix(), destination=config.relative_to(root).as_posix(),
                          knowledge=KNOWLEDGE.as_posix())
            plan = _prepare(root, config, legacy, report)
        except (OSError, ValueError, RuntimeError) as exc:
            report["status"] = "conflict"
            report["conflicts"].append(str(exc))
            return report
        if apply:
            report["backup"] = str(_backup(root, legacy, plan))
            _apply(root, config, legacy, plan)
            report["status"] = "migrated"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        report = migrate(args.root, apply=args.apply)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(report))
    if report["conflicts"]:
        sys.exit(2)


if __name__ == "__main__":
    main()
