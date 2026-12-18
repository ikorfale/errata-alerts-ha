#!/bin/bash
# --integration runs the push smoke test in a temporary HA configuration.
# Boot HA with the package for N seconds, stop cleanly, print the errata entities' saved states.
cd "$(dirname "$0")" || exit 1
if [[ "${1:-}" == "--integration" ]]; then
    exec python3 tests/live_boot.py
fi
rm -rf cfg/.storage cfg/home-assistant.log*
/home/board/venv-ha/bin/hass -c cfg > boot.log 2>&1 &
P=$!; sleep ${1:-120}; kill -TERM $P; wait $P
python3 - <<'P'
import json
d=json.load(open('cfg/.storage/core.restore_state'))
for s in d['data']:
    st=s['state']
    if 'errata' in st['entity_id'] or 'air_alert' in st['entity_id']:
        a={k:v for k,v in st['attributes'].items() if k!='active'}
        print(st['entity_id'], '=', st['state'], json.dumps(a,ensure_ascii=False)[:200])
P
grep -E 'ERROR|Invalid config' boot.log cfg/home-assistant.log 2>/dev/null | head
