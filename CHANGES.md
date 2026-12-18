# Changes

## Unreleased

- User-Agent now carries the manifest version (0.1.1 release still sends 0.1.0).

## 0.1.1 — 2026-12-18

- **Breaking for the integration only:** the enum sensor state `uav+missile` is now
  `uav_missile`. Home Assistant translation keys cannot contain `+`, and hassfest
  rejected the integration. Update automations that match `uav+missile`. The API and
  the YAML package (Option B) keep `uav+missile`.
- CI now runs the HACS action and hassfest on every push and weekly.

## 0.1.0 — 2026-12-18

- Added **Errata Alerts** as a HACS custom integration. Setup and options support
  English and Russian, a region picker, manual codes when the catalog is offline,
  and an optional application name in the User-Agent.
- Added a shared Server-Sent Events client with per-region state, callbacks, replay
  using `Last-Event-ID`, correction handling, idle detection, and retry backoff.
  Conditional polling runs only while the stream is down.
- Added a safety binary sensor and an enum sensor for each region. They expose
  availability separately from alert state and keep the last reading for up to
  five minutes during an outage. Changing the selection retires old devices
  and restarts the stream.
- Kept the built-in REST and template package as Option B. Updated the generator
  and example to identify the repository in the User-Agent. Documented migration
  and the differing entity IDs.
- Added loopback tests, Home Assistant integration tests, offline CI, HACS metadata
  and an icon. Added `./boot_test.sh --integration` for an opt-in live boot in a
  temporary configuration. See [TESTING.md](TESTING.md) for results.
