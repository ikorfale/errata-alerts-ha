"""Exercise the real config flows, platforms and stream lifecycle on loopback."""

import asyncio
import json
from functools import partial

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.selector import SelectSelector, TextSelector
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components import errata_alerts
from custom_components.errata_alerts import config_flow
from custom_components.errata_alerts.const import DOMAIN
from custom_components.errata_alerts.sse import USER_AGENT

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

REGIONS = [
    {"code": "RU-KRS", "name_en": "Kursk", "name_ru": "Курская область"},
    {"code": "RU-BEL", "name_en": "Belgorod", "name_ru": "Белгородская область"},
]


@pytest.fixture
async def api(hass, monkeypatch, socket_enabled):
    """Serve the catalog and hold each SSE connection until HA unloads it."""
    streams = asyncio.Queue()
    catalog = {"regions": REGIONS}

    async def regions(request):
        assert request.headers["User-Agent"] == USER_AGENT
        return web.json_response(catalog) if catalog else web.Response(status=503)

    async def stream(request):
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        closed = asyncio.Event()
        streams.put_nowait((request, response, closed))
        try:
            await asyncio.Event().wait()
        finally:
            closed.set()

    app = web.Application()
    app.router.add_get("/regions", regions)
    app.router.add_get("/stream", stream)
    async with TestServer(app) as server:
        url = str(server.make_url("/")).rstrip("/")
        monkeypatch.setattr(config_flow, "API_BASE", url)
        monkeypatch.setattr(
            errata_alerts,
            "AlertStream",
            partial(
                errata_alerts.AlertStream,
                base_url=url,
                retry=0.4,
                unavailable_after=0.1,
            ),
        )
        yield catalog, streams
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            await hass.config_entries.async_unload(entry.entry_id)


async def wait_state(hass, entity_id, expected):
    """Wait for the event loop to deliver a push, without a fixed delay."""
    async with asyncio.timeout(3):
        while (state := hass.states.get(entity_id)) is None or state.state != expected:
            await asyncio.sleep(0.01)
    return state


async def test_setup_push_and_options(hass, api):
    """Check both platforms, an options reload and cleanup of the old connection."""
    _, streams = api
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert flow["type"] is FlowResultType.FORM
    selector = flow["data_schema"].schema["regions"]
    assert isinstance(selector, SelectSelector)
    assert selector.config["multiple"]
    assert {option["value"] for option in selector.config["options"]} == {
        "RU-KRS",
        "RU-BEL",
    }

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"regions": ["RU-KRS", "RU-BEL"], "app_name": "my-ha"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    request, response, closed = await asyncio.wait_for(streams.get(), 3)
    assert request.query["region"] == "RU-KRS,RU-BEL"
    assert request.headers["User-Agent"] == f"{USER_AGENT} my-ha"
    assert hass.states.get("sensor.ru_krs_air_alert_kind").state == "unavailable"

    alert = {
        "region": "RU-KRS",
        "state": "uav+missile",
        "since": "2026-12-01T00:00:00Z",
        "stale": True,
        "source": "relay",
    }
    await response.write(
        f"event: state\ndata: {json.dumps({'active': [alert]})}\n\n".encode()
    )
    kind = await wait_state(hass, "sensor.ru_krs_air_alert_kind", "uav_missile")
    assert kind.attributes["device_class"] == "enum"
    assert set(kind.attributes["options"]) == {"clear", "uav", "missile", "uav_missile"}
    for key in ("region", "since", "stale", "source"):
        assert kind.attributes[key] == alert[key]
    binary = hass.states.get("binary_sensor.ru_krs_air_alert")
    assert binary.state == "on" and binary.attributes["device_class"] == "safety"
    assert hass.states.get("binary_sensor.ru_bel_air_alert").state == "off"
    assert hass.states.get("sensor.ru_bel_air_alert_kind").state == "clear"

    await response.write(
        b'id: 8\nevent: change\ndata: {"region":"RU-KRS","to":"clear"}\n\n'
    )
    clear = await wait_state(hass, "sensor.ru_krs_air_alert_kind", "clear")
    assert clear.attributes["since"] is None and clear.attributes["source"] is None
    assert clear.attributes["stale"] is False
    assert hass.states.get("binary_sensor.ru_krs_air_alert").state == "off"

    duplicate = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert duplicate["type"] is FlowResultType.ABORT
    options = await hass.config_entries.options.async_init(entry.entry_id)
    assert options["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        options["flow_id"], {"regions": ["RU-BEL"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    await asyncio.wait_for(closed.wait(), 3)
    request, _, closed = await asyncio.wait_for(streams.get(), 3)
    assert request.query["region"] == "RU-BEL"
    assert request.headers["User-Agent"] == USER_AGENT
    assert hass.states.get("sensor.ru_krs_air_alert_kind") is None
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert [device.identifiers for device in devices] == [{(DOMAIN, "RU-BEL")}]
    assert await hass.config_entries.async_unload(entry.entry_id)
    await asyncio.wait_for(closed.wait(), 3)
    assert streams.empty()


async def test_manual_fallback(hass, api):
    """A failed catalog request permits valid codes and rejects invalid input."""
    catalog, streams = api
    catalog.clear()
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert isinstance(flow["data_schema"].schema["regions"], TextSelector)
    invalid = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"regions": "RU-KRS, RU-XYZ", "app_name": "bad\nheader"}
    )
    assert invalid["errors"] == {
        "regions": "invalid_regions",
        "app_name": "invalid_app_name",
    }
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"regions": "ru-krs, UA-43  RU-KRS"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["regions"] == ["RU-KRS", "UA-43"]
    await hass.async_block_till_done()
    request, _, closed = await asyncio.wait_for(streams.get(), 3)
    assert request.query["region"] == "RU-KRS,UA-43"
    assert await hass.config_entries.async_unload(result["result"].entry_id)
    await asyncio.wait_for(closed.wait(), 3)


async def test_outage_and_recovery(hass, api):
    """Expiry affects both HA entities and a new snapshot restores both."""
    _, streams = api
    entry = MockConfigEntry(domain=DOMAIN, data={"regions": ["RU-KRS"]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    request, response, _ = await asyncio.wait_for(streams.get(), 3)
    await response.write(
        b'event: state\ndata: {"active":[{"region":"RU-KRS","state":"missile"}]}\n\n'
    )
    await wait_state(hass, "sensor.ru_krs_air_alert_kind", "missile")
    request.transport.close()  # The fake server also has no /active endpoint.
    await wait_state(hass, "binary_sensor.ru_krs_air_alert", "unavailable")
    assert hass.states.get("sensor.ru_krs_air_alert_kind").state == "unavailable"
    _, response, _ = await asyncio.wait_for(streams.get(), 3)
    await response.write(b'event: state\ndata: {"active":[]}\n\n')
    await wait_state(hass, "sensor.ru_krs_air_alert_kind", "clear")
    assert hass.states.get("binary_sensor.ru_krs_air_alert").state == "off"
