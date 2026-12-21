from __future__ import annotations

import asyncio
import threading
from typing import Any


class CrmEventHub:
    """Process-local fanout for low-latency CRM WebSocket subscribers."""

    def __init__(self, queue_size: int = 500) -> None:
        self._queue_size = queue_size
        self._lock = threading.Lock()
        self._subscribers: set[tuple[int, asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = set()

    def subscribe(self, connection_id: int) -> asyncio.Queue[dict[str, Any]]:
        loop = asyncio.get_running_loop()
        subscriber: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=self._queue_size)
        with self._lock:
            self._subscribers.add((connection_id, loop, subscriber))
        return subscriber

    def subscriber_count(self, connection_id: int | None = None) -> int:
        with self._lock:
            if connection_id is None:
                return len(self._subscribers)
            return sum(1 for subscribed_id, _, _ in self._subscribers if subscribed_id == connection_id)

    def unsubscribe(self, subscriber: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers = {pair for pair in self._subscribers if pair[2] is not subscriber}

    def disconnect(self, connection_id: int) -> None:
        with self._lock:
            subscribers = tuple(pair for pair in self._subscribers if pair[0] == connection_id)
        for _, loop, subscriber in subscribers:
            try:
                loop.call_soon_threadsafe(self._enqueue, subscriber, {"_disconnect": True})
            except RuntimeError:
                self.unsubscribe(subscriber)

    def publish(self, event: dict[str, Any], connection_id: int | None = None) -> int:
        with self._lock:
            subscribers = tuple(
                pair for pair in self._subscribers
                if connection_id is None or pair[0] == connection_id
            )
        sent = 0
        for _, loop, subscriber in subscribers:
            try:
                loop.call_soon_threadsafe(self._enqueue, subscriber, event)
                sent += 1
            except RuntimeError:
                self.unsubscribe(subscriber)
        return sent

    @staticmethod
    def _enqueue(subscriber: asyncio.Queue[dict[str, Any]], event: dict[str, Any]) -> None:
        if subscriber.full():
            try:
                subscriber.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            subscriber.put_nowait(event)
        except asyncio.QueueFull:
            pass


crm_event_hub = CrmEventHub()
