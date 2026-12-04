#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CFG="${VIBR_CONFIG_DIR:-$HOME/printer_data/config}"
KLIPPER="${KLIPPER_PATH:-$HOME/klipper}"
PYTHON="${VIBR_BASE_PYTHON:-python3}"
[ "$(uname -m)" = aarch64 ] || { echo "Bundled offline wheels target Linux aarch64 only" >&2; exit 1; }
(cd "$ROOT/offline" && sha256sum -c SHA256SUMS)
"$PYTHON" -c 'import sys; assert sys.version_info[:2] == (3,13), "Requires CPython 3.13 for supplied wheels"'
if [ ! -x "$ROOT/.venv/bin/python" ]; then "$PYTHON" -m venv "$ROOT/.venv"; fi
"$ROOT/.venv/bin/python" -m pip install --no-index --find-links "$ROOT/offline/linux-aarch64-cp313" -r "$ROOT/requirements.txt"
"$ROOT/.venv/bin/python" -m pip check
"$ROOT/.venv/bin/python" "$ROOT/vibr_report.py" --help >/dev/null
if [ "${VIBR_PREPARE_ONLY:-0}" = 1 ]; then echo "Environment prepared only; no integration files or links changed."; exit 0; fi
[ -f "$CFG/printer.cfg" ] || { echo "Missing $CFG/printer.cfg" >&2; exit 1; }
[ -d "$KLIPPER/klippy/extras" ] || { echo "Missing Klipper extras" >&2; exit 1; }
"$PYTHON" - <<'PYIDLE'
import json,urllib.request
url='http://127.0.0.1:7125/printer/objects/query?webhooks&print_stats&pause_resume&virtual_sdcard'
state=json.load(urllib.request.urlopen(url,timeout=5))['result']['status']
if state['webhooks']['state'] != 'ready' or state['print_stats']['state'] in ('printing','paused') or state['pause_resume']['is_paused'] or state['virtual_sdcard']['is_active']:
    raise SystemExit('Integration requires an idle printer. Use VIBR_PREPARE_ONLY=1 to prepare the environment.')
PYIDLE
STAMP=$(date +%Y%m%d_%H%M%S)
link_file() {
 local target="$1" source="$2"
 if [ -L "$target" ] && [ "$(readlink "$target")" = "$source" ]; then return; fi
 if [ -e "$target" ] || [ -L "$target" ]; then cp -a -- "$target" "$target.before-vibr-$STAMP"; fi
 ln -sfn -- "$source" "$target"
}
link_file "$KLIPPER/klippy/extras/vibr_report.py" "$ROOT/extras/vibr_report.py"
# Generate an integration file with actual locations; never assume the account is mks.
"$ROOT/.venv/bin/python" - "$ROOT" "$CFG" <<'PY'
import pathlib,sys,os
root,cfg=map(pathlib.Path,sys.argv[1:]);s=(root/'vibr_test.cfg').read_text()
s=s.replace('[vibr_report]','[vibr_report]'+chr(10)+'project_path: '+str(root)+chr(10)+'results_path: '+str(cfg/'vibr_report_results')+chr(10)+'gcode_path: '+str(pathlib.Path.home()/'printer_data/gcodes'),1)
p=root/'vibr_test.installed.cfg';p.write_text(s)
PY
link_file "$CFG/vibr_test.cfg" "$ROOT/vibr_test.installed.cfg"
printf '%s\n' 'Installed offline. No NumPy/system service/main config changed.' 'Add once: [include vibr_test.cfg] to printer.cfg, then RESTART while idle.' 'VIBR_TEST moves the printer: run it yourself with an empty bed.'
