"""Parent-to-Domain Bridge MCP Server (/mcp)."""

from __future__ import annotations

from typing import Any
from fastmcp import FastMCP
from pydantic import BaseModel

from app.bridge_mcp.a2a_client import A2AClient, AgentRegistry
from app.bridge_mcp.schemas import (
    BasketOptimizerRequest,
    BudgetHistoryRequest,
    PriceIntelligenceRequest,
    ShoppingIntelligenceRequest,
)
from app.config import settings
from app.observability import ensure_correlation_id, get_logger, log_event, strip_sensitive_fields

registry = AgentRegistry()
a2a_client = A2AClient(
    registry=registry,
    ttl_seconds=settings.a2a_card_cache_ttl_seconds,
    timeout_seconds=settings.a2a_timeout_seconds,
)
bridge_mcp = FastMCP(settings.mcp_server_name)
_logger = get_logger("smartprocure.bridge")


async def _delegate(domain_key: str, req: BaseModel, client: A2AClient | None = None) -> dict[str, Any]:
    payload = req.model_dump(exclude_none=True)
    ctx = payload.get("context") or {}
    corr_id = ensure_correlation_id(ctx.get("correlation_id"))
    safe_payload = strip_sensitive_fields(payload)
    log_event(_logger, "mcp_delegate", domain=domain_key, capability=payload["capability"], correlation_id=corr_id)
    res = await (client or a2a_client).invoke(
        domain_key=domain_key,
        capability=payload["capability"],
        payload=safe_payload,
        correlation_id=corr_id,
        user_token=ctx.get("user_token"),
    )
    return res.model_dump()


@bridge_mcp.tool()
async def delegate_to_shopping_intelligence(
    capability: str,
    request: str,
    constraints: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Delegate smart_replenishment, shopping_plan, or brand_substitution to Shopping Intelligence Agent."""
    validated = ShoppingIntelligenceRequest(capability=capability, request=request, constraints=constraints, context=context)  # type: ignore[arg-type]
    return await _delegate("shopping_intelligence", validated)


@bridge_mcp.tool()
async def delegate_to_price_intelligence(
    capability: str,
    request: str,
    product_ids: list[str] | None = None,
    listing_ids: list[str] | None = None,
    constraints: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Delegate deal_discovery, purchase_timing, or price_explanation to Price Intelligence Agent."""
    validated = PriceIntelligenceRequest(
        capability=capability,  # type: ignore[arg-type]
        request=request,
        product_ids=product_ids or [],
        listing_ids=listing_ids or [],
        constraints=constraints,  # type: ignore[arg-type]
        context=context,  # type: ignore[arg-type]
    )
    return await _delegate("price_intelligence", validated)


@bridge_mcp.tool()
async def delegate_to_budget_history(
    capability: str,
    request: str,
    period: str | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Delegate budget_summary or shopping_history to Budget & History Agent."""
    validated = BudgetHistoryRequest(capability=capability, request=request, period=period, context=context)  # type: ignore[arg-type]
    return await _delegate("budget_history", validated)


@bridge_mcp.tool()
async def delegate_to_basket_optimizer(
    request: str,
    basket: list[dict[str, Any]],
    capability: str = "basket_optimization",
    constraints: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Delegate multi-platform basket_optimization to Basket Optimizer Agent."""
    validated = BasketOptimizerRequest(capability=capability, request=request, basket=basket, constraints=constraints, context=context)  # type: ignore[arg-type]
    return await _delegate("basket_optimizer", validated)
