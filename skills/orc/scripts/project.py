"""Initialize a workspace and manage its permanent orc roles and gates."""

import argparse
import fcntl
import json
import os
import re
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile

ASSETS = Path(__file__).resolve().parents[1] / "assets"
CONFIG = Path("orchestrator/.orc")
PROFILE = CONFIG / "project.json"
TEMPLATES = ("implementer", "reviewer", "qa", "specialist")
GATES = {"review": "reviewer", "qa": "qa"}


def _text(value, field):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError(f"{field} must be nonblank, single-line text")
    return value


def within(root: Path, relative: str) -> Path:
    """Resolve even prospective paths, including aliases, under a resolved root."""
    path = Path(_text(relative, "path"))
    if path.is_absolute():
        raise ValueError(f"expected a project-relative path: {relative}")
    try:
        resolved = (root / path).resolve()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"cannot resolve {relative}: {exc}") from exc
    if not resolved.is_relative_to(root):
        raise ValueError(f"path escapes the workspace: {relative}")
    return resolved


def _destination(root, relative):
    path = within(root, str(relative))
    if path != root / relative or path.is_symlink():
        raise ValueError(f"refusing redirected destination: {relative}")
    return path


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate project key: {key}")
        result[key] = value
    return result


def _role_id(name):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name) or name.startswith(
        "specialist-"
    ):
        raise ValueError(f"invalid or reserved permanent role: {name!r}")


def _validate(root, profile, creating=None):
    if not isinstance(profile, dict):
        raise ValueError("expected a project object")
    _text(profile.get("name"), "project name")
    limit = profile.get("max_workers")
    if type(limit) is not int or limit < 1:
        raise ValueError("max_workers must be a positive integer")
    roles, gates = profile.get("roles"), profile.get("gates")
    if not isinstance(roles, dict) or not isinstance(gates, dict):
        raise ValueError("roles and gates must be objects")

    directories = {root / "orchestrator"}
    for name, role in roles.items():
        _role_id(name)
        if not isinstance(role, dict) or role.get("template") not in TEMPLATES:
            raise ValueError(f"{name}: unknown role template")
        _text(role.get("purpose"), f"{name} purpose")
        write = role.get("write")
        if type(write) is not bool or (
            role["template"] != "specialist"
            and write != (role["template"] == "implementer")
        ):
            raise ValueError(f"{name}: invalid write permission for this template")
        cwd = within(root, role.get("cwd"))
        if cwd in directories or cwd.is_relative_to(root / CONFIG / "local"):
            raise ValueError(f"{name}: duplicate or reserved role directory: {cwd}")
        directories.add(cwd)
        if cwd != creating and not cwd.is_dir():
            raise ValueError(f"{name}: missing role directory: {cwd}")
        extras = role.get("extra_dirs")
        if not isinstance(extras, list):
            raise ValueError(f"{name}: extra_dirs must be an array")
        seen = {cwd}
        for extra in extras:
            path = within(root, extra)
            if (
                not path.is_dir()
                or path in seen
                or path.is_relative_to(root / CONFIG / "local")
            ):
                raise ValueError(
                    f"{name}: missing, duplicate or private extra directory: {extra}"
                )
            seen.add(path)

    for gate, name in gates.items():
        if (
            gate not in GATES
            or not isinstance(name, str)
            or roles.get(name, {}).get("template") != GATES[gate]
        ):
            raise ValueError(f"invalid gate or mismatched role: {gate}={name}")


def load_profile(root: Path) -> dict:
    path = _destination(root, PROFILE)
    if not path.is_file():
        raise ValueError(f"missing project profile: {path}")
    profile = json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys
    )
    _validate(root, profile)
    return profile


