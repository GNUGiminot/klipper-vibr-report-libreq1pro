#!/usr/bin/env bash
set -eu
ROOT="$(cd -- "$(dirname -- "$0")" && pwd)"
exec "$ROOT/.venv/bin/python" "$ROOT/vibr_report.py" "$@"
