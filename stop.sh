#!/usr/bin/env bash
# Only stop this plugin's analyzer; does not stop motion or Klipper.
set -eu
python3 - <<'PY'
import json,urllib.request
payload=json.dumps({'script':'VIBR_REPORT_STOP'}).encode()
print(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:7125/printer/gcode/script',data=payload,headers={'Content-Type':'application/json'})).read().decode())
PY
