"""Tests for Parent-to-Domain A2A Bridge MCP Server."""

from __future__ import annotations

import json
import httpx
import pytest

from app.bridge_mcp.a2a_client import A2AClient, AgentRegistry
from app.bridge_mcp.schemas import ShoppingIntelligenceRequest
from app.bridge_mcp.server import _delegate
from app.observability import strip_sensitive_fields


def _build_mock_client(handler) -> A2AClient:
    reg = AgentRegistry()
    for agent in reg.all_agents():
        agent.card_url = f"https://adp.test/{agent.domain_key}/.well-known/agent-card.json"
    return A2AClient(registry=reg, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


@pytest.mark.asyncio
async def test_bridge_delegates_with_a2a_and_polling() -> None:
    polls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/.well-known/agent-card.json"):
            domain = url.split("/")[3]
            if domain == "budget_history":
                return httpx.Response(503)
            return httpx.Response(200, json={"url": f"https://adp.test/{domain}/a2a"})
        body = json.loads(request.content.decode("utf-8"))
        if body["method"] == "message/send" and "price_intelligence" in url:
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"id": "t-1", "status": {"state": "working"}}})
        if body["method"] == "tasks/get":
            polls["n"] += 1
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {
                    "id": "t-1",
                    "status": {"state": "completed"},
                    "artifacts": [{"parts": [{"kind": "data", "data": {"ok": True}}]}],
                },
            },
        )

    client = _build_mock_client(handler)
    req = ShoppingIntelligenceRequest(
        capability="shopping_plan",
        request="Weekly list",
        context={"conversation_id": "c1", "user_token": "secret-jwt"},
    )
    assert "user_token" not in strip_sensitive_fields(req.model_dump())["context"]

    res1 = await _delegate("shopping_intelligence", req, client=client)
    assert res1["status"] == "completed" and res1["data"]["ok"] is True

    res2 = await client.invoke("price_intelligence", "purchase_timing", {"product_ids": ["344"]})
    assert res2.status == "completed" and polls["n"] == 1

    res_err = await client.invoke("budget_history", "budget_summary", {})
    assert res_err.status == "failed" and res_err.error.category == "agent_card_unavailable"
