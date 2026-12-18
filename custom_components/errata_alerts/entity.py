"""Common behavior for the two push entities of a region."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_UPDATE
from .sse import AlertStream


class ErrataEntity(Entity):
    """Read the current region from the shared stream without polling."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, stream: AlertStream, region: str) -> None:
        self._stream = stream
        self._region = region
        self._attr_unique_id = f"{region}_{self._attr_translation_key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, region)},
            name=region,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        """Keep the last good value only while it is still usable."""
        return self._stream.available and self._region in self._stream.states

    async def async_added_to_hass(self) -> None:
        """Subscribe for snapshots, changes and loss of availability."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_UPDATE, self.async_write_ha_state
            )
        )
