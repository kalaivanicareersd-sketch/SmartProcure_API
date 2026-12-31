"""Tests for all 4 Domain Agent MCP servers (deterministic math + live PostgreSQL)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.domain_mcp.basket import (
    explain_basket_allocation,
    get_delivery_fee_rules,
    get_live_stock,
    get_platform_minimum_order,
    optimize_basket_deterministic,
    run_basket_optimization,
)
from app.domain_mcp.budget import (
    calculate_historical_savings,
    calculate_period_spend,
    get_purchase_history,
    get_purchase_summary,
    get_purchase_transactions,
    get_user_budget,
    update_user_budget,
)
from app.domain_mcp.price import (
    calculate_price_deviation,
    calculate_price_percentiles,
    calculate_price_trend,
    get_current_prices,
    get_platform_fee_details,
    get_platform_offers,
)
from app.domain_mcp.shopping import (
    calculate_unit_price,
    estimate_shopping_quantities,
    get_live_availability,
    get_product_details,
    get_replenishment_recommendations,
    get_user_shopping_preferences,
    search_products,
    search_similar_products,
)
from app.main import app


def test_deterministic_calculators() -> None:
    u = calculate_unit_price(30.32, 100, "G")
    assert u["normalized_unit"] == "kg" and u["unit_price"] == 303.2

    dev = calculate_price_deviation(70.66, 90.0)
    assert dev["is_below_reference"] is True and dev["difference_percent"] == -21.49

    pct = calculate_price_percentiles([100, 95, 90, 85, 80, 70.66], 70.66)
    assert pct["recommendation"] == "buy_now" and pct["min_price"] == 70.66

    trend = calculate_price_trend([100.0, 95.0, 90.0, 82.0])
    assert trend["direction"] == "falling" and trend["observation_count"] == 4


def test_deterministic_basket_optimizer() -> None:
    offers = {
        344: [
            {"platform_id": 1, "platform_name": "Blinkit", "latest_price": 120.55, "status_name": "AVAILABLE"},
            {"platform_id": 2, "platform_name": "Zepto", "latest_price": 70.66, "status_name": "AVAILABLE"},
        ],
        2: [
            {"platform_id": 1, "platform_name": "Blinkit", "latest_price": 16.90, "status_name": "AVAILABLE"},
            {"platform_id": 2, "platform_name": "Zepto", "latest_price": 15.15, "status_name": "AVAILABLE"},
        ],
    }
    res = optimize_basket_deterministic([{"product_id": 344, "quantity": 2}, {"product_id": 2, "quantity": 2}], offers)
    assert res["constraints_satisfied"] is True
    assert res["final_payable_total"] == round(2 * 70.66 + 2 * 15.15 + 20.0, 2)


def test_live_postgres_all_four_domains() -> None:
    prods = search_products("Chana Dal", limit=25)
    assert any(p["product_id"] == 344 for p in prods)

    details = get_product_details(344)
    assert details["found"] is True and len(details["listings"]) == 8

    similar = search_similar_products(344, limit=5)
    assert len(similar) > 0

    prices = get_current_prices(344, "641018")
    assert len(prices["offers"]) > 0

    opt = run_basket_optimization([{"product_id": 344, "quantity": 2}, {"product_id": 2, "quantity": 2}], "641018")
    assert opt["constraints_satisfied"] is True and opt["final_payable_total"] is not None

    budget = get_user_budget(1)
    assert "user_id" in budget
    spend = calculate_period_spend(1, "2026-12")
    assert "total_spent" not in spend and "spent" in spend
    hist = get_purchase_history(1, limit=5)
    assert isinstance(hist, list)

    guard = update_user_budget(1, 5000.0, confirmed=False)
    assert guard["updated"] is False and guard["requires_confirmation"] is True

    prefs = get_user_shopping_preferences(1)
    assert prefs["user_id"] == 1
    repl = get_replenishment_recommendations(1, limit=3)
    assert isinstance(repl, list)
    qty_est = estimate_shopping_quantities([344, 2], household_size=4, days=7)
    assert len(qty_est) == 2 and qty_est[0]["recommended_packs"] == 2
    avail = get_live_availability(344, "641018")
    assert len(avail) == 8

    offers_ranked = get_platform_offers(344, "641018")
    assert offers_ranked["total_offers"] == 8
    fees = get_platform_fee_details()
    assert len(fees) == 8

    txns = get_purchase_transactions(1, limit=5)
    assert isinstance(txns, list)
    summary = get_purchase_summary(1)
    assert "order_count" in summary and "total_spend" in summary
    savings = calculate_historical_savings(1, limit=10)
    assert "estimated_savings" in savings

    stock = get_live_stock([344], "641018")
    assert len(stock) > 0
    assert len(get_delivery_fee_rules()) == 8
    assert len(get_platform_minimum_order()) == 8
    explained = explain_basket_allocation([{"product_id": 344, "quantity": 2}], "641018")
    assert explained["constraints_satisfied"] is True and "explanation" in explained


def test_health_and_ready_endpoints() -> None:
    with TestClient(app) as tc:
        h = tc.get("/health")
        assert h.status_code == 200
        assert len(h.json()["mcp_endpoints"]) == 5
        r = tc.get("/ready")
        assert r.status_code == 200 and len(r.json()["registered_adp_agents"]) == 4
