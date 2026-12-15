"""Fan-out of live events to dashboard SSE subscribers."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator


class Broadcaster:
    def __init__(self):
        self._queues: set[asyncio.Queue] = set()

    def publish(self, event: dict) -> None:
        for q in list(self._queues):
            q.put_nowait(event)

    async def subscribe(self) -> AsyncIterator[dict]:
        q: asyncio.Queue = asyncio.Queue()
        self._queues.add(q)
        try:
            while True:
                yield await q.get()
        finally:
            self._queues.discard(q)
