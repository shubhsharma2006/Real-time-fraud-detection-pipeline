"""Shared SSE Broadcaster: single stream tailer fanning out to bounded client queues."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from fraudshield.repositories.alert_repo import AlertRepository
from fraudshield.repositories.cache_repo import CacheRepository

logger = logging.getLogger("fraudshield.sse")


class SSECapacityError(Exception):
    """Raised when concurrent SSE connections exceed MAX_SSE_CONNECTIONS."""


class SSEBroadcaster:
    """Single-tailer fan-out hub eliminating per-client Redis/DB polling."""

    def __init__(
        self,
        cache_repo: CacheRepository,
        alert_repo: AlertRepository,
        max_connections: int = 100,
        poll_interval_sec: float = 0.2,
    ) -> None:
        self.cache_repo = cache_repo
        self.alert_repo = alert_repo
        self.max_connections = max_connections
        self.poll_interval_sec = poll_interval_sec
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._cursor_seq_id: int = 0
        self._task: asyncio.Task[None] | None = None

    def ensure_started(self) -> None:
        if self._task is None or self._task.done():
            recent = self.alert_repo.list_recent_outbox_events(limit=1)
            if recent:
                self._cursor_seq_id = max(self._cursor_seq_id, int(recent[-1]["seq_id"]))
            self._task = asyncio.create_task(self._run_loop(), name="sse-broadcaster")

    async def stop(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        if len(self._subscribers) >= self.max_connections:
            raise SSECapacityError(
                f"SSE connection limit reached ({self.max_connections} concurrent clients)."
            )
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)

    def fetch_after(self, cursor_seq_id: int, count: int = 100) -> list[dict[str, Any]]:
        """Read missed events after cursor_seq_id from live stream or DB outbox fallback."""
        try:
            events, trimmed = self.cache_repo.read_live_events(after_seq_id=cursor_seq_id, count=count)
            if trimmed:
                return self.alert_repo.list_outbox_events_after(cursor_seq_id, limit=count)
            if events:
                return events
        except Exception:
            pass
        return self.alert_repo.list_outbox_events_after(cursor_seq_id, limit=count)

    async def _run_loop(self) -> None:
        while True:
            try:
                if self._subscribers:
                    batch = await asyncio.to_thread(self.fetch_after, self._cursor_seq_id, 50)
                    for evt in batch:
                        self._cursor_seq_id = max(self._cursor_seq_id, int(evt["seq_id"]))
                        for q in list(self._subscribers):
                            if q.full():
                                with contextlib.suppress(asyncio.QueueEmpty):
                                    q.get_nowait()
                            with contextlib.suppress(asyncio.QueueFull):
                                q.put_nowait(evt)
                await asyncio.sleep(self.poll_interval_sec)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("SSEBroadcaster loop error: %s", exc)
                await asyncio.sleep(0.5)
