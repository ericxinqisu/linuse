#!/usr/bin/env bash
# Launcher: `cu <command>` runs cu.py with linuse's virtualenv (made by install.sh).
DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PY="$DIR/.venv/bin/python"
[ -x "$PY" ] || PY=python3
exec "$PY" "$DIR/cu.py" "$@"