def _publish(path, data, mode, replace=False):
    # Publish a complete file. A hard link, unlike rename, cannot clobber a new arrival.
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            temp.chmod(mode)
            if replace:
                temp.replace(path)
            else:
                os.link(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def _save(root, profile, files, *, init=False, creating=None):
    _validate(root, profile, creating)
    registry = _destination(root, PROFILE)
    if init and registry.exists():
        raise ValueError(f"already initialized: {registry}")
    for path in files:
        _destination(root, path.relative_to(root))
        if path.exists():
            raise ValueError(f"refusing to overwrite: {path}")

    # Commit the registry last; undo only material this operation created on failure.
    with ExitStack() as rollback:
        for path, data in files.items():
            for parent in reversed(path.relative_to(root).parents):
                directory = root / parent
                if not directory.exists():
                    directory.mkdir()
                    rollback.callback(directory.rmdir)
            _publish(path, data, 0o755 if path == root / "setup.sh" else 0o644)
            rollback.callback(path.unlink)
        data = (json.dumps(profile, indent=2) + "\n").encode()
        mode = 0o644 if init else registry.stat().st_mode & 0o666
        _publish(registry, data, mode, replace=not init)
        rollback.pop_all()


def _add(root, profile, args):
    name = args.role
    _role_id(name)
    if name in profile["roles"]:
        raise ValueError(f"role already registered: {name}")
    files = {}
    creating = None
    if args.adopt is not None:
        cwd = within(root, args.adopt)
        guide = cwd / "AGENTS.md"
        if guide.is_symlink() or not guide.is_file():
            raise ValueError(f"adoption requires a regular file: {guide}")
    else:
        relative = args.create if args.create is not None else CONFIG / "roles" / name
        cwd = creating = _destination(root, relative)
        if cwd.exists():
            raise ValueError(f"role directory already exists: {cwd}")

    write = args.template == "implementer" or args.write
    profile["roles"][name] = {
        "template": args.template,
        "purpose": args.purpose,
        "write": write,
        "cwd": str(cwd.relative_to(root)),
        "extra_dirs": [
            str(within(root, extra).relative_to(root)) for extra in args.extra
        ],
    }
    if creating:
        templates = json.loads((ASSETS / "roles.json").read_text(encoding="utf-8"))
        guide = templates["guide"].format(
            role=name, purpose=args.purpose, task=templates[args.template]
        )
        access = (
            "Write only to explicitly assigned paths."
            if write
            else "Read-only. Do not edit project files."
        )
        files[cwd / "AGENTS.md"] = guide.encode()
        files[cwd / "RULES.md"] = templates["rules"].format(access=access).encode()
    _save(root, profile, files, creating=creating)


def _run(root, args):
    if args.command == "init":
        profile = {
            "name": args.name,
            "max_workers": args.limit,
            "roles": {},
            "gates": {},
        }
        files = {
            root / "setup.sh": (ASSETS / "setup.sh").read_bytes(),
            root / "orchestrator/AGENTS.md": (ASSETS / "AGENTS.md").read_bytes(),
            root / "orchestrator/RULES.md": (ASSETS / "RULES.md").read_bytes(),
            root / CONFIG / ".gitignore": b"/local/\n",
        }
        _save(root, profile, files, init=True)
    else:
        profile = load_profile(root)
        if args.command == "add":
            _add(root, profile, args)
        elif args.command == "gates":
            profile["gates"] = {
                key: getattr(args, key)
                for key in GATES
                if getattr(args, key) is not None
            }
            _save(root, profile, {})
    return profile


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("--name", required=True)
    init.add_argument("--limit", type=int, default=4)
    add = commands.add_parser("add")
    add.add_argument("role")
    add.add_argument("--template", choices=TEMPLATES, required=True)
    add.add_argument("--purpose", required=True)
    target = add.add_mutually_exclusive_group()
    target.add_argument("--adopt")
    target.add_argument("--create")
    add.add_argument("--extra", action="append", default=[])
    add.add_argument("--write", action="store_true")
    gates = commands.add_parser(
        "gates", help="replace all gate selections; omit both to clear"
    )
    for key in GATES:
        gates.add_argument(f"--{key}")
    commands.add_parser("validate")
    args = parser.parse_args(argv)
    try:
        root = Path(_text(args.root, "workspace root")).resolve(strict=True)
        # Lock the stable workspace directory, not the registry inode replaced on save.
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            profile = _run(root, args)
        finally:
            os.close(fd)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(profile))


if __name__ == "__main__":
    main()
