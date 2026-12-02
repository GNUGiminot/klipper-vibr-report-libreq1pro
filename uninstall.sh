#!/usr/bin/env bash
# Preserve reports and the project. Never uninstall shared dependencies.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "$0")" && pwd)"
CFG="${VIBR_CONFIG_DIR:-$HOME/printer_data/config}"
KLIPPER="${KLIPPER_PATH:-$HOME/klipper}"
if grep -qE '^[[:space:]]*\[include[[:space:]]+vibr_test.cfg\]' "$CFG/printer.cfg"; then
 echo 'Remove [include vibr_test.cfg] first; RESTART Klipper while idle, then retry.' >&2; exit 1
fi
for target in "$CFG/vibr_test.cfg" "$KLIPPER/klippy/extras/vibr_report.py"; do
 if [ -L "$target" ]; then
  case "$(readlink "$target")" in "$ROOT"/*) rm -- "$target";; *) echo "Foreign link preserved: $target";; esac
 fi
done
echo 'Only owned integration links removed; project, venv and reports preserved.'
