"""Initialize a workspace and manage its permanent orc roles and gates."""

import argparse
import json
import os
import re
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile

from storage import require_idle, unique_keys, workspace_lock

ASSETS = Path(__file__).resolve().parents[1] / "assets"
CONFIG = Path("orchestrator/.orc")
PROFILE = CONFIG / "project.json"
TEMPLATES = ("implementer", "reviewer", "qa", "specialist")
GATES = {"review": "reviewer", "qa": "qa"}
STANDARDS = CONFIG / "standards"
CARD_SECTIONS = {
    "Non-negotiables": "non_negotiables",
    "Required checks": "checks",
    "Skill roots": "skill_roots",
}


def _text(value, field):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError(f"{field} must be nonblank, single-line text")
    return value


def within(root: Path, relative: str, *, task=False) -> Path:
    """Resolve aliases inside the workspace. Only task paths may be absolute."""
    path = Path(_text(relative, "path"))
    if not task and path.is_absolute():
        raise ValueError(f"expected a project-relative path: {relative}")
    try:
        resolved = (root / path).resolve()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"cannot resolve {relative}: {exc}") from exc
    if not resolved.is_relative_to(root):
        raise ValueError(f"path escapes the workspace: {relative}")
    if task:
        # Check both the request and the canonical path saved for claim replay.
        _literal(path.relative_to(root) if path.is_relative_to(root) else path)
        if root / path != resolved:
            _literal(resolved.relative_to(root))
    return resolved


def _literal(path):
    for part in path.parts:
        if "*" in part or "?" in part or (
            ("[" in part or "]" in part)
            and not re.fullmatch(r"\[(?:\.\.\.)?\w+\]|\[\[\.\.\.\w+\]\]", part)
        ):
            raise ValueError(f"expected a literal workspace path: {path}")


def _destination(root, relative):
    path = within(root, str(relative))
    if path != root / relative or path.is_symlink():
        raise ValueError(f"refusing redirected destination: {relative}")
    return path


def agent_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
        raise ValueError(f"Invalid Herdr name: {name!r}")
    return name


def pane_id(value):
    if (
        not isinstance(value, str)
        or not value
        or value.startswith("-")
        or not value.isprintable()
        or any(c.isspace() for c in value)
    ):
        raise ValueError("expected a confirmed pane ID")
    return value


def _role_id(name):
    if agent_name(name).startswith("specialist-"):
        raise ValueError(f"reserved permanent role: {name!r}")


def _directories(root, cwd, extras, *, creating=None, temporary=False):
    paths = []
    for value in (cwd, *extras):
        path = within(root, value, task=temporary)
        if (paths or path != creating) and not path.is_dir():
            raise ValueError(f"Not a directory: {path}")
        if path in paths or path.is_relative_to(root / CONFIG / "local"):
            raise ValueError(f"duplicate or private role directory: {path}")
        paths.append(path)
    if paths[0] == root / "orchestrator":
        raise ValueError("the lead directory is reserved")
    return paths


def worker_scope(root, profile, role, cwd=None, extra=()):
    """Return the same canonical [cwd, *extras] for planning and launching."""
    if not isinstance(role, str):
        raise ValueError("expected a worker role")
    spec = profile["roles"].get(role)
    if spec is not None:
        if cwd is not None or extra:
            raise ValueError("Registered roles cannot override --cwd or --extra")
        return _directories(root, spec["cwd"], spec["extra_dirs"])
    if not re.fullmatch(r"specialist-[a-z0-9][a-z0-9_-]{0,20}", role):
        raise ValueError(f"Unknown or invalid role: {role!r}")
    if not cwd:
        raise ValueError("Temporary specialists require --cwd")
    return _directories(root, cwd, extra, temporary=True)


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

    directories = set()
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
        extras = role.get("extra_dirs")
        if not isinstance(extras, list):
            raise ValueError(f"{name}: extra_dirs must be an array")
        cwd = _directories(root, role.get("cwd"), extras, creating=creating)[0]
        if cwd in directories:
            raise ValueError(f"{name}: duplicate role directory: {cwd}")
        directories.add(cwd)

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
        path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys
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


