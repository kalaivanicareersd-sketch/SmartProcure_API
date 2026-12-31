import asyncio
import json
import logging
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.security import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/events", tags=["events"])


class UserEventRequest(BaseModel):
    event_type: Literal["SEARCH", "PRODUCT_VIEW", "ADD_TO_LIST", "STORE_CLICK", "ORDER_CONFIRMED"]
    listing_id: int | None = Field(default=None, ge=1)
    search_query: str | None = Field(default=None, max_length=200)
    quantity: float | None = Field(default=None, gt=0)


class UserEventResponse(BaseModel):
    status: str
    event_id: str


def _post_to_connect(url: str, payload: dict) -> bool:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            return 200 <= resp.status < 300
    except Exception as exc:
        logger.warning("Failed to stream user event to Connect (%s): %s", url, exc)
        return False


@router.post("", response_model=UserEventResponse, status_code=status.HTTP_202_ACCEPTED)
async def stream_user_event(
    body: UserEventRequest,
    user: Annotated[dict, Depends(get_current_user)],
) -> UserEventResponse:
    event_id = str(uuid.uuid4())
    payload = {
        "event_id": event_id,
        "user_id": int(user["user_id"]),
        "event_type": body.event_type,
        "listing_id": body.listing_id,
        "search_query": body.search_query,
        "quantity": body.quantity,
        "event_timestamp": datetime.now(timezone.utc).isoformat(),
    }
    url = get_settings().user_events_connect_url.strip()
    if not url:
        return UserEventResponse(status="disabled", event_id=event_id)

    ok = await asyncio.to_thread(_post_to_connect, url, payload)
    return UserEventResponse(status="accepted" if ok else "dropped", event_id=event_id)
