"""Exercise the stream client over loopback, without importing Home Assistant."""

import asyncio
import importlib.util
import json
import sys
import unittest
from pathlib import Path

from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

# Home Assistant's pytest plugin requires this fixture for loopback sockets.
if "pytest_socket" in sys.modules:
    import pytest

    pytestmark = pytest.mark.usefixtures("socket_enabled")

# Loading the file directly skips the integration's HA-specific __init__.py.
ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "custom_components" / "errata_alerts" / "sse.py"
spec = importlib.util.spec_from_file_location("errata_sse", PATH)
sse = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = sse
spec.loader.exec_module(sse)

ALERT = {
    "region": "RU-KRS",
    "state": "uav",
    "since": "2026-12-01T06:00:00Z",
    "stale": True,
    "source": "official",
}
SNAPSHOT = {"updated": "2026-12-01T12:34:56Z", "active": [ALERT]}


def frame(event, data, event_id=None):
    prefix = "" if event_id is None else f"id: {event_id}\n"
    return f"{prefix}event: {event}\ndata: {json.dumps(data)}\n\n".encode()


class ParserTests(unittest.IsolatedAsyncioTestCase):
    async def test_split_utf8_mixed_line_endings_and_partial_frame(self):
        async def chunks():
            data = (
                "\ufeffretry: 1234\r\r"
                ": keepalive\r\nevent: notice\r\n"
                "id: 12\nretry: -1\nid: bad\x00id\ndata: Kyiv\rdata: Київ\r\n\r\n"
                "event: change\ndata: truncated"
            ).encode()
            for byte in data:
                yield bytes([byte])

        retry, notice = [event async for event in sse.read_events(chunks())]
        self.assertEqual(retry.retry, 1234)
        self.assertEqual(notice.event, "notice")
        self.assertEqual(notice.data, "Kyiv\nКиїв")
        self.assertEqual(notice.id, "12")
        self.assertIsNone(notice.retry)


