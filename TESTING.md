# Test record — 2026-12-18

## Offline tests

The standalone client uses only the standard library and aiohttp. The following
ran in a clean Python 3.13.18 environment with aiohttp 3.14.5 and no Home Assistant.

```sh
python -m pip install aiohttp
python -m unittest discover -s tests -p test_sse.py -v
```

**7 passed.** A loopback server supplied snapshots, numbered changes, corrections,
a replay gap, partial keepalive bytes, EOF, and HTTP 503. Tests checked reconnect
headers and retry timing, inactivity detection, malformed snapshots, fallback
rate limiting, ETag/304 handling, recovery, and availability expiry. Timers are
shortened in the tests.

For the full suite, use Python 3.14 in a fresh virtual environment.

```sh
python3.14 -m venv .venv
. .venv/bin/activate
python -m pip install pytest-homeassistant-custom-component==0.13.375
python -m pytest -q
```

**10 passed** on Python 3.14.4 and Home Assistant 2026.10.4. The three additional
tests exercised the real setup and options flows, manual fallback, duplicate
prevention, sensor attributes and states, device removal, stream cleanup, and
outage recovery. The HTTP server ran on loopback. The [CI workflow](.github/workflows/test.yml)
runs the seven standalone tests and the three HA tests in separate jobs.

The English and Russian translation keys matched. Generating the three-region
YAML example with a local region catalog reproduced the checked-in file byte for
byte. The earlier YAML boot record is in [test.md](test.md).

## HACS checks

I ran the [HACS validators](https://github.com/hacs/integration/tree/79c9f2a436a03dc38e5ed91defa1b8421bacd396/custom_components/hacs/validate)
against the working tree, supplying local files in place of remote GitHub responses.
These are local file checks. They do not test publication or installation from GitHub.

```text
custom_components.hacs.validate.hacsjson PASS
custom_components.hacs.validate.integration_manifest PASS
custom_components.hacs.validate.integration_categories PASS
custom_components.hacs.validate.brands PASS
```

To repeat the manifest schema checks with a local checkout of
[hacs/integration](https://github.com/hacs/integration), run this from the project root
in the HA environment. Set `HACS_DIR` to the checkout directory.

```sh
PYTHONPATH="${HACS_DIR}" python - <<'PY'
import json
from pathlib import Path
from custom_components.hacs.utils import validate

component = Path("custom_components/errata_alerts")
manifest = json.loads((component / "manifest.json").read_text())
validate.HACS_MANIFEST_JSON_SCHEMA(json.loads(Path("hacs.json").read_text()))
validate.INTEGRATION_MANIFEST_JSON_SCHEMA(manifest)
validate.INTEGRATION_MANIFEST_CATEGORIES_SCHEMA(manifest)
assert manifest["domain"] == component.name
assert (component / "brand/icon.png").is_file()
print("HACS checks passed")
PY
```

## Live Home Assistant smoke test

After the offline tests, I ran the following command as an unprivileged user in
the HA environment. Home Assistant installed its own startup dependencies on
the first boot. The host lacked the optional camera library `libturbojpeg.so.0`,
so I extracted the Ubuntu package under a temporary directory and pointed
`LD_LIBRARY_PATH` there. Errata Alerts itself has no package requirements.

```sh
./boot_test.sh --integration
```

[The boot harness](tests/live_boot.py) uses a temporary configuration with HTTP
bound to `127.0.0.1:18347`. It preconfigures three regions, starts HA, waits
30 seconds, checks the entities, and shuts HA down. The test requires an actual
`state` event from `https://api.errata.page/api/v1/stream`. An ordinary fallback
response cannot satisfy the assertion. The live check is excluded from CI.

Both live boots passed with one stream each. The first received a snapshot
updated at `2026-12-18T04:40:51.280Z`. The final run produced this output
after HA's standard custom-integration and optional compression warnings.

```text
Home Assistant 2026.10.4 RUNNING, errata_alerts ConfigEntryState.LOADED
event: state  updated=2026-12-18T04:45:52.242Z
After 30 s: connected=True available=True
binary_sensor.ru_bel_air_alert = off
sensor.ru_bel_air_alert_kind = clear {"since": null, "stale": false, "source": null}
binary_sensor.ru_krs_air_alert = off
sensor.ru_krs_air_alert_kind = clear {"since": null, "stale": false, "source": null}
binary_sensor.ru_klu_air_alert = off
sensor.ru_klu_air_alert_kind = clear {"since": null, "stale": false, "source": null}
Home Assistant STOPPED
```

Those values describe the test window only. The loopback suite covers active
alerts and changes without waiting for a real incident.

A separate protocol check found that `/api/v1/region?region=RU-KRS` returned
HTTP 404 with a suggestion to use `/api/v1/region/RU-KRS`. For corrections
without a target state, the client supports both forms and remembers the path
form after the first 404. The automated test reproduces that response locally.
