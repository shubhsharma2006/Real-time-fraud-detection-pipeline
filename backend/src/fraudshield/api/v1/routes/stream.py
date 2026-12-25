"""Server-Sent Events (SSE) live event stream backed by shared SSEBroadcaster."""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import AuthPrincipal, require_viewer
from fraudshield.services.sse_broadcaster import SSECapacityError

router = APIRouter(prefix="/stream", tags=["Real-Time Stream"])


def _format_sse(event: dict[str, Any]) -> str:
    seq_id = event["seq_id"]
    event_type = event["event_type"]
    data = json.dumps(event["payload"])
    return f"id: {seq_id}\nevent: {event_type}\ndata: {data}\n\n"


@router.get("/events")
async def stream_events(
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    replay_recent: bool = Query(default=True),
    max_events: int | None = Query(default=None, ge=1, le=500),
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> StreamingResponse:
    """Stream real-time transaction_scored and alert events via SSE (Bearer JWT auth)."""
    broadcaster = container.sse_broadcaster
    broadcaster.ensure_started()

    try:
        queue = broadcaster.subscribe()
    except SSECapacityError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    async def event_generator() -> AsyncIterator[str]:
        sent_count = 0
        cursor = 0
        try:
            if last_event_id is not None and last_event_id.isdigit():
                cursor = int(last_event_id)
                initial = await asyncio.to_thread(broadcaster.fetch_after, cursor, 100)
            elif replay_recent:
                initial = await asyncio.to_thread(container.alert_repo.list_recent_outbox_events, 20)
            else:
                recent = await asyncio.to_thread(container.alert_repo.list_recent_outbox_events, 1)
                cursor = int(recent[-1]["seq_id"]) if recent else 0
                initial = []

            for evt in initial:
                cursor = max(cursor, int(evt["seq_id"]))
                yield _format_sse(evt)
                sent_count += 1
                if max_events is not None and sent_count >= max_events:
                    return

            while True:
                if await request.is_disconnected():
                    break
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=15.0)
                    if int(evt["seq_id"]) <= cursor:
                        continue
                    cursor = int(evt["seq_id"])
                    yield _format_sse(evt)
                    sent_count += 1
                    if max_events is not None and sent_count >= max_events:
                        return
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            broadcaster.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
