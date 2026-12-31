#!/usr/bin/env python3
"""Install the bundled orc skill without merging or upgrading existing trees."""

from pathlib import Path
from tempfile import TemporaryDirectory


def inventory(root):
    entries = {}

    def visit(directory):
        for path in directory.iterdir():
            if path.is_symlink():
                raise ValueError(f"Refusing symbolic link: {path}")
            if path.name in {
                "__pycache__",
                ".pytest_cache",
                ".ruff_cache",
                ".mypy_cache",
            }:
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


def install():
    skills = Path(__file__).resolve().parent / "skills"
    source = skills / "orc"
    if skills.is_symlink() or source.is_symlink() or not source.is_dir():
        raise ValueError(f"Expected a real skill directory: {source}")
    files = inventory(source)
    if not files.get(Path("SKILL.md")):
        raise ValueError(f"Missing SKILL.md in {source}")

    parent = Path.home()
    for name in (".agents", "skills"):
        parent /= name
        if parent.is_symlink():
            raise ValueError(f"Refusing symbolic link: {parent}")
        parent.mkdir(exist_ok=True)
    target = parent / "orc"
    if target.is_symlink():
        raise ValueError(f"Refusing symbolic link: {target}")
    if target.exists():
        if target.is_dir() and inventory(target) == files:
            print(f"Already installed: {target}")
            return
        raise ValueError(
            f"Conflict at {target}; inspect and move it aside before installing"
        )

    with TemporaryDirectory(dir=parent) as temp:
        stage = Path(temp) / "orc"
        stage.mkdir()
        for name, entry in files.items():
            path = stage / name
            if entry is None:
                path.mkdir()
            else:
                content, executable = entry
                path.write_bytes(content)
                if executable:
                    path.chmod(0o644 | executable)
        stage.rename(target)
    print(f"Installed: {target}")


if __name__ == "__main__":
    try:
        install()
    except (OSError, ValueError) as error:
        raise SystemExit(f"install-orc: {error}") from None
