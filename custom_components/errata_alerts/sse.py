"""Async errata alert stream. Only aiohttp and the standard library are needed."""

from __future__ import annotations

import asyncio
import json
import random
import re
from collections.abc import AsyncIterable, AsyncIterator, Callable, Iterable
from typing import Any, NamedTuple
from urllib.parse import quote

import aiohttp

API_BASE = "https://api.errata.page/api/v1"
USER_AGENT = "errata-alerts-ha/0.1.2 (+https://github.com/ikorfale/errata-alerts-ha)"
STATES = ("clear", "uav", "missile", "uav+missile")
REGION_CODE = re.compile(r"[A-Z]{2}-[A-Z0-9]{2,3}")

Record = dict[str, Any]
_HTTP_TIMEOUT = aiohttp.ClientTimeout(total=20)
_ERRORS = (aiohttp.ClientError, OSError, ValueError, OverflowError, RecursionError)


def _region_code(record: Record) -> str:
    """Reject malformed codes before a snapshot can imply an all-clear."""
    code = record.get("region") if isinstance(record, dict) else None
    if not isinstance(code, str) or not REGION_CODE.fullmatch(code):
        raise ValueError("Invalid alert region")
    return code


class SSEEvent(NamedTuple):
    """An SSE frame. A missing id leaves the resume cursor unchanged."""

    event: str
    data: str
    id: str | None
    retry: int | None  # milliseconds


async def _lines(chunks: AsyncIterable[bytes]) -> AsyncIterator[str]:
    """Split on CR, LF or CRLF, even between chunks or UTF-8 code units."""
    pending = b""
    first = True
    skip_lf = False
    async for chunk in chunks:
        if not chunk:
            continue
        if skip_lf:
            chunk = chunk.removeprefix(b"\n")
        skip_lf = chunk.endswith(b"\r")
        chunk = chunk.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        lines = (pending + chunk).split(b"\n")
        pending = lines.pop()
        for raw in lines:
            if first:
                raw = raw.removeprefix(b"\xef\xbb\xbf")
                first = False
            yield raw.decode("utf-8", errors="replace")


async def read_events(chunks: AsyncIterable[bytes]) -> AsyncIterator[SSEEvent]:
    """Parse complete frames, including retry-only and id-only control frames."""
    event = ""
    data: list[str] = []
    event_id = retry = None
    async for line in _lines(chunks):
        if not line:
            if data or event_id is not None or retry is not None:
                yield SSEEvent(event or "message", "\n".join(data), event_id, retry)
            event, data, event_id, retry = "", [], None, None
            continue

        field, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field == "event":
            event = value
        elif field == "data":
            data.append(value)
        elif field == "id" and "\0" not in value:
            event_id = value
        elif field == "retry" and value.isascii() and value.isdecimal():
            retry = int(value)
        # Comments (including keepalives) and unknown fields have no payload.


