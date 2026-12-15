"""Fan-out of live events to dashboard SSE subscribers."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Iterator


class Broadcaster:
    def __init__(self):
        self._queues: set[asyncio.Queue] = set()
        self.closed = False

    def close(self) -> None:
        """Wake every listener with None so open SSE streams can end before shutdown."""
        self.closed = True
        for q in list(self._queues):
            q.put_nowait(None)

    def publish(self, event: dict) -> None:
        for q in list(self._queues):
            q.put_nowait(event)

    @contextlib.contextmanager
    def listen(self) -> Iterator[asyncio.Queue]:
        q: asyncio.Queue = asyncio.Queue()
        self._queues.add(q)
        try:
            yield q
        finally:
            self._queues.discard(q)
