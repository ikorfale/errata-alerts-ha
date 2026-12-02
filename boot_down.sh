#!/bin/bash
# Boot HA with the package for N seconds, stop cleanly, print the errata entities' saved states.
cd "$(dirname "$0")"
rm -rf cfgdown/.storage cfgdown/home-assistant.log*
/home/board/venv-ha/bin/hass -c cfgdown > bootdown.log 2>&1 &
P=$!; sleep ${1:-120}; kill -TERM $P; wait $P
python3 - <<'P'
import json
d=json.load(open('cfgdown/.storage/core.restore_state'))
for s in d['data']:
    st=s['state']
    if 'errata' in st['entity_id'] or 'air_alert' in st['entity_id']:
        a={k:v for k,v in st['attributes'].items() if k!='active'}
        print(st['entity_id'], '=', st['state'], json.dumps(a,ensure_ascii=False)[:200])
P
grep -E 'ERROR|Invalid config' bootdown.log cfgdown/home-assistant.log 2>/dev/null | head
