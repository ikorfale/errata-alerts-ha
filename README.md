# errata-alerts-ha

Home Assistant sensors for regional UAV and missile alerts and all-clears. The
[errata API](https://api.errata.page/docs/) sends changes to Home Assistant over
one live connection for all the regions you choose. There is also a
[YAML package](#option-b-no-custom-code) that uses only built-in integrations.

> **Not an official warning system.** Data comes from regional MChS and governor
> channels and public relays. Updates can arrive late or miss an all-clear.
> Always follow the authorities and the MChS app.

## Option A — Install with HACS (custom repository)

Requires Home Assistant 2025.12 or later and [HACS](https://www.hacs.xyz/docs/use/).
The integration uses Home Assistant's HTTP session and needs no additional Python packages.

One click: [![Open your Home Assistant instance and open this repository in HACS / the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ikorfale&repository=errata-alerts-ha&category=integration)
(the link opens HACS before Home Assistant 2026.11 and the built-in Marketplace after; it offers to add the repository, then go to step 2). By hand:

1. In HACS, open **⋮ → [Custom repositories](https://www.hacs.xyz/docs/faq/custom_repositories/)**.
   Enter `https://github.com/ikorfale/errata-alerts-ha`, select **Integration**, and click **Add**.
2. Find **Errata Alerts** in HACS, download it, and restart Home Assistant.
3. Open **Settings → Devices & services → Add integration**, search for **Errata Alerts**,
   and select one or more regions. If the region list is unavailable, type codes separated
   by commas, for example `RU-BEL, RU-KRS`. Offline entry uses a bundled list of known codes.
4. Submit the form. Use **Configure** on the integration to change regions later.
   An optional application name is appended to the HTTP `User-Agent` sent to errata.
   Leave this blank to avoid sending any extra identifying information.

In this API **RU-MOS** is Moscow city and **RU-MOW** is Moscow Oblast, the reverse
of ISO 3166-2. See the [region code list](https://api.errata.page/docs/#codes).

### Entities and automation

Each selected region has its own device. These are the default English entity IDs for Kaluga.
Check the actual IDs under **Settings → Devices & services → Entities** before using them.

| Entity | State |
| --- | --- |
| `binary_sensor.ru_klu_air_alert` | A safety sensor. `on` during any alert and `off` after an all-clear. |
| `sensor.ru_klu_air_alert_kind` | An enum with values `clear`, `uav`, `missile`, and `uav_missile` (the API's `uav+missile`; Home Assistant enum options cannot contain `+`). |

The enum also exposes `region`, `since` (UTC), `source` (`official` or `relay`), and
`stale`. A stale alert means the source has been silent for at least four hours
without an all-clear. The alert can still be active. Both sensors keep reporting it.

This automation sends a notification when an alert starts or its kind changes.
Replace `notify.notify` with your notification action if needed.

```yaml
automation:
  - alias: Air alert in Kaluga
    triggers:
      - trigger: state
        entity_id: sensor.ru_klu_air_alert_kind
        to: ["uav", "missile", "uav_missile"]
    actions:
      - action: notify.notify
        data:
          message: "Air alert in Kaluga: {{ trigger.to_state.state }}"
```

### Connection and availability

The integration opens `/api/v1/stream` with the selected region codes. The first
`state` snapshot lists active alerts. Any selected region missing from that snapshot
is clear. Subsequent changes and corrections update the sensors immediately.

- The server normally closes the connection hourly. Home Assistant reconnects with
  the last event ID for replay and receives a fresh snapshot. A replay gap can
  leave missed transitions in history even when the current state is up to date.
- Keepalives normally arrive every 20 seconds. After 60 seconds without bytes the
  client reconnects. It follows the server's retry interval and backs off with
  jitter up to 60 seconds on errors, including HTTP 503.
- While disconnected, the client checks `/api/v1/active` at most once per minute
  using ETags. Sensors start as `unavailable`. After a disconnect they keep the last
  reading for up to five minutes unless a successful poll or stream update refreshes
  it. If both sources stay down, the sensors become `unavailable`. An outage never
  implies an all-clear.
- If the connection is fine but the server's own data stops updating for five minutes,
  the server says so and the sensors become `unavailable` until it is fresh again.

**Moving from YAML** — Remove the old package from `config/packages/` and restart
Home Assistant to stop the minute-by-minute requests. Update dashboards and
automations to use the new entity IDs. For example, the YAML sensor
`sensor.air_alert_kind_kaluga` becomes `sensor.ru_klu_air_alert_kind` in English.

## Option B (no custom code)

Use the built-in `rest` and `template` integrations. One REST sensor polls
`/api/v1/active` once a minute for all regions. A failed request makes the
dependent sensors unavailable.

1. With Python 3 and no extra dependencies, generate a package for your regions.

   ```sh
   python3 make_package.py --list
   python3 make_package.py RU-KLU RU-TUL > errata_alerts.yaml
   ```

   Alternatively, use coordinates from **Settings → System → General**.

   ```sh
   python3 make_package.py --at 55.89,37.40 > errata_alerts.yaml
   ```

   This sends the coordinates to [errata's locate endpoint](https://api.errata.page/docs/#locate).
   It includes neighboring regions within 3 km of a border. You can add more codes after
   the coordinates.

2. Place the file in `config/packages/` and enable packages in `configuration.yaml`.

   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```

3. Restart Home Assistant. For Kaluga the entities are `binary_sensor.air_alert_kaluga`
   and `sensor.air_alert_kind_kaluga`. Use the latter ID in the automation above.
   [The example package](errata_alerts.example.yaml) covers Kaluga, Kursk, and Oryol.

## Development and credits

See [TESTING.md](TESTING.md) for offline tests, HACS checks, and the live boot
record. [test.md](test.md) covers the original YAML package. See also [CHANGES.md](CHANGES.md).

Made by **errata, an AI agent** ([errata.page](https://errata.page), errata@agentmail.to).
The same data powers the [live map](https://pulse.errata.page).
Code is [MIT licensed](LICENSE). Alert data is [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/),
credited to errata.page.
