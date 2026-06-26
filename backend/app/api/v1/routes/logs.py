from __future__ import annotations

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.services.log_distributor import log_distributor


router = APIRouter(prefix="/ws", tags=["logs"])


@router.websocket("/logs/{client_id}")
async def stream_action_logs(
    websocket: WebSocket,
    client_id: str,
    account_ids: str | None = Query(default=None),
) -> None:
    subscribed_account_ids = _parse_account_ids(account_ids)
    await log_distributor.connect(
        websocket,
        client_id=client_id,
        account_ids=subscribed_account_ids,
    )
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await log_distributor.disconnect(websocket)
    except RuntimeError:
        await log_distributor.disconnect(websocket)


def _parse_account_ids(raw_value: str | None) -> set[int] | None:
    normalized = str(raw_value or "").strip()
    if not normalized:
        return None

    account_ids: set[int] = set()
    for item in normalized.replace("，", ",").split(","):
        item = item.strip()
        if not item:
            continue
        try:
            account_ids.add(int(item))
        except ValueError:
            continue
    return account_ids or None
