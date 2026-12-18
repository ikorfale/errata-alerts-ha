"""Opt-in smoke test. Boot a real Home Assistant with a temporary config."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType

from homeassistant import bootstrap, config_entries
from homeassistant.const import __version__
from homeassistant.runner import RuntimeConfig, create_event_loop

DOMAIN = "errata_alerts"
REGIONS = ["RU-BEL", "RU-KRS", "RU-KLU"]


def prepare(directory: Path) -> None:
    """Preconfigure the entry so this test needs only one live stream."""
    (directory / "configuration.yaml").write_text(
        "homeassistant:\n  time_zone: UTC\n"
        "http:\n  server_host: 127.0.0.1\n  server_port: 18347\n"
    )
    (directory / "custom_components").symlink_to(
        Path(__file__).resolve().parents[1] / "custom_components"
    )
    entry = config_entries.ConfigEntry(
        domain=DOMAIN,
        title="Errata Alerts",
        version=1,
        minor_version=1,
        source=config_entries.SOURCE_USER,
        data={"regions": REGIONS, "app_name": "boot-test"},
        discovery_keys=MappingProxyType({}),
        options={},
        unique_id=None,
        subentries_data=None,
    )
    storage = directory / ".storage"
    storage.mkdir()
    key = config_entries.STORAGE_KEY
    (storage / key).write_text(
        json.dumps(
            {
                "key": key,
                "version": config_entries.STORAGE_VERSION,
                "minor_version": config_entries.STORAGE_VERSION_MINOR,
                "data": {"entries": [entry.as_dict()]},
            }
        )
    )


async def boot(directory: str) -> None:
    """Require a parsed SSE state event and both working entities per region."""
    hass = await bootstrap.async_setup_hass(RuntimeConfig(config_dir=directory))
    assert hass is not None
    try:
        await hass.async_start()
        (entry,) = hass.config_entries.async_loaded_entries(DOMAIN)
        stream = entry.runtime_data
        print(f"Home Assistant {__version__} {hass.state}, {DOMAIN} {entry.state}")
        await asyncio.sleep(30)
        assert stream.last_stream_update, "No SSE state event in 30 seconds"
        print(f"event: state  updated={stream.last_stream_update}")
        print(f"After 30 s: connected={stream.connected} available={stream.available}")
        assert stream.connected and stream.available
        for code in REGIONS:
            slug = code.lower().replace("-", "_")
            binary = hass.states.get(f"binary_sensor.{slug}_air_alert")
            kind = hass.states.get(f"sensor.{slug}_air_alert_kind")
            assert kind.state == stream.watch(code)
            assert binary.state == ("off" if kind.state == "clear" else "on")
            attrs = {k: kind.attributes[k] for k in ("since", "stale", "source")}
            print(f"{binary.entity_id} = {binary.state}")
            print(f"{kind.entity_id} = {kind.state} {json.dumps(attrs)}")
    finally:
        await hass.async_stop()
        print(f"Home Assistant {hass.state}")


async def main() -> None:
    config = TemporaryDirectory()
    try:
        prepare(Path(config.name))
        await boot(config.name)
    finally:
        await asyncio.to_thread(config.cleanup)


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=create_event_loop)
