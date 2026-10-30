from __future__ import annotations

import threading
from copy import deepcopy
from time import time


class ScreenPopHub:
    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._version = 0
        self._events: dict[str, dict[str, object]] = {}

    @property
    def version(self) -> int:
        with self._condition:
            return self._version

    def publish(self, extension: str, event: dict[str, object]) -> None:
        extension = str(extension or "").strip()
        if not extension:
            return
        payload = {
            "type": "customer_screen_pop",
            "extension": extension,
            "published_at": time(),
            **event,
        }
        with self._condition:
            self._events[extension] = payload
            self._version += 1
            self._condition.notify_all()

    def latest_for_extension(self, extension: str) -> dict[str, object] | None:
        extension = str(extension or "").strip()
        if not extension:
            return None
        with self._condition:
            event = self._events.get(extension)
            return deepcopy(event) if event else None

    def wait_for_change(self, version: int, timeout: float = 25.0) -> int:
        with self._condition:
            if self._version == version:
                self._condition.wait(timeout=timeout)
            return self._version


screen_pop_hub = ScreenPopHub()
