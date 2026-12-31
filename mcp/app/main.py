"""Unified FastAPI server hosting all 4 Domain Agent MCP servers and the Parent A2A Bridge MCP server."""

from __future__ import annotations

from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.bridge_mcp.server import bridge_mcp, registry
from app.config import settings
from app.domain_mcp.basket import basket_mcp
from app.domain_mcp.budget import budget_mcp
from app.domain_mcp.price import price_mcp
from app.domain_mcp.shopping import shopping_mcp
from app.security import verify_mcp_bearer_token

shopping_app = shopping_mcp.http_app(path="/mcp")
price_app = price_mcp.http_app(path="/mcp")
budget_app = budget_mcp.http_app(path="/mcp")
basket_app = basket_mcp.http_app(path="/mcp")
bridge_app = bridge_mcp.http_app(path="/mcp")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    async with AsyncExitStack() as stack:
        for sub_app in (shopping_app, price_app, budget_app, basket_app, bridge_app):
            await stack.enter_async_context(sub_app.lifespan(sub_app))
        yield


app = FastAPI(title="SmartProcure Redpanda ADP MCP Server", version="2.0.0", lifespan=lifespan)


@app.middleware("http")
async def auth_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
    if request.url.path.endswith("/mcp") and not verify_mcp_bearer_token(request, settings.mcp_auth_token):
        return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    return await call_next(request)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": settings.mcp_server_name,
        "mcp_endpoints": {
            "parent_bridge": "/mcp",
            "shopping_intelligence": "/shopping/mcp",
            "price_intelligence": "/price/mcp",
            "budget_history": "/budget/mcp",
            "basket_optimizer": "/basket/mcp",
        },
    }


@app.get("/ready")
async def ready() -> dict[str, Any]:
    return {
        "status": "ready",
        "registered_adp_agents": [
            {
                "domain_key": a.domain_key,
                "logical_name": a.logical_name,
                "expected_skills": a.expected_skills,
                "healthy": a.healthy,
            }
            for a in registry.all_agents()
        ],
    }


app.mount("/shopping", shopping_app)
app.mount("/price", price_app)
app.mount("/budget", budget_app)
app.mount("/basket", basket_app)
app.mount("/", bridge_app)
