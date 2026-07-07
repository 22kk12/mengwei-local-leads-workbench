from __future__ import annotations

import asyncio
import json

from starlette.websockets import WebSocketState

from app.api.v1.routes.logs import _parse_account_ids
from app.services.log_distributor import LogDistributor, WarmupActionLog


class FakeWebSocket:
    def __init__(self) -> None:
        self.accepted = False
        self.client_state = WebSocketState.CONNECTED
        self.sent_texts: list[str] = []

    async def accept(self) -> None:
        self.accepted = True

    async def send_text(self, payload: str) -> None:
        self.sent_texts.append(payload)


def test_log_distributor_drops_oldest_without_blocking_when_queue_is_full() -> None:
    async def exercise() -> None:
        distributor = LogDistributor(max_queue_size=1)
        await distributor.report_action(1, "CLICK", "first")
        await distributor.report_action(1, "FILL", "second")

        assert distributor.queue.qsize() == 1
        event = distributor.queue.get_nowait()
        assert event.action_type == "FILL"
        assert event.message == "second"

    asyncio.run(exercise())


def test_log_distributor_broadcast_filters_by_account_id() -> None:
    async def exercise() -> None:
        distributor = LogDistributor()
        first_socket = FakeWebSocket()
        second_socket = FakeWebSocket()
        await distributor.connect(first_socket, client_id="first", account_ids={101})
        await distributor.connect(second_socket, client_id="second", account_ids={202})

        await distributor._broadcast(
            WarmupActionLog(
                timestamp="2026-05-10T00:00:00+00:00",
                account_id=101,
                action_type="SEARCH_FILL",
                message="键入关键词：本地城市",
                status="SUCCESS",
            )
        )

        assert len(first_socket.sent_texts) == 1
        assert second_socket.sent_texts == []
        payload = json.loads(first_socket.sent_texts[0])
        assert payload["account_id"] == 101
        assert payload["action_type"] == "SEARCH_FILL"

        await distributor.shutdown()

    asyncio.run(exercise())


def test_parse_account_ids_accepts_comma_separated_values() -> None:
    assert _parse_account_ids("1, 2，bad,3") == {1, 2, 3}
    assert _parse_account_ids("") is None

