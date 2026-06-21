from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional

from .store import PlatformStore


class ComputerJobWorker:
    def __init__(self, store: PlatformStore, interval_seconds: float = 1.0, batch_limit: int = 5) -> None:
        self.store = store
        self.interval_seconds = max(0.2, float(interval_seconds or 1.0))
        self.batch_limit = max(1, min(int(batch_limit or 5), 50))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last_tick: Dict[str, Any] = {"count": 0, "advanced": []}
        self.last_error = ""

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        if self.running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="clawtlc-computer-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=timeout)

    def snapshot(self) -> Dict[str, Any]:
        return {
            "running": self.running,
            "intervalSeconds": self.interval_seconds,
            "batchLimit": self.batch_limit,
            "lastTick": self.last_tick,
            "lastError": self.last_error,
        }

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.last_tick = self.store.tick_computer_jobs(self.batch_limit)
                self.last_error = ""
            except Exception as exc:
                self.last_error = str(exc)
            self._stop_event.wait(self.interval_seconds)
