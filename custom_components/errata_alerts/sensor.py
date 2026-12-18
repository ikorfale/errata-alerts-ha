"""Enum sensors for the kind of regional air alert."""

from typing import Any, ClassVar

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ErrataConfigEntry
from .entity import ErrataEntity
from .sse import STATES


def ha_state(api_state: str | None) -> str | None:
    """Map an API state to a valid Home Assistant enum option (no "+")."""
    return None if api_state is None else api_state.replace("+", "_")


OPTIONS = [ha_state(s) for s in STATES]

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ErrataConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one alert kind sensor per selected region."""
    stream = entry.runtime_data
    async_add_entities(AlertKindSensor(stream, code) for code in stream.regions)


class AlertKindSensor(ErrataEntity, SensorEntity):
    """Expose the API state and details of an active alert."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar[list[str]] = OPTIONS
    _attr_translation_key = "alert_kind"
    _attr_icon = "mdi:shield-alert-outline"

    @property
    def native_value(self) -> str | None:
        """Return the state code for use in automations."""
        return ha_state(self._stream.watch(self._region))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Keep the same attributes as the YAML package."""
        item = self._stream.states.get(self._region, {})
        return {
            "region": self._region,
            "since": item.get("since"),
            "stale": item.get("stale", False),
            "source": item.get("source"),
        }
