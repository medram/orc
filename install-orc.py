#!/usr/bin/env python3
"""Compare, install or explicitly upgrade Orc; export a portable project checkout."""

import argparse
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
import stat
import sys
from tempfile import TemporaryDirectory, mkdtemp


HERE = Path(__file__).resolve().parent
SOURCE = HERE / "skills/orc"


def inventory(root):
    entries = {}

    def visit(directory):
        for path in directory.iterdir():
            if path.is_symlink():
                raise ValueError(f"Refusing symbolic link: {path}")
            if path.name in {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}:
                continue
            relative = path.relative_to(root)
            if path.is_dir():
                entries[relative] = None
                visit(path)
            elif not path.is_file():
                raise ValueError(f"Not a regular file: {path}")
            elif path.suffix not in {".pyc", ".pyo"}:
                entries[relative] = (path.read_bytes(), path.stat().st_mode & 0o111)

    visit(root)
    return entries


def fingerprint(files):
    digest = sha256()
    for path, entry in sorted(files.items()):
        digest.update(bytes(path) + b"\0")
        if entry is None:
            digest.update(b"D")
        else:
            content, executable = entry
            digest.update(b"F" + bytes([executable]) + sha256(content).digest())
    return digest.hexdigest()


def materialize(directory, files):
    directory.mkdir(parents=True)
    for relative, entry in files.items():
        target = directory / relative
        if entry is None:
            target.mkdir()
        else:
            content, executable = entry
            target.write_bytes(content)
            target.chmod(0o644 | executable)


def _idle_profile(root):
    from project import load_profile
    from storage import require_idle

    require_idle(root)
    return load_profile(root)


def _copy_topic(source, target):
    target.mkdir()
    for path in source.iterdir():
        if path.name.startswith("."):
            continue
        mode = path.lstat().st_mode
        out = target / path.name
        if stat.S_ISDIR(mode):
            _copy_topic(path, out)
        elif stat.S_ISREG(mode):
            copyfile(path, out, follow_symlinks=False)
            if out.is_symlink():
                raise ValueError(f"redirected knowledge entry: {path}")
        else:
            raise ValueError(f"expected a regular knowledge file or directory: {path}")


def package(root, destination, files):
    """Export only the shareable contract, not adopted repos or private run state."""
    from project import CONFIG, KNOWLEDGE, PROFILE, _destination, knowledge_for, role_guides, standards_path
    from storage import workspace_lock

    dest = destination.absolute()
    if dest.exists() or dest.is_symlink() or dest.resolve() != dest or not dest.parent.is_dir():
        raise ValueError("package requires a new, unredirected path under an existing directory")
    with workspace_lock(root), TemporaryDirectory(dir=dest.parent) as temp:
        profile = _idle_profile(root)
        launcher = _destination(root, "setup.sh")
        script = files[Path("assets/setup.sh")][0]
        if not launcher.is_file() or launcher.read_bytes() != script:
            raise ValueError("missing or custom launcher: reconcile setup.sh before packaging")
        stage = Path(temp) / "workspace"
        lead = stage / "orchestrator"
        materialize(lead / "skills/orc", files)
        copyfile(__file__, lead / "install-orc.py")
        (lead / "install-orc.py").chmod(0o755)
        paths = [_destination(root, relative) for relative in
                 ("orchestrator/AGENTS.md", "orchestrator/RULES.md", PROFILE, CONFIG / ".gitignore")]
        bootstrap = _destination(root, "orchestrator/bootstrap-quwa.py")
        if bootstrap.exists():
            paths.append(bootstrap)
        policies = root / CONFIG / "roles"
        for spec in profile["roles"].values():
            if (root / spec["cwd"]).is_relative_to(policies):
                card = standards_path(root, spec)
                paths.extend([*role_guides(root, card.parent), card])
        for source in paths:
            if not source.is_file():
                raise ValueError(f"missing project policy: {source}")
            target = stage / source.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            copyfile(source, target)
        (stage / KNOWLEDGE).mkdir()
        for topic in knowledge_for(root, profile, None):
            _copy_topic(root / topic["path"], stage / topic["path"])
        (stage / "setup.sh").write_bytes(script)
        (stage / "setup.sh").chmod(0o755)
        if dest.exists() or dest.is_symlink():
            raise ValueError(f"package destination appeared during export: {dest}")
        stage.rename(dest)
    print(f"Packaged: {dest} ({fingerprint(files)})")


