"""Basit asenkron olay yayın sistemi (GUI, CLI ve telefon canlı akışı için)."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Event:
    type: str  # agent_start, agent_text, tool_call, tool_result, approval, terminal_output, ...
    data: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "data": self.data, "ts": self.ts}


class EventBus:
    def __init__(self, max_queue: int = 2000) -> None:
        self._subscribers: set[asyncio.Queue[Event]] = set()
        self._max_queue = max_queue

    def subscribe(self) -> asyncio.Queue[Event]:
        q: asyncio.Queue[Event] = asyncio.Queue(maxsize=self._max_queue)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[Event]) -> None:
        self._subscribers.discard(q)

    def publish(self, type_: str, **data: Any) -> None:
        event = Event(type_, data)
        for q in list(self._subscribers):
            if q.full():  # yavaş abone: en eskiyi at
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(event)
