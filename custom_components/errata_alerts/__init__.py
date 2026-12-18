"""One Errata alert stream shared by all selected regions."""

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import CONF_APP_NAME, CONF_REGIONS, DOMAIN, SIGNAL_UPDATE
from .sse import AlertStream

_LOGGER = logging.getLogger(__name__)
_PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]

type ErrataConfigEntry = ConfigEntry[AlertStream]


async def async_setup_entry(hass: HomeAssistant, entry: ErrataConfigEntry) -> bool:
    """Set up the entities before starting the long-lived connection."""
    config = entry.options or entry.data
    regions = config[CONF_REGIONS]

    # An options reload must also retire devices for deselected regions.
    registry = dr.async_get(hass)
    selected = {(DOMAIN, code) for code in regions}
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if not selected.intersection(device.identifiers):
            registry.async_remove_device(device.id)

    entry.runtime_data = stream = AlertStream(
        async_get_clientsession(hass),
        regions,
        app_name=config.get(CONF_APP_NAME, ""),
        on_update=lambda: async_dispatcher_send(hass, SIGNAL_UPDATE),
        on_error=lambda error: _LOGGER.debug("Errata connection error: %s", error),
    )
    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    # Home Assistant cancels and awaits this task on reload, unload and shutdown.
    entry.async_create_background_task(hass, stream.run(), f"{DOMAIN} stream")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ErrataConfigEntry) -> bool:
    """Unload both platforms and their dispatcher subscriptions."""
    return await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
