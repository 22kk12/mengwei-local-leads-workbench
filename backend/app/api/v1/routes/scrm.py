from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.api.deps import DBSession
from app.schemas.scrm import SCRMWebhookTestInjectRequest, SCRMWebhookTestInjectResponse
from app.services import LeadCatcher


router = APIRouter(prefix="/scrm", tags=["scrm"])


@router.post("/webhook/test_inject", response_model=SCRMWebhookTestInjectResponse)
async def test_inject_scrm_webhook(
    payload: SCRMWebhookTestInjectRequest,
    db: DBSession,
) -> SCRMWebhookTestInjectResponse:
    """Simulate an inbound platform comment and run it through the SCRM catcher."""

    catcher = LeadCatcher(db)
    try:
        result = await catcher.process_incoming_message(
            account_id=payload.account_id,
            platform=payload.platform,
            customer_name=payload.customer_name,
            content=payload.content,
            source_url=payload.source_url,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return SCRMWebhookTestInjectResponse(**result)
