"""Set up or change the regions monitored by Errata Alerts."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol
from aiohttp import ClientError, ClientTimeout
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .const import CONF_APP_NAME, CONF_REGIONS, DOMAIN
from .sse import API_BASE, REGION_CODE, USER_AGENT

# https://api.errata.page/docs/#codes (CC BY 4.0). Only used offline, since
# a mistyped code missing from an active snapshot could appear to be clear.
# fmt: off
_FALLBACK_CODES = {
    "RU-AD", "RU-AL", "RU-ALT", "RU-AMU", "RU-ARK", "RU-AST", "RU-BA", "RU-BEL",
    "RU-BRY", "RU-BU", "RU-CE", "RU-CHE", "RU-CHU", "RU-CU", "RU-DA", "RU-IN",
    "RU-IRK", "RU-IVA", "RU-KAM", "RU-KB", "RU-KC", "RU-KDA", "RU-KEM", "RU-KGD",
    "RU-KGN", "RU-KHA", "RU-KHM", "RU-KIR", "RU-KK", "RU-KL", "RU-KLU", "RU-KO",
    "RU-KOS", "RU-KR", "RU-KRS", "RU-KYA", "RU-LEN", "RU-LIP", "RU-MAG", "RU-ME",
    "RU-MO", "RU-MOS", "RU-MOW", "RU-MUR", "RU-NEN", "RU-NGR", "RU-NIZ", "RU-NVS",
    "RU-OMS", "RU-ORE", "RU-ORL", "RU-PER", "RU-PNZ", "RU-PRI", "RU-PSK", "RU-ROS",
    "RU-RYA", "RU-SA", "RU-SAK", "RU-SAM", "RU-SAR", "RU-SE", "RU-SMO", "RU-SPE",
    "RU-STA", "RU-SVE", "RU-TA", "RU-TAM", "RU-TOM", "RU-TUL", "RU-TVE", "RU-TY",
    "RU-TYU", "RU-UD", "RU-ULY", "RU-VGG", "RU-VLA", "RU-VLG", "RU-VOR", "RU-YAN",
    "RU-YAR", "RU-YEV", "RU-ZAB", "UA-40", "UA-43",
}
# fmt: on
_ALIASES = {"RU-CR": "UA-43", "RU-SEV": "UA-40"}


async def _async_region_choices(hass: HomeAssistant) -> dict[str, str]:
    """Return localized labels by code, or an empty mapping for manual input."""
    try:
        async with async_get_clientsession(hass).get(
            f"{API_BASE}/regions",
            headers={"User-Agent": USER_AGENT},
            timeout=ClientTimeout(total=10),
        ) as response:
            response.raise_for_status()
            payload = await response.json()
    except (ClientError, OSError, ValueError):
        return {}

    if not isinstance(payload, dict) or not isinstance(payload.get("regions"), list):
        return {}

    name_key = "name_ru" if hass.config.language == "ru" else "name_en"
    choices = {}
    for region in payload["regions"]:
        if not isinstance(region, dict):
            continue
        code = region.get("code")
        if not isinstance(code, str) or not REGION_CODE.fullmatch(code):
            continue
        name = region.get(name_key) or region.get("name_en") or region.get("name_ru")
        choices[code] = f"{name} ({code})" if isinstance(name, str) and name else code
    return choices


def _normalize_regions(value: str | list[str]) -> list[str]:
    """Accept comma- or whitespace-separated codes when the catalog is offline."""
    if isinstance(value, str):
        value = re.split(r"[,\s]+", value.upper())
    return list(dict.fromkeys(_ALIASES.get(code, code) for code in value if code))


async def _async_region_step(
    flow: ErrataConfigFlow | ErrataOptionsFlow,
    user_input: dict[str, Any] | None,
    entry: ConfigEntry | None = None,
) -> ConfigFlowResult:
    """Use the same form for setup and options, fetching the catalog once per flow."""
    if flow.choices is None:
        flow.choices = await _async_region_choices(flow.hass)
    current = {**entry.data, **entry.options} if entry is not None else {}
    selected = current.get(CONF_REGIONS, [])
    errors = {}
    if user_input is not None:
        codes = _normalize_regions(user_input[CONF_REGIONS])
        allowed = set(flow.choices or _FALLBACK_CODES).union(selected)
        if not codes or not allowed.issuperset(codes):
            errors[CONF_REGIONS] = "invalid_regions"
        app_name = user_input.get(CONF_APP_NAME, "")
        if not app_name.isascii() or not app_name.isprintable():
            errors[CONF_APP_NAME] = "invalid_app_name"
        if not errors:
            app_name = app_name.strip()
            data: dict[str, Any] = {CONF_REGIONS: codes}
            if app_name or entry is not None:
                data[CONF_APP_NAME] = app_name
            return flow.async_create_entry(
                title="Errata Alerts" if entry is None else "", data=data
            )

    regions: SelectSelector | TextSelector
    if flow.choices:
        # Preserve manually entered regions even if the catalog has changed.
        for code in selected:
            flow.choices.setdefault(code, code)
        regions = SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value=code, label=label)
                    for code, label in flow.choices.items()
                ],
                multiple=True,
                mode=SelectSelectorMode.DROPDOWN,
                sort=True,
            )
        )
    else:
        regions = TextSelector()
        if selected:
            current[CONF_REGIONS] = ", ".join(selected)

    schema = vol.Schema(
        {
            vol.Required(CONF_REGIONS): regions,
            vol.Optional(CONF_APP_NAME): TextSelector(),
        }
    )
    return flow.async_show_form(
        step_id="user" if entry is None else "init",
        data_schema=flow.add_suggested_values_to_schema(schema, user_input or current),
        errors=errors,
    )


class ErrataConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure the single stream shared by all monitored regions."""

    VERSION = 1
    choices: dict[str, str] | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select the initial regions."""
        return await _async_region_step(self, user_input)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ErrataOptionsFlow:
        """Return the options flow."""
        return ErrataOptionsFlow()


class ErrataOptionsFlow(OptionsFlowWithReload):
    """Reload the stream and entities when options change."""

    choices: dict[str, str] | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the current regions."""
        return await _async_region_step(self, user_input, self.config_entry)
