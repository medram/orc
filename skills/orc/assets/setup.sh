#!/bin/sh
set -eu
root=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)
python="$HOME/.agents/venvs/orc/bin/python"
if [ ! -x "$python" ]; then
    printf '%s\n' "Orc Python not found at $python; follow skill://orc/references/setup.md." >&2
    exit 2
fi
exec "$python" -B "$HOME/.agents/skills/orc/scripts/launch.py" --root "$root" lead "$@"
