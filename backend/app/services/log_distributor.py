from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Literal

from fastapi import WebSocket
from starlette.websockets import WebSocketState


ActionStatus = Literal["SUCCESS", "FAILED", "RETRY"]


@dataclass(frozen=True, slots=True)
class WarmupActionLog:
    timestamp: str
    account_id: int
    action_type: str
    message: str
    status: ActionStatus

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)


@dataclass(slots=True)
class LogSubscription:
    client_id: str
    websocket: WebSocket
    account_ids: set[int] | None

    def accepts(self, event: WarmupActionLog) -> bool:
        return self.account_ids is None or event.account_id in self.account_ids


class LogDistributor:
    """Non-blocking action-log pipe for Playwright warmup workers."""

    def __init__(self, *, max_queue_size: int = 2000, send_timeout_seconds: float = 1.0) -> None:
        self.queue: asyncio.Queue[WarmupActionLog] = asyncio.Queue(maxsize=max_queue_size)
        self.send_timeout_seconds = send_timeout_seconds
        self._subscriptions: dict[int, LogSubscription] = {}
        self._worker_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self.logger = logging.getLogger(__name__)

    async def connect(self, websocket: WebSocket, *, client_id: str, account_ids: set[int] | None = None) -> None:
        await websocket.accept()
        async with self._lock:
            self._subscriptions[id(websocket)] = LogSubscription(
                client_id=client_id,
                websocket=websocket,
                account_ids=account_ids,
            )
        self.ensure_worker()

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._subscriptions.pop(id(websocket), None)

    def ensure_worker(self) -> None:
        if self._worker_task is not None and not self._worker_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._worker_task = loop.create_task(self._dispatch_loop(), name="warmup-log-distributor")

    async def shutdown(self) -> None:
        if self._worker_task is None:
            return
        self._worker_task.cancel()
        try:
            await self._worker_task
        except asyncio.CancelledError:
            pass
        self._worker_task = None

    async def report_action(
        self,
        account_id: int,
        action_type: str,
        message: str,
        *,
        status: ActionStatus = "SUCCESS",
    ) -> None:
        self.ensure_worker()
        event = WarmupActionLog(
            timestamp=datetime.now(timezone.utc).isoformat(),
            account_id=account_id,
            action_type=action_type,
            message=message,
            status=status,
        )
        self._put_nowait_drop_oldest(event)

    def _put_nowait_drop_oldest(self, event: WarmupActionLog) -> None:
        try:
            self.queue.put_nowait(event)
            return
        except asyncio.QueueFull:
            pass

        try:
            self.queue.get_nowait()
            self.queue.task_done()
        except asyncio.QueueEmpty:
            pass

        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            self.logger.warning("Warmup action log queue is full; dropped newest event account=%s", event.account_id)

    async def _dispatch_loop(self) -> None:
        while True:
            event = await self.queue.get()
            try:
                await self._broadcast(event)
            finally:
                self.queue.task_done()

    async def _broadcast(self, event: WarmupActionLog) -> None:
        async with self._lock:
            subscriptions = list(self._subscriptions.values())

        stale_websockets: list[WebSocket] = []
        send_jobs: list[tuple[LogSubscription, asyncio.Task[None]]] = []
        for subscription in subscriptions:
            if not subscription.accepts(event):
                continue
            if subscription.websocket.client_state != WebSocketState.CONNECTED:
                stale_websockets.append(subscription.websocket)
                continue
            send_jobs.append((subscription, asyncio.create_task(self._safe_send(subscription.websocket, event))))

        if send_jobs:
            results = await asyncio.gather(*(task for _, task in send_jobs), return_exceptions=True)
            for (subscription, _), result in zip(send_jobs, results, strict=False):
                if isinstance(result, Exception):
                    stale_websockets.append(subscription.websocket)

        for websocket in stale_websockets:
            await self.disconnect(websocket)

    async def _safe_send(self, websocket: WebSocket, event: WarmupActionLog) -> None:
        await asyncio.wait_for(websocket.send_text(event.to_json()), timeout=self.send_timeout_seconds)


log_distributor = LogDistributor()
