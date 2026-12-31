"""Pydantic request and normalized response schemas for the 4 Parent MCP tools."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field


class ConstraintsInput(BaseModel):
    budget: float | None = Field(default=None, gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    pincode: str | None = Field(default=None, min_length=4, max_length=12)
    allow_split_cart: bool | None = None


class ContextInput(BaseModel):
    conversation_id: str | None = None
    correlation_id: str | None = None
    user_token: str | None = None


class BasketItemInput(BaseModel):
    product_id: str = Field(..., min_length=1)
    quantity: int = Field(..., ge=1)


class ShoppingIntelligenceRequest(BaseModel):
    capability: Literal["smart_replenishment", "shopping_plan", "brand_substitution"]
    request: str = Field(..., min_length=1)
    constraints: ConstraintsInput | None = None
    context: ContextInput | None = None


class PriceIntelligenceRequest(BaseModel):
    capability: Literal["deal_discovery", "purchase_timing", "price_explanation"]
    request: str = Field(..., min_length=1)
    product_ids: list[str] = Field(default_factory=list)
    listing_ids: list[str] = Field(default_factory=list)
    constraints: ConstraintsInput | None = None
    context: ContextInput | None = None


class BudgetHistoryRequest(BaseModel):
    capability: Literal["budget_summary", "shopping_history"]
    request: str = Field(..., min_length=1)
    period: str | None = None
    context: ContextInput | None = None


class BasketOptimizerRequest(BaseModel):
    capability: Literal["basket_optimization"] = "basket_optimization"
    request: str = Field(..., min_length=1)
    basket: list[BasketItemInput] = Field(..., min_length=1)
    constraints: ConstraintsInput | None = None
    context: ContextInput | None = None


ErrorCategory = Literal[
    "agent_card_unavailable",
    "authentication_failure",
    "agent_timeout",
    "task_pending",
    "task_rejected",
    "invalid_input",
    "internal_error",
]


class NormalizedError(BaseModel):
    category: ErrorCategory
    message: str
    retryable: bool = False


class DomainDelegationResponse(BaseModel):
    status: Literal["completed", "pending", "failed"]
    domain: str
    capability: str
    correlation_id: str
    task_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)
    data_as_of: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    error: NormalizedError | None = None