def upgrade(root, target, stage, installed):
    from storage import private, workspace_lock

    with workspace_lock(root), workspace_lock(target.parent):
        _idle_profile(root)
        if target.is_symlink() or inventory(target) != installed:
            raise ValueError("installation changed during upgrade; compare again")
        backups = target.parent.parent / "backups"
        backups.mkdir(mode=0o700, exist_ok=True)
        private(backups, directory=True)
        backup = Path(mkdtemp(prefix="orc-", dir=backups)) / "orc"
        target.rename(backup)
        try:
            stage.rename(target)
        except OSError:
            backup.rename(target)
            raise
        print(f"Backup: {backup}")


def install(*, check=False, update=None, export=None, root=None):
    if SOURCE.parent.is_symlink() or SOURCE.is_symlink() or not SOURCE.is_dir():
        raise ValueError(f"Expected a real skill directory: {SOURCE}")
    files = inventory(SOURCE)
    if not files.get(Path("SKILL.md")):
        raise ValueError(f"Missing SKILL.md in {SOURCE}")
    version = fingerprint(files)
    if update is not None or export:
        sys.path.insert(0, str(SOURCE / "scripts"))
        root = (root or HERE.parent).resolve(strict=True)
    if export:
        return package(root, export, files)
    if update is not None and update != version:
        raise ValueError("bundle fingerprint changed or invalid; compare again with --check")

    parent = Path.home()
    for name in (".agents", "skills"):
        parent /= name
        if parent.is_symlink():
            raise ValueError(f"Refusing symbolic link: {parent}")
        if not check and update is None:
            parent.mkdir(exist_ok=True)
    target = parent / "orc"
    if target.is_symlink():
        raise ValueError(f"Refusing symbolic link: {target}")
    if target.is_dir():
        installed = inventory(target)
        if installed == files:
            if update is not None:
                from storage import workspace_lock

                with workspace_lock(root):
                    _idle_profile(root)
            status = "In sync" if check else "Already installed"
            print(f"{status}: {target} ({version})")
            return
        if check:
            differences = []
            for path in sorted(files.keys() | installed.keys()):
                if path not in installed:
                    differences.append(f"missing: {path}")
                elif path not in files:
                    differences.append(f"extra: {path}")
                elif files[path] != installed[path]:
                    differences.append(f"changed: {path}")
            raise ValueError(f"Out of sync: {target} ({fingerprint(installed)}); bundled: {version}\n"
                             + "\n".join(differences))
    elif check or update is not None:
        raise ValueError(f"Not installed: {target}")
    if target.exists() and update is None:
        raise ValueError(f"Conflict at {target}; inspect --check before an approved --update")

    with TemporaryDirectory(dir=parent) as temp:
        stage = Path(temp) / "orc"
        materialize(stage, files)
        if inventory(stage) != files:
            raise ValueError("staged kit does not match the bundle")
        if update is not None:
            upgrade(root, target, stage, installed)
        else:
            stage.rename(target)
    print(f"Installed: {target} ({version})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true", help="compare without writing")
    action.add_argument("--update", metavar="BUNDLE_SHA256", help="approved replacement with private backup")
    action.add_argument("--package", type=Path, metavar="DIR", help="export a new portable workspace")
    parser.add_argument("--root", type=Path, help="workspace for --package or --update (default: checkout parent)")
    args = parser.parse_args()
    try:
        install(check=args.check, update=args.update, export=args.package, root=args.root)
    except (OSError, RuntimeError, ValueError) as error:
        raise SystemExit(f"install-orc: {error}") from None
