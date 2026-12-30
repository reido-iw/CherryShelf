"""Connecting the way browsers do.

A site often has several addresses, and one of them can be dead for some networks. Python tries them one
after the other and waits 21 seconds (Windows) for a dead one. Here the next address is tried after a
quarter of a second, and the first one that answers is used."""

import select
import socket
import time

NEXT_AFTER = 0.25
_plain = socket.create_connection
_DEFAULT = socket._GLOBAL_DEFAULT_TIMEOUT


def create_connection(address, timeout=_DEFAULT, source_address=None, **more):
    found = [] if source_address else socket.getaddrinfo(address[0], address[1], 0, socket.SOCK_STREAM)
    if len(found) < 2:
        return _plain(address, timeout, source_address, **more)
    limit = socket.getdefaulttimeout() if timeout is _DEFAULT else timeout
    end = time.monotonic() + (30 if limit is None else limit)
    waiting, error = [], None
    try:
        while True:
            if found:
                family, kind, proto, _, place = found.pop(0)
                try:
                    sock = socket.socket(family, kind, proto)
                    waiting.append(sock)
                    sock.setblocking(False)
                    sock.connect_ex(place)
                except OSError as exc:  # no IPv6 here, for example
                    error = exc
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError("timed out")
            if waiting:
                _, ready, failed = select.select([], waiting, waiting, min(left, NEXT_AFTER) if found else left)
                for sock in {*ready, *failed}:
                    code = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                    if sock in ready and not code:
                        waiting.remove(sock)
                        sock.settimeout(limit)
                        return sock
                    error = OSError(code, "接続できませんでした")
                    waiting.remove(sock)
                    sock.close()
            if not waiting and not found:
                raise error or TimeoutError("timed out")
    finally:
        for sock in waiting:
            sock.close()


def install() -> None:
    """For every connection of this program (urllib asks for socket.create_connection each time)."""
    socket.create_connection = create_connection
