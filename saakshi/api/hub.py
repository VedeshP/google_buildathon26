"""In-process fan-out of run events to SSE subscribers.

One API instance (Cloud Run max-instances=1 for the demo) keeps this simple; events
are also persisted, so a reconnecting client replays history first.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict

from saakshi.store.models import RunEvent

ALL = "*"


class Hub:
    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue]] = defaultdict(set)

    def subscribe(self, run_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subs[run_id].add(q)
        return q

    def unsubscribe(self, run_id: str, q: asyncio.Queue) -> None:
        self._subs[run_id].discard(q)

    def publish(self, ev: RunEvent) -> None:
        for key in (ev.run_id, ALL):
            for q in list(self._subs.get(key, ())):
                try:
                    q.put_nowait(ev)
                except asyncio.QueueFull:
                    pass
