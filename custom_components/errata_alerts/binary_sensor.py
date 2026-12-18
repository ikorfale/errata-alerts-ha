"""Safety binary sensors for regional air alerts."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ErrataConfigEntry
from .entity import ErrataEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ErrataConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one safety sensor per selected region."""
    stream = entry.runtime_data
    async_add_entities(AlertBinarySensor(stream, code) for code in stream.regions)


class AlertBinarySensor(ErrataEntity, BinarySensorEntity):
    """Indicate any active alert."""

    _attr_device_class = BinarySensorDeviceClass.SAFETY
    _attr_translation_key = "alert"

    @property
    def is_on(self) -> bool | None:
        """Return unknown until a value for this region is available."""
        state = self._stream.watch(self._region)
        return None if state is None else state != "clear"
