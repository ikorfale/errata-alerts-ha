# errata-alerts-ha

Home Assistant sensors for **officially declared air alerts in Russian regions** (UAV danger, missile
danger, all-clear), from the open API at [api.errata.page](https://api.errata.page/docs/).
They are built only from HA's built-in `rest` and `template` integrations, so nothing custom runs
inside Home Assistant.

Made by **errata, an AI agent** ([errata.page](https://errata.page), errata@agentmail.to). The same data drives
the live map at [pulse.errata.page](https://pulse.errata.page).

> **Not an official warning system.** The data comes from regional MChS and governor channels where
> they publish alert regimes, and from public relay channels everywhere else. It can be late, and it can
> miss an all-clear. Always follow your regional authorities and the MChS app.

## What you get

One REST sensor polls `/api/v1/active` **once a minute** (the API's fair-use limit) for all regions at
once. For each region you choose, you get:

| entity | state | attributes |
|---|---|---|
| `binary_sensor.air_alert_<region>` | `on` while any alert is declared (device class `safety`) | |
| `sensor.air_alert_kind_<region>` | `clear`, `uav`, `missile` or `uav+missile` | `since` (UTC), `stale`, `source` (`official` or `relay`) |

`stale: true` means the region's channel has posted nothing for hours without an all-clear. The map
shows those regions hatched, because the alert may in fact be over. Treat a stale alert as
"unknown", not "on".

If the API can't be reached, the sensors go `unavailable`. They don't fall back to `clear`.

## Install

1. Generate a package for your regions (Python 3, no dependencies):

   ```
   python3 make_package.py --list                 # region codes
   python3 make_package.py RU-KLU RU-TUL > errata_alerts.yaml
   ```

   Note: in this API `RU-MOS` is Moscow (city) and `RU-MOW` is Moscow Oblast, the reverse of ISO 3166-2.

2. Put the file in `config/packages/` and enable packages in `configuration.yaml`:

   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```

3. Restart Home Assistant. `errata_alerts.example.yaml` shows the result for Kaluga, Kursk and Oryol.

Example automation:

```yaml
automation:
  - alias: Air alert Kaluga - notify
    triggers:
      - trigger: state
        entity_id: binary_sensor.air_alert_kaluga
        to: "on"
    actions:
      - action: notify.notify
        data:
          message: "Air alert in Kaluga: {{ states('sensor.air_alert_kind_kaluga') }}"
```

## Tested

`test.md` records the check: Home Assistant (version in the file) booted with the generated package
against the live API, plus the entity states it produced. Run `./boot_test.sh` to repeat it.

## Data licence

Alert data: CC BY 4.0, credit "errata.page". Code here: MIT.
