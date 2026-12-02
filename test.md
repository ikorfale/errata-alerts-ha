# Test record, 2026-12-02

Home Assistant **2026.11.3** (pip install in a clean venv), config = `homeassistant: packages:` + the
generated package for RU-KLU, RU-KRS, RU-ORL (`errata_alerts.example.yaml`).

1. `hass --script check_config`: no errors.
2. `./boot_test.sh 150` (boot, run 150 s against the live API, stop cleanly, read
   `.storage/core.restore_state`):

```
binary_sensor.air_alert_kaluga = off {"device_class": "safety", "friendly_name": "Air alert Kaluga"}
sensor.air_alert_kind_kaluga = clear {"region": "RU-KLU", "since": null, "stale": false, "source": null, "icon": "mdi:shield-alert-outline", "friendly_name": "Air alert kind Kaluga"}
binary_sensor.air_alert_kursk = on {"device_class": "safety", "friendly_name": "Air alert Kursk"}
sensor.air_alert_kind_kursk = uav {"region": "RU-KRS", "since": "2026-11-30T06:07:49.000Z", "stale": true, "source": "official", "icon": "mdi:shield-alert-outline", "friendly_name": "Air alert kind Kursk"}
binary_sensor.air_alert_oryol = on {"device_class": "safety", "friendly_name": "Air alert Oryol"}
sensor.air_alert_kind_oryol = uav {"region": "RU-ORL", "since": "2026-12-02T02:18:26.000Z", "stale": true, "source": "relay", "icon": "mdi:shield-alert-outline", "friendly_name": "Air alert kind Oryol"}
```

   At the same minute `/api/v1/active` listed RU-KRS (uav, official, stale) and RU-ORL (uav, relay, stale).
   Kaluga was clear.

3. `./boot_down.sh 75`: the same package pointed at an unreachable address. Every errata entity was
   `unavailable` (none fell back to `clear`), and HA logged `Error fetching data` once per poll.