def _default_card(role, spec):
    facts = "\n".join(
        f"{key}: {value}"
        for key, value in (
            ("Role", role),
            ("Purpose", spec["purpose"]),
            ("Template", spec["template"]),
            ("Write", spec["write"]),
            ("Cwd", spec["cwd"]),
            ("Extra dirs", ", ".join(spec["extra_dirs"]) or "(none)"),
        )
    )
    return f"""# Role standards: {role}

{facts}

## Skill roots
<!-- Project-root-relative directories containing <skill>/SKILL.md, one "- dir" bullet each. -->
<!-- Leave empty to default to <cwd>/.agents/skills and each extra_dirs/.agents/skills. -->

## Non-negotiables
<!-- Constraints every change must respect; owners decide implementation within them. -->
<!-- Use "- ..." bullets. -->

## Required checks
<!-- Default checks for normal work; briefs set task-scoped required/excluded checks. Use "- ..." bullets. -->
"""


def _card_bullets(text):
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    lists = {key: [] for key in CARD_SECTIONS.values()}
    section = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            section = CARD_SECTIONS.get(stripped[3:].strip())
        elif section and stripped.startswith("- "):
            value = stripped[2:].strip()
            if value:
                lists[section].append(value)
    return lists


def _frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}
    fields, i = {}, 1
    while i < end:
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):(?:\s+(.*))?$", lines[i])
        if not match:
            i += 1
            continue
        key, raw = match.group(1), (match.group(2) or "").strip()
        if raw in (">", ">-", "|", "|-"):
            block = []
            i += 1
            while i < end and (not lines[i].strip() or lines[i][:1].isspace()):
                if lines[i].strip():
                    block.append(lines[i].strip())
                i += 1
            fields[key] = (" " if raw.startswith(">") else "\n").join(block)
            continue
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
            raw = raw[1:-1]
            if match.group(2) is not None and match.group(2)[0] in "'\"":
                raw = raw.replace("''", "'")
        fields[key] = raw
        i += 1
    return fields


def _metadata(doc):
    # A missing delimiter must not turn catalog discovery into a full-body read.
    with doc.open(encoding="utf-8", errors="replace") as stream:
        remaining = 65536
        header = []
        while remaining:
            line = stream.readline(remaining)
            if not line or (not header and line.strip() != "---"):
                break
            remaining -= len(line)
            header.append(line)
            if len(header) > 1 and line.strip() == "---":
                return _frontmatter("".join(header))
    return {}


def _skills(root, directory):
    if not directory.is_dir():
        return
    for entry in sorted(directory.iterdir()):
        doc = entry / "SKILL.md"
        if entry.is_symlink() or doc.is_symlink() or not doc.is_file():
            continue
        meta = _metadata(doc)
        yield dict(name=meta.get("name", "").strip() or entry.name,
                   description=meta.get("description", ""), path=doc.relative_to(root).as_posix())


def role_context(root, profile, role, *, scope=(), cwd=None, extra=(), purpose=None, catalog=None):
    root = root.resolve()
    directories = worker_scope(root, profile, role, cwd, extra)
    spec = profile["roles"].get(role)
    temporary = spec is None
    if temporary:
        if len(_text(purpose, "specialist purpose")) > 500:
            raise ValueError("specialist purpose exceeds 500 characters")
        spec = dict(template="specialist", purpose=purpose, write=False)
    elif purpose is not None:
        raise ValueError("registered roles cannot override purpose")

    selected = [d for d in directories if not scope or any(p.is_relative_to(d) for p in scope)]
    if not selected:
        raise ValueError(f"no requested scope within {role} access")
    # Always retain the role's own instructions, even for a gate scoped to one repo.
    guides = []
    for directory in dict.fromkeys([directories[0], *selected]):
        for filename in ("AGENTS.md", "RULES.md"):
            path = directory / filename
            if not path.is_symlink() and path.is_file():
                guides.append(path.relative_to(root).as_posix())

    card = STANDARDS / f"{role}.md"
    bullets = {}
    if not temporary and _destination(root, card).is_file():
        bullets = _card_bullets((root / card).read_text(encoding="utf-8"))
    sources = bullets.get("skill_roots") or [
        (d.relative_to(root) / ".agents/skills").as_posix() for d in selected
    ]
    catalog = {} if catalog is None else catalog
    skill_roots, found = [], {}
    for source in dict.fromkeys(sources):
        directory = _destination(root, source)
        if directory.is_relative_to(root / CONFIG / "local"):
            raise ValueError("private state is not a skill root")
        if scope and not any(directory.is_relative_to(d) for d in selected):
            continue
        skill_roots.append(directory.relative_to(root).as_posix())
        if directory not in catalog:
            catalog[directory] = list(_skills(root, directory))
        for skill in catalog[directory]:
            found.setdefault(skill["name"], skill)
    result = dict(role=role, template=spec["template"], purpose=spec["purpose"], write=spec["write"],
                  cwd=directories[0].relative_to(root).as_posix(),
                  extra_dirs=[d.relative_to(root).as_posix() for d in directories[1:]],
                  guides=guides, card=card.as_posix() if bullets else None,
                  non_negotiables=bullets.get("non_negotiables", []), checks=bullets.get("checks", []),
                  skill_roots=skill_roots, skills=[found[name] for name in sorted(found)])
    if temporary:
        result["owner_cards"] = [
            (STANDARDS / f"{name}.md").as_posix() for name, owner in profile["roles"].items()
            if any(d.is_relative_to(root / owner["cwd"]) for d in selected)
            and _destination(root, STANDARDS / f"{name}.md").is_file()
        ]
    return result