class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.connections = asyncio.Queue()
        self.snapshots = asyncio.Queue()
        self.changes = asyncio.Queue()
        self.errors = asyncio.Queue()
        self.requests = []
        self.polls = []
        self.lookups = []
        self.reject_stream = False
        self.poll_status = 503
        app = web.Application()
        app.router.add_get("/api/v1/stream", self.stream)
        app.router.add_get("/api/v1/active", self.active)
        app.router.add_get("/api/v1/region", self.region)
        app.router.add_get("/api/v1/region/{code}", self.region)
        self.server = TestServer(app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        self.session = ClientSession()
        self.addAsyncCleanup(self.session.close)

    async def stream(self, request):
        self.requests.append(request)
        if self.reject_stream:
            return web.Response(status=503)
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        close = asyncio.Event()
        self.connections.put_nowait((response, close))
        await close.wait()
        return response

    async def active(self, request):
        self.polls.append((asyncio.get_running_loop().time(), request))
        if self.poll_status == 200:
            return web.json_response(SNAPSHOT, headers={"ETag": '"alerts-1"'})
        return web.Response(status=self.poll_status)

    async def region(self, request):
        self.lookups.append(request)
        if "code" not in request.match_info:
            return web.Response(status=404)
        return web.json_response(ALERT)

    def start(self, **options):
        self.client = sse.AlertStream(
            self.session,
            ["RU-BEL", "RU-KRS"],
            base_url=str(self.server.make_url("/api/v1")),
            app_name="offline-tests",
            on_state=self.snapshots.put_nowait,
            on_change=lambda *args: self.changes.put_nowait(args),
            on_error=self.errors.put_nowait,
            **options,
        )
        self.task = asyncio.create_task(self.client.run())
        self.addAsyncCleanup(self.stop)

    async def stop(self):
        self.task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await self.task
        self.assertFalse(self.session.closed)

    async def receive(self, queue):
        return await asyncio.wait_for(queue.get(), timeout=3)

    async def test_snapshot_changes_server_close_and_resume(self):
        self.start()
        self.assertIsNone(self.client.watch("RU-KRS"))
        self.assertFalse(self.client.available)
        response, close = await self.receive(self.connections)
        request = self.requests[0]
        self.assertEqual(request.query["region"], "RU-BEL,RU-KRS")
        self.assertNotIn("Last-Event-ID", request.headers)
        self.assertIn("errata-alerts-ha/", request.headers["User-Agent"])
        self.assertIn("offline-tests", request.headers["User-Agent"])

        # The default 10 s retry would exceed receive()'s timeout.
        await response.write(b"retry: 25\n\n" + frame("state", SNAPSHOT))
        self.assertEqual(await self.receive(self.snapshots), SNAPSHOT)
        self.assertEqual(self.client.states["RU-KRS"], ALERT)
        self.assertEqual(self.client.last_stream_update, SNAPSHOT["updated"])
        self.assertEqual(self.client.watch("RU-BEL"), "clear")
        self.assertTrue(self.client.available)

        change = {"region": "RU-KRS", "from": "uav", "to": "missile", "source": "relay"}
        await response.write(frame("change", change, 41))
        self.assertEqual(
            await self.receive(self.changes), ("RU-KRS", "uav", "missile", change)
        )
        self.assertEqual(self.client.watch("RU-KRS"), "missile")
        second = {"region": "RU-BEL", "to": "uav+missile"}
        await response.write(frame("change", second, 42))
        self.assertEqual(
            await self.receive(self.changes), ("RU-BEL", "clear", "uav+missile", second)
        )
        self.assertFalse(self.polls)

        close.set()
        response, _ = await self.receive(self.connections)
        self.assertEqual(self.requests[-1].headers["Last-Event-ID"], "42")
        await response.write(
            frame("notice", {"type": "resume_gap"}) + frame("state", {"active": []})
        )
        self.assertEqual(await self.receive(self.snapshots), {"active": []})
        self.assertEqual(self.client.watch("RU-KRS"), "clear")
        self.assertEqual(self.client.watch("RU-BEL"), "clear")
        self.assertEqual(self.client.last_event_id, "42")

    async def test_server_with_stopped_data_is_unavailable_until_fresh(self):
        self.start()
        response, close = await self.receive(self.connections)
        await response.write(b"retry: 25\n\n" + frame("state", SNAPSHOT))
        await self.receive(self.snapshots)
        self.assertTrue(self.client.available)

        # The connection stays up, but the server says its own data stopped.
        change = {"region": "RU-BEL", "to": "uav"}
        await response.write(
            frame("notice", {"type": "data_stale"}) + frame("change", change, 7)
        )
        await self.receive(self.changes)
        self.assertFalse(self.client.available)
        self.assertEqual(self.client.watch("RU-KRS"), "uav")

        # An unrelated notice changes nothing; data_fresh restores the sensors.
        change = {"region": "RU-BEL", "to": "clear"}
        await response.write(
            frame("notice", {"type": "resume_gap"})
            + frame("change", {"region": "RU-BEL", "to": "missile"}, 8)
        )
        await self.receive(self.changes)
        self.assertFalse(self.client.available)
        await response.write(
            frame("notice", {"type": "data_fresh"}) + frame("change", change, 9)
        )
        await self.receive(self.changes)
        self.assertTrue(self.client.available)

        # After a reconnect the snapshot itself says whether the data is old.
        close.set()
        response, close = await self.receive(self.connections)
        warned = {**SNAPSHOT, "data_warning": {"code": "collector_stopped"}}
        await response.write(frame("state", warned))
        await self.receive(self.snapshots)
        self.assertFalse(self.client.available)
        close.set()
        response, _ = await self.receive(self.connections)
        await response.write(frame("state", SNAPSHOT))
        await self.receive(self.snapshots)
        self.assertTrue(self.client.available)

    async def test_retraction_and_provisional_clear(self):
        self.start()
        response, _ = await self.receive(self.connections)
        await response.write(frame("state", SNAPSHOT))
        await self.receive(self.snapshots)
        correction = {"region": "RU-KRS", "to": "clear"}
        await response.write(frame("retraction", correction, 55))
        self.assertEqual(
            (await self.receive(self.changes))[:3], ("RU-KRS", "uav", "clear")
        )
        self.assertFalse(self.lookups)
        await response.write(frame("provisional_cleared", {"region": "RU-KRS"}, 56))
        self.assertEqual(
            (await self.receive(self.changes))[:3], ("RU-KRS", "clear", "uav")
        )
        query, path = self.lookups
        self.assertEqual(query.query["region"], "RU-KRS")
        self.assertEqual(path.match_info["code"], "RU-KRS")
        self.assertEqual(
            path.headers["User-Agent"], self.requests[0].headers["User-Agent"]
        )
        self.assertEqual(self.client.states["RU-KRS"], ALERT)

    async def test_keepalive_bytes_reset_timeout_then_silence_reconnects(self):
        self.start(idle_timeout=0.2, retry=0.01)
        response, _ = await self.receive(self.connections)
        await response.write(frame("state", SNAPSHOT))
        await self.receive(self.snapshots)
        # Spend longer than the timeout on a single comment, with no complete event.
        for part in (b":", b" keep", b"alive", b"\n", b"\n"):
            await asyncio.sleep(0.05)
            await response.write(part)
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(self.polls)
        self.assertIsInstance(await self.receive(self.errors), TimeoutError)
        await self.receive(self.connections)
        self.assertEqual(len(self.requests), 2)

    async def test_503_conditional_polling_and_stream_recovery(self):
        self.reject_stream = True
        self.poll_status = 200
        self.start(retry=0.01, poll_interval=0.25)
        self.assertEqual(await self.receive(self.snapshots), SNAPSHOT)
        self.assertTrue(self.client.available)
        self.assertIsNone(self.client.last_stream_update)
        self.assertFalse(self.client.connected)
        self.assertEqual(self.client.watch("RU-KRS"), "uav")
        self.poll_status = 304
        async with asyncio.timeout(3):
            while len(self.polls) < 2:
                await asyncio.sleep(0.01)
        self.reject_stream = False
        (first, request), (second, conditional) = self.polls
        self.assertNotIn("If-None-Match", request.headers)
        self.assertEqual(
            request.headers["User-Agent"], self.requests[0].headers["User-Agent"]
        )
        self.assertEqual(conditional.headers["If-None-Match"], '"alerts-1"')
        self.assertGreaterEqual(second - first, 0.23)
        response, _ = await self.receive(self.connections)
        self.assertGreater(len(self.requests), 2)
        self.assertEqual(self.client.watch("RU-KRS"), "uav")
        await response.write(frame("state", {"active": []}))
        self.assertEqual(await self.receive(self.snapshots), {"active": []})
        self.assertEqual(self.client.watch("RU-KRS"), "clear")
        poll_count = len(self.polls)
        await asyncio.sleep(0.3)
        self.assertEqual(len(self.polls), poll_count)

    async def test_failed_poll_does_not_clear_an_alert(self):
        updates = asyncio.Queue()
        self.start(
            retry=0.5,
            unavailable_after=0.15,
            on_update=lambda: updates.put_nowait(self.client.available),
        )
        response, close = await self.receive(self.connections)
        await response.write(frame("state", SNAPSHOT))
        self.assertTrue(await self.receive(updates))
        self.reject_stream = True
        close.set()
        await self.receive(self.errors)
        self.assertTrue(self.client.available)
        self.assertFalse(await self.receive(updates))
        self.assertEqual(self.client.watch("RU-KRS"), "uav")

    async def test_invalid_snapshot_does_not_report_a_false_clear(self):
        self.start()
        response, _ = await self.receive(self.connections)
        await response.write(frame("state", SNAPSHOT))
        await self.receive(self.snapshots)
        await response.write(frame("state", {"active": [{"region": "RU-BEL"}]}))
        self.assertIsInstance(await self.receive(self.errors), ValueError)
        self.assertEqual(self.client.watch("RU-KRS"), "uav")
        self.assertTrue(self.snapshots.empty())
