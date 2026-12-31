import asyncio
import json
import queue
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.database import DbConnection
from app.core.security import get_current_user

router = APIRouter(prefix="/assistant", tags=["assistant"])

TERMINAL_STATES = {"completed", "failed", "rejected", "canceled", "cancelled"}


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    pincode_id: int | None = None
    conversation_id: str | None = None
    task_id: str | None = None


class ChatResponse(BaseModel):
    reply: str | None
    source: str
    task_id: str | None = None


def _extract_text(result: dict[str, Any]) -> str:
    def from_parts(parts: list[Any]) -> str:
        texts: list[str] = []
        for p in parts or []:
            if isinstance(p, dict):
                if isinstance(p.get("text"), str) and p["text"].strip():
                    texts.append(p["text"].strip())
                elif isinstance(p.get("data"), dict):
                    texts.append(json.dumps(p["data"], indent=2))
        return "\n\n".join(texts)

    for art in result.get("artifacts", []) or []:
        if isinstance(art, dict):
            txt = from_parts(art.get("parts", []))
            if txt:
                return txt
    status_obj = result.get("status")
    if isinstance(status_obj, dict) and isinstance(status_obj.get("message"), dict):
        txt = from_parts(status_obj["message"].get("parts", []))
        if txt:
            return txt
    if isinstance(result.get("parts"), list):
        return from_parts(result["parts"])
    return ""


