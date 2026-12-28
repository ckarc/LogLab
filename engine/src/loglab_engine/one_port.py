# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""``http://`` and ``https://`` at the same address and port.

A TLS connection always opens with the byte 0x16, and an HTTP request never
does, so the first byte says which one a client is speaking. Sharing the port
means ``https://`` needs no second port opened in a firewall, and that Station
Agents and bookmarks that use ``http://`` keep working.
"""

from __future__ import annotations

import asyncio
import logging
import socket
from typing import TYPE_CHECKING, Any, Final, override

from uvicorn.protocols.http.auto import AutoHTTPProtocol

if TYPE_CHECKING:
    import ssl
    from collections.abc import Callable

    from uvicorn.server import ServerState

TLS_HANDSHAKE: Final = b"\x16"
FIRST_BYTE_SECONDS: Final = 60.0  # browsers open spare connections and may never use them
_log = logging.getLogger("uvicorn.error")


def http_and_https(context_for: Callable[[str], ssl.SSLContext]) -> type[asyncio.Protocol]:
    """The protocol to give uvicorn as ``http``.

    ``context_for`` gives the TLS settings for the local address a connection
    arrived at.
    """

    class HttpOrHttps(_FirstByte):
        _context_for = staticmethod(context_for)

    return HttpOrHttps


class _FirstByte(asyncio.Protocol):
    """Holds a new connection until its first byte, then hands it to uvicorn."""

    _context_for: Callable[[str], ssl.SSLContext]

    def __init__(self, **uvicorn: Any) -> None:  # noqa: ANN401 - uvicorn's own arguments
        self._uvicorn = uvicorn
        self._state: ServerState = uvicorn["server_state"]
        self._transport: asyncio.Transport | None = None
        self._task: asyncio.Task[None] | None = None
        # What TLS delivers before uvicorn has the connection.
        self._early = bytearray()

    @override
    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        assert isinstance(transport, asyncio.Transport)  # noqa: S101 - TCP servers give these
        transport.pause_reading()  # the first byte stays in the socket, for TLS to read
        self._transport = transport
        # uvicorn closes every connection it knows of when it stops.
        self._state.connections.add(self)  # type: ignore[arg-type]
        self._task = asyncio.get_running_loop().create_task(self._begin(transport))

    @override
    def data_received(self, data: bytes) -> None:
        self._early += data

    @override
    def connection_lost(self, exc: Exception | None) -> None:
        self._state.connections.discard(self)
        if self._task is not None:
            self._task.cancel()

    def shutdown(self) -> None:
        """Uvicorn is stopping: let the connection go."""
        self._state.connections.discard(self)
        if self._transport is not None:
            self._transport.abort()

    async def _begin(self, transport: asyncio.Transport) -> None:
        loop = asyncio.get_running_loop()
        begun = False
        try:
            async with asyncio.timeout(FIRST_BYTE_SECONDS):
                first = await _peek(transport)
            if first == TLS_HANDSHAKE:
                context = self._context_for(transport.get_extra_info("sockname")[0])
                secured = await loop.start_tls(transport, self, context, server_side=True)
                if secured is None:
                    return
                transport = secured
            begun = True
        except OSError as error:
            # Gone, silent too long, or a browser that does not trust the certificate.
            _log.debug("connection dropped before a request: %s", error)
            return
        finally:
            if not begun:
                self._state.connections.discard(self)
                transport.abort()
        self._hand_over(transport)

    def _hand_over(self, transport: asyncio.Transport) -> None:
        self._state.connections.discard(self)
        if transport.is_closing():
            return
        real = AutoHTTPProtocol(**self._uvicorn)
        transport.set_protocol(real)
        real.connection_made(transport)
        if self._early:
            real.data_received(bytes(self._early))
        if transport is self._transport:  # plain HTTP: still paused, its first byte unread
            transport.resume_reading()


async def _peek(transport: asyncio.Transport) -> bytes:
    """The connection's first byte, left in place; empty if it closed without one."""
    loop = asyncio.get_running_loop()
    # A second handle on the same socket: asyncio lets nobody else read its own.
    with transport.get_extra_info("socket").dup() as handle:
        arrived: asyncio.Future[None] = loop.create_future()

        def ready() -> None:
            if not arrived.done():
                arrived.set_result(None)

        loop.add_reader(handle.fileno(), ready)
        try:
            await arrived
        finally:
            loop.remove_reader(handle.fileno())
        try:
            first: bytes = handle.recv(1, socket.MSG_PEEK)
        except BlockingIOError:  # woken for nothing; reading goes on as plain HTTP
            first = b""
        return first
