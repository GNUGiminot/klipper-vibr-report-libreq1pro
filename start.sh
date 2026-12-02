#!/usr/bin/env bash
# Offline report CLI, not a motion/test launcher.
set -eu
ROOT="$(cd -- "$(dirname -- "$0")" && pwd)"
exec bash "$ROOT/vibr_report.sh" "$@"