def _rpc_post(url: str, token: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _call_parent_agent(
    url: str,
    token: str,
    prompt_text: str,
    corr_id: str,
    timeout: float,
) -> tuple[str, str | None]:
    body = _rpc_post(
        url,
        token,
        {
            "jsonrpc": "2.0",
            "id": corr_id,
            "method": "message/send",
            "params": {
                "message": {
                    "role": "user",
                    "messageId": corr_id,
                    "parts": [{"kind": "text", "text": prompt_text}],
                },
                "metadata": {"correlation_id": corr_id},
            },
        },
        timeout,
    )
    if "error" in body:
        raise RuntimeError(str(body["error"].get("message", "A2A error")))

    result = body.get("result", {})
    task_id = result.get("id") or result.get("taskId")
    state = str((result.get("status") or {}).get("state", "completed")).lower()
    deadline = time.monotonic() + timeout
    while task_id and state not in TERMINAL_STATES and time.monotonic() < deadline:
        time.sleep(0.4)
        poll = _rpc_post(
            url,
            token,
            {"jsonrpc": "2.0", "id": corr_id, "method": "tasks/get", "params": {"id": task_id}},
            timeout,
        )
        result = poll.get("result", result)
        state = str((result.get("status") or {}).get("state", "")).lower()

    if state in {"failed", "rejected", "canceled", "cancelled"}:
        msg = (result.get("status") or {}).get("message") or f"Agent task {state}"
        raise RuntimeError(str(msg))

    text = _extract_text(result)
    return (text or "Agent completed with no text output.", task_id)


@router.post("/chat", response_model=ChatResponse)
async def chat_with_assistant(
    body: ChatRequest,
    conn: DbConnection,
    user: Annotated[dict, Depends(get_current_user)],
) -> ChatResponse:
    settings = get_settings()
    url = settings.parent_agent_url.strip()
    token = settings.redpanda_adp_token.get_secret_value().strip()
    if not url or not token:
        return ChatResponse(reply=None, source="unconfigured")

    pincode = None
    if body.pincode_id:
        row = conn.execute(
            "SELECT pincode FROM pincodes WHERE pincode_id = %s",
            (body.pincode_id,),
        ).fetchone()
        if row:
            pincode = row["pincode"]

    context_prefix = f"[Authenticated user_id={user['user_id']}"
    if pincode:
        context_prefix += f", pincode={pincode}"
    if body.conversation_id:
        context_prefix += f", conversation_id={body.conversation_id}"
    context_prefix += "]\n"

    corr_id = f"ui-{uuid.uuid4().hex[:12]}"
    try:
        reply, task_id = await asyncio.to_thread(
            _call_parent_agent,
            url,
            token,
            context_prefix + body.message,
            corr_id,
            settings.a2a_timeout_seconds,
        )
        return ChatResponse(reply=reply, source="redpanda_adp", task_id=task_id)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=502, detail=f"Redpanda ADP error ({exc.code}): {detail[:300]}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Redpanda ADP unavailable: {exc}")


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _stream_parent_agent_worker(
    url: str,
    token: str,
    prompt_text: str,
    corr_id: str,
    timeout: float,
    out_q: queue.Queue[str | None],
    context_id: str | None = None,
    task_id: str | None = None,
) -> None:
    message_obj: dict[str, Any] = {
        "role": "user",
        "messageId": corr_id,
        "parts": [{"kind": "text", "text": prompt_text}],
    }
    if context_id:
        message_obj["contextId"] = context_id
    if task_id:
        message_obj["taskId"] = task_id

    payload = {
        "jsonrpc": "2.0",
        "id": corr_id,
        "method": "message/stream",
        "params": {
            "message": message_obj,
            "metadata": {"correlation_id": corr_id},
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    try:
        sent_text = False
        with urllib.request.urlopen(req, timeout=max(timeout, 90.0)) as resp:
            while True:
                raw_line = resp.readline()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line.startswith("data:"):
                    continue
                raw_json = line[5:].strip()
                if not raw_json:
                    continue
                try:
                    msg = json.loads(raw_json)
                except json.JSONDecodeError:
                    continue
                if "error" in msg:
                    out_q.put(_sse_event("error", {"message": str(msg["error"].get("message", "A2A error"))}))
                    return
                result = msg.get("result") or {}
                kind = result.get("kind")
                if kind == "artifact-update":
                    parts = (result.get("artifact") or {}).get("parts") or []
                    chunk = "".join(
                        p.get("text", "") for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)
                    )
                    if chunk:
                        sent_text = True
                        out_q.put(_sse_event("delta", {"text": chunk}))
                elif kind == "status-update":
                    status_obj = result.get("status") or {}
                    state = str(status_obj.get("state", "")).lower()
                    if state in {"failed", "rejected", "canceled", "cancelled"}:
                        err_msg = status_obj.get("message") or f"Agent task {state}"
                        out_q.put(_sse_event("error", {"message": str(err_msg)}))
                        return
                    if state == "input-required" or result.get("final") or state == "completed":
                        if not sent_text and isinstance(status_obj.get("message"), dict):
                            msg_parts = status_obj["message"].get("parts") or []
                            fallback_txt = "".join(
                                p.get("text", "")
                                for p in msg_parts
                                if isinstance(p, dict) and isinstance(p.get("text"), str)
                            )
                            if fallback_txt:
                                sent_text = True
                                out_q.put(_sse_event("delta", {"text": fallback_txt}))
                        out_q.put(
                            _sse_event(
                                "done",
                                {
                                    "task_id": result.get("taskId"),
                                    "context_id": result.get("contextId"),
                                    "input_required": state == "input-required",
                                },
                            )
                        )
                        return
                    if state in {"submitted", "working"}:
                        out_q.put(_sse_event("status", {"state": state}))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        out_q.put(_sse_event("error", {"message": f"Redpanda ADP error ({exc.code}): {detail[:300]}"}))
    except Exception as exc:
        out_q.put(_sse_event("error", {"message": f"Redpanda ADP stream error: {exc}"}))
    finally:
        out_q.put(None)


@router.post("/stream")
async def stream_assistant(
    body: ChatRequest,
    conn: DbConnection,
    user: Annotated[dict, Depends(get_current_user)],
) -> StreamingResponse:
    settings = get_settings()
    url = settings.parent_agent_url.strip()
    token = settings.redpanda_adp_token.get_secret_value().strip()

    if not url or not token:
        async def unconfigured() -> AsyncIterator[str]:
            yield _sse_event("fallback", {"reason": "unconfigured"})
        return StreamingResponse(unconfigured(), media_type="text/event-stream")

    pincode = None
    if body.pincode_id:
        row = conn.execute(
            "SELECT pincode FROM pincodes WHERE pincode_id = %s",
            (body.pincode_id,),
        ).fetchone()
        if row:
            pincode = row["pincode"]

    context_prefix = f"[Authenticated user_id={user['user_id']}"
    if pincode:
        context_prefix += f", pincode={pincode}"
    if body.conversation_id:
        context_prefix += f", conversation_id={body.conversation_id}"
    context_prefix += "]\n"

    corr_id = f"ui-{uuid.uuid4().hex[:12]}"
    out_q: queue.Queue[str | None] = queue.Queue()
    worker = threading.Thread(
        target=_stream_parent_agent_worker,
        args=(
            url,
            token,
            context_prefix + body.message,
            corr_id,
            settings.a2a_timeout_seconds,
            out_q,
            body.conversation_id,
            body.task_id,
        ),
        daemon=True,
    )
    worker.start()

    async def event_generator() -> AsyncIterator[str]:
        while True:
            item = await asyncio.to_thread(out_q.get)
            if item is None:
                break
            yield item

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
