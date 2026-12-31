#!/bin/sh
set -eu
root=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)
exec python3 "$HOME/.agents/skills/orc/scripts/launch.py" --root "$root" lead "$@"