class AlertStream:
    """Watch a set of regions on one stream until the run task is cancelled.

    Callbacks run synchronously on the event loop. on_state receives the full
    snapshot, on_change receives (region, old state, new state, raw record),
    and on_update signals updates to the local state map or its availability.
    The caller owns the HTTP session. All timeout arguments are in seconds.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        regions: Iterable[str],
        *,
        base_url: str = API_BASE,
        app_name: str = "",
        on_state: Callable[[Record], None] | None = None,
        on_change: Callable[[str, str | None, str, Record], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
        on_update: Callable[[], None] | None = None,
        retry: float = 10,
        idle_timeout: float = 60,
        poll_interval: float = 60,
        unavailable_after: float = 300,
    ) -> None:
        if isinstance(regions, str):
            regions = (regions,)
        self.regions = tuple(dict.fromkeys(regions))
        if not self.regions:
            raise ValueError("At least one region is required")
        self.states: dict[str, Record] = {}
        self.last_event_id = ""
        self.last_stream_update: str | None = None
        self.available = self.connected = False
        self._session = session
        self._base = base_url.rstrip("/")
        self._headers = {"User-Agent": f"{USER_AGENT} {app_name}".rstrip()}
        self._on_state = on_state
        self._on_change = on_change
        self._on_error = on_error
        self._on_update = on_update
        self._retry = retry
        self._timeout = aiohttp.ClientTimeout(
            total=None, connect=idle_timeout, sock_read=idle_timeout
        )
        self._poll_interval = poll_interval
        self._unavailable_after = unavailable_after
        self._expiry: asyncio.TimerHandle | None = None
        self._failures = 0
        self._source_stale = False
        self._next_poll = 0.0
        self._etag: str | None = None
        self._cached: Record | None = None
        self._use_region_path = False

    def watch(self, region: str) -> str | None:
        """Return the last known state, or None until this region has data."""
        return self.states.get(region, {}).get("state")

    def _expire(self) -> None:
        self._expiry = None
        self.available = False
        if self._on_update:
            self._on_update()

    def _disconnected(self) -> None:
        self.connected = False
        if self.available and self._expiry is None:
            self._expiry = asyncio.get_running_loop().call_later(
                self._unavailable_after, self._expire
            )

    def _updated(self) -> None:
        if self._expiry:
            self._expiry.cancel()
            self._expiry = None
        # A live connection to a server whose own data stopped is not fresh data.
        self.available = not self._source_stale
        if self.connected:
            self._failures = 0
        else:
            # A successful fallback poll also starts a fresh grace period.
            self._disconnected()
        if self._on_update:
            self._on_update()

    def _snapshot(self, snapshot: Record, *, cached: bool = False) -> None:
        active = snapshot.get("active") if isinstance(snapshot, dict) else None
        if not isinstance(active, list):
            raise aiohttp.ClientPayloadError("Missing active list")
        states = {code: {"region": code, "state": "clear"} for code in self.regions}
        for item in active:
            code = _region_code(item)
            if code in states:
                if item.get("state") not in STATES:
                    raise ValueError(f"Invalid state for {code}")
                states[code] = item.copy()
        # Never replace an alert with clear because of a broken snapshot.
        changed = states != self.states
        self.states = states
        self._source_stale = bool(snapshot.get("data_warning"))
        if self.connected:
            self.last_stream_update = snapshot.get("updated")
        self._updated()
        if self._on_state and (not cached or changed):
            self._on_state(snapshot)

    def _notice(self, notice: Record) -> None:
        """Follow the server's own word on whether its alert data is updating."""
        kind = notice.get("type") if isinstance(notice, dict) else None
        if kind not in ("data_stale", "data_fresh"):
            return
        self._source_stale = kind == "data_stale"
        if self.states:
            self._updated()

    async def _region(self, region: str) -> Record:
        if not self._use_region_path:
            async with self._session.get(
                f"{self._base}/region",
                params={"region": region},
                headers=self._headers,
                timeout=_HTTP_TIMEOUT,
            ) as response:
                if response.status != 404:
                    response.raise_for_status()
                    return await response.json()
                # Some deployments only support the path form. Remember it.
                self._use_region_path = True
        async with self._session.get(
            f"{self._base}/region/{quote(region, safe='')}",
            headers=self._headers,
            timeout=_HTTP_TIMEOUT,
        ) as response:
            response.raise_for_status()
            return await response.json()

    async def _change(self, record: Record) -> None:
        region = _region_code(record)
        if region not in self.regions:
            return
        old = self.watch(region)
        new = record.get("to")
        if new is None:
            item = await self._region(region)
            if not isinstance(item, dict) or item.get("region", region) != region:
                raise ValueError("Invalid region response")
            new = item.get("state")
        else:
            previous = self.states.get(region, {})
            item = {
                **record,
                "state": new,
                "since": record.get("since")
                or previous.get("since")
                or record.get("at"),
            }
            item.setdefault("stale", False)
        if new not in STATES:
            raise ValueError(f"Invalid state for {region}")
        self.states[region] = (
            {"region": region, "state": "clear"} if new == "clear" else item
        )
        self._updated()
        if self._on_change:
            self._on_change(region, old, new, record)

    async def _listen(self) -> None:
        headers = {**self._headers, "Accept": "text/event-stream"}
        if self.last_event_id:
            headers["Last-Event-ID"] = self.last_event_id
        async with self._session.get(
            f"{self._base}/stream",
            params={"region": ",".join(self.regions)},
            headers=headers,
            timeout=self._timeout,
        ) as response:
            response.raise_for_status()
            if response.content_type != "text/event-stream":
                raise ValueError("Expected an event stream")
            self.connected = True
            # sock_read counts bytes, including comments and partial lines.
            async for frame in read_events(response.content.iter_any()):
                if frame.retry is not None:
                    self._retry = frame.retry / 1000
                if frame.id is not None:
                    self.last_event_id = frame.id
                if frame.event == "state":
                    self._snapshot(json.loads(frame.data))
                elif frame.event in ("change", "retraction", "provisional_cleared"):
                    await self._change(json.loads(frame.data))
                elif frame.event == "notice":
                    self._notice(json.loads(frame.data))

    async def _poll(self) -> None:
        headers = self._headers.copy()
        if self._etag:
            headers["If-None-Match"] = self._etag
        async with self._session.get(
            f"{self._base}/active", headers=headers, timeout=_HTTP_TIMEOUT
        ) as response:
            if response.status == 304 and self._cached is not None:
                # Stream events may have changed the map since the last poll.
                self._snapshot(self._cached, cached=True)
                return
            response.raise_for_status()
            snapshot = await response.json()
            self._snapshot(snapshot)
            self._cached = snapshot
            self._etag = response.headers.get("ETag")

    async def _wait_for_retry(self, delay: float) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + delay
        while loop.time() < deadline:
            if loop.time() >= self._next_poll:
                self._next_poll = loop.time() + self._poll_interval
                try:
                    # A slow fallback request must not postpone a reconnect.
                    async with asyncio.timeout_at(deadline):
                        await self._poll()
                except _ERRORS as exc:
                    if self._on_error:
                        self._on_error(exc)
            await asyncio.sleep(min(deadline, self._next_poll) - loop.time())

    async def run(self) -> None:
        """Reconnect after a normal EOF or error, polling only during outages."""
        try:
            while True:
                try:
                    await self._listen()
                    delay = self._retry
                except _ERRORS as exc:
                    self._disconnected()
                    if self._on_error:
                        self._on_error(exc)
                    base = min(60, max(0.01, self._retry))
                    ceiling = min(60, base * 2 ** (self._failures + 1))
                    delay = random.uniform(max(base, ceiling / 2), ceiling)
                    self._failures = min(self._failures + 1, 16)
                else:
                    self._disconnected()
                await self._wait_for_retry(delay)
        finally:
            self.connected = False
            if self._expiry:
                self._expiry.cancel()
                self._expiry = None
            if self.available:
                self._expire()