def _context(root, profile, args):
    names = args.role or list(profile["roles"])
    if len(set(names)) != len(names):
        raise ValueError("expected distinct roles")
    if len(args.role) != 1 and (args.cwd is not None or args.extra or args.purpose is not None):
        raise ValueError("temporary context requires one specialist role")
    scope = [within(root, p, task=True) for p in args.scope]
    if scope:
        access = {name: worker_scope(root, profile, name, args.cwd, args.extra) for name in names}
        if any(p.is_relative_to(root / CONFIG / "local") or
               not any(p.is_relative_to(d) for dirs in access.values() for d in dirs) for p in scope):
            raise ValueError("requested scope outside role access")
        if not args.role:
            names = [n for n in names if any(p.is_relative_to(d) for p in scope for d in access[n])]
    catalog, roles = {}, {}
    for name in names:
        roles[name] = role_context(root, profile, name, scope=scope, cwd=args.cwd, extra=args.extra,
                                   purpose=args.purpose, catalog=catalog)
    if len(args.role) == 1:
        return roles[names[0]]
    # Intern by path, not display name: two repositories may define different skills named alike.
    bundle = {"roles": roles, "guides": [], "skills": []}
    for field in ("guides", "skills"):
        indices = {}
        for row in roles.values():
            refs = []
            for item in row.pop(field):
                key = item if field == "guides" else item["path"]
                if key not in indices:
                    indices[key] = len(bundle[field])
                    bundle[field].append(item)
                refs.append(indices[key])
            row[field] = refs
    return bundle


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
    card = _destination(root, STANDARDS / f"{name}.md")
    if card.exists():
        if card.is_symlink() or not card.is_file():
            raise ValueError(f"expected a regular standards card: {card}")
    else:
        files[card] = _default_card(name, profile["roles"][name]).encode()
    _save(root, profile, files, creating=creating)


def _run(root, args):
    if args.command in ("init", "add"):
        require_idle(root)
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
            current = profile["gates"]
            gates = {} if args.replace else current.copy()
            for key in GATES:
                role = getattr(args, key)
                if key in args.remove:
                    if role is not None:
                        raise ValueError(f"cannot set and remove {key} together")
                    gates.pop(key, None)
                elif role is not None:
                    gates[key] = role
            if gates != current:
                profile["gates"] = gates
                if args.dry_run:
                    _validate(root, profile)
                else:
                    require_idle(root)
                    if current.items() - gates.items():
                        print(f"New gates: {json.dumps(gates)}", file=sys.stderr)
                    _save(root, profile, {})
        elif args.command == "context":
            return _context(root, profile, args)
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
        "gates",
        help="show or update selected gates; omitted gates are kept",
        allow_abbrev=False,
    )
    for key in GATES:
        gates.add_argument(f"--{key}", metavar="ROLE")
    mode = gates.add_mutually_exclusive_group()
    mode.add_argument(
        "--remove", choices=GATES, action="append", default=[],
        help="remove a gate explicitly (repeat to remove both)",
    )
    mode.add_argument(
        "--replace", action="store_true",
        help="replace the entire mapping, dropping any omitted gates",
    )
    gates.add_argument("--dry-run", action="store_true", help="preview without saving")
    commands.add_parser("validate")
    context = commands.add_parser("context")
    context.add_argument("role", nargs="*")
    context.add_argument("--scope", action="append", default=[], metavar="PATH")
    context.add_argument("--cwd")
    context.add_argument("--extra", action="append", default=[])
    context.add_argument("--purpose")
    args = parser.parse_args(argv)
    try:
        root = Path(_text(args.root, "workspace root")).resolve(strict=True)
        with workspace_lock(root):
            profile = _run(root, args)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(profile))


if __name__ == "__main__":
    main()
