#!/usr/bin/env bash
# Offline report CLI, not a motion/test launcher.
set -eu
ROOT="$(cd -- "$(dirname -- "$0")" && pwd)"
if [ "${1:-}" = "--stdata" ]; then
    shift
    exec "$ROOT/.venv/bin/python" "$ROOT/stdata_report.py" "$@"
fi
exec bash "$ROOT/vibr_report.sh" "$@"
