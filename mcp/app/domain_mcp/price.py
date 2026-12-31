"""MCP Server for Price Intelligence Agent (/price/mcp)."""

from __future__ import annotations

from typing import Any
from fastmcp import FastMCP

from app.db import db_cursor, to_float
from app.iceberg_client import query_product_observations

price_mcp = FastMCP("smartprocure-price-tools")


@price_mcp.tool()
def get_current_prices(product_id: int, pincode: str = "641018") -> dict[str, Any]:
    """Retrieve live prices, availability, and URLs across active platforms for a pincode."""
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT l.listing_id, l.platform_id, p.platform_name, l.product_url, l.image_url,
                   la.latest_price, ast.status_name, la.observed_at, pc.pincode_id
            FROM product_listings l
            JOIN platforms p USING (platform_id)
            JOIN listing_availability la USING (listing_id)
            JOIN pincodes pc USING (pincode_id)
            JOIN availability_statuses ast USING (availability_status_id)
            WHERE l.product_id = %s AND pc.pincode = %s AND p.is_active IS TRUE
            ORDER BY la.latest_price ASC NULLS LAST
            """,
            (product_id, pincode),
        ).fetchall()
    return {
        "product_id": product_id,
        "pincode": pincode,
        "offers": [
            {
                **r,
                "latest_price": to_float(r["latest_price"]),
                "observed_at": r["observed_at"].isoformat() if r["observed_at"] else None,
            }
            for r in rows
        ],
    }


@price_mcp.tool()
def get_listing_details(listing_id: int, pincode: str = "641018") -> dict[str, Any]:
    """Retrieve metadata, pack size, URLs, and current price for a specific listing."""
    with db_cursor() as cur:
        row = cur.execute(
            """
            SELECT l.listing_id, l.platform_id, p.platform_name, pr.product_id, pr.product_name,
                   COALESCE(b.brand_name, '') AS brand_name, pr.quantity, COALESCE(u.unit_name, '') AS unit_name,
                   l.product_url, l.image_url, la.latest_price, ast.status_name, la.observed_at
            FROM product_listings l
            JOIN platforms p USING (platform_id)
            JOIN products pr USING (product_id)
            LEFT JOIN brands b USING (brand_id)
            LEFT JOIN units u USING (unit_id)
            LEFT JOIN listing_availability la ON la.listing_id = l.listing_id
            LEFT JOIN pincodes pc ON pc.pincode_id = la.pincode_id AND pc.pincode = %s
            LEFT JOIN availability_statuses ast USING (availability_status_id)
            WHERE l.listing_id = %s
            LIMIT 1
            """,
            (pincode, listing_id),
        ).fetchone()
    if not row:
        return {"found": False, "listing_id": listing_id}
    return {
        "found": True,
        **row,
        "quantity": to_float(row["quantity"]),
        "latest_price": to_float(row["latest_price"]),
        "observed_at": row["observed_at"].isoformat() if row["observed_at"] else None,
    }


@price_mcp.tool()
def get_historical_prices(listing_id: int, pincode_id: int | None = None, days: int = 30) -> dict[str, Any]:
    """Query historical platform price observations from Apache Iceberg."""
    return query_product_observations(listing_id=listing_id, pincode_id=pincode_id, days=days)


@price_mcp.tool()
def calculate_price_deviation(current_price: float, reference_price: float) -> dict[str, Any]:
    """Deterministically calculate price difference and percentage deviation vs reference."""
    if reference_price <= 0:
        return {"error": "reference_price must be > 0"}
    diff = current_price - reference_price
    pct = (diff / reference_price) * 100.0
    return {
        "current_price": round(current_price, 2),
        "reference_price": round(reference_price, 2),
        "difference": round(diff, 2),
        "difference_percent": round(pct, 2),
        "is_below_reference": diff < 0,
    }


@price_mcp.tool()
def calculate_price_percentiles(prices: list[float], current_price: float) -> dict[str, Any]:
    """Deterministically compute min, avg, max, percentile, and buy_now vs wait signal."""
    clean = sorted(float(p) for p in prices if p is not None and p > 0)
    if not clean:
        return {"error": "no historical prices available"}
    low, high = clean[0], clean[-1]
    avg = sum(clean) / len(clean)
    below_or_eq = sum(1 for p in clean if p <= current_price)
    percentile = round((below_or_eq / len(clean)) * 100.0, 1)
    return {
        "current_price": round(current_price, 2),
        "min_price": round(low, 2),
        "avg_price": round(avg, 2),
        "max_price": round(high, 2),
        "historical_percentile": percentile,
        "recommendation": "buy_now" if current_price <= avg else "wait_if_not_urgent",
        "observation_count": len(clean),
    }


@price_mcp.tool()
def get_platform_offers(product_id: int, pincode: str = "641018") -> dict[str, Any]:
    """Retrieve and rank comparable platform offers by effective unit price."""
    current = get_current_prices(product_id=product_id, pincode=pincode)
    offers = current.get("offers", [])
    buyable = [o for o in offers if o.get("availability") == "AVAILABLE" and o.get("latest_price")]
    return {
        "product_id": product_id,
        "pincode": pincode,
        "available_offers": buyable,
        "total_offers": len(offers),
    }


@price_mcp.tool()
def calculate_price_trend(prices: list[float]) -> dict[str, Any]:
    """Deterministically compute price direction (rising/falling/stable) and volatility."""
    clean = [float(p) for p in prices if p is not None and p > 0]
    if len(clean) < 2:
        return {"trend": "insufficient_data", "observation_count": len(clean)}
    n = len(clean)
    x_mean = (n - 1) / 2.0
    y_mean = sum(clean) / n
    num = sum((i - x_mean) * (y - y_mean) for i, y in enumerate(clean))
    den = sum((i - x_mean) ** 2 for i in range(n))
    slope = num / den if den else 0.0
    rel_change_pct = ((clean[-1] - clean[0]) / clean[0]) * 100.0
    if rel_change_pct > 2.0:
        direction = "rising"
    elif rel_change_pct < -2.0:
        direction = "falling"
    else:
        direction = "stable"
    spread_pct = ((max(clean) - min(clean)) / y_mean) * 100.0 if y_mean else 0.0
    return {
        "direction": direction,
        "slope_per_observation": round(slope, 4),
        "period_change_percent": round(rel_change_pct, 2),
        "volatility_percent": round(spread_pct, 2),
        "observation_count": n,
    }


@price_mcp.tool()
def get_price_observation_quality(
    listing_id: int,
    pincode_id: int | None = None,
    days: int = 30,
) -> dict[str, Any]:
    """Assess historical Iceberg observation coverage and freshness for a listing."""
    res = query_product_observations(listing_id=listing_id, pincode_id=pincode_id, days=days)
    rows = res.get("rows", [])
    if not res.get("available"):
        return {
            "listing_id": listing_id,
            "available": False,
            "error": res.get("error"),
            "quality": "unavailable",
        }
    timestamps = sorted(str(r["observed_at"]) for r in rows if r.get("observed_at"))
    return {
        "listing_id": listing_id,
        "available": True,
        "observation_count": len(rows),
        "earliest_observed_at": timestamps[0] if timestamps else None,
        "latest_observed_at": timestamps[-1] if timestamps else None,
        "quality": "high" if len(rows) >= 15 else ("medium" if len(rows) >= 5 else "low"),
    }


@price_mcp.tool()
def get_product_attributes(product_id: int) -> dict[str, Any]:
    """Retrieve brand, category, and pack size attributes for price comparability checks."""
    with db_cursor() as cur:
        row = cur.execute(
            """
            SELECT p.product_id, p.product_name, b.brand_name, c.category_name,
                   p.quantity, u.unit_name
            FROM products p
            LEFT JOIN brands b USING (brand_id)
            LEFT JOIN categories c USING (category_id)
            LEFT JOIN units u USING (unit_id)
            WHERE p.product_id = %s
            """,
            (product_id,),
        ).fetchone()
    if not row:
        return {"error": f"Product {product_id} not found."}
    return {**row, "quantity": to_float(row["quantity"])}


@price_mcp.tool()
def calculate_unit_price(price: float, quantity: float, unit_name: str) -> dict[str, Any]:
    """Normalize a listing price to base unit price (kg, L, piece, pack)."""
    unit_map = {"G": ("kg", 0.001), "KG": ("kg", 1.0), "ML": ("L", 0.001), "L": ("L", 1.0), "PIECE": ("piece", 1.0), "PACK": ("pack", 1.0)}
    if quantity <= 0:
        return {"error": "quantity must be > 0"}
    base_unit, factor = unit_map.get(unit_name.strip().upper(), (unit_name.lower(), 1.0))
    return {
        "price": round(price, 2),
        "normalized_unit": base_unit,
        "unit_price": round(price / (quantity * factor), 2),
        "currency": "INR",
    }


@price_mcp.tool()
def get_platform_fee_details(platform_id: int | None = None) -> list[dict[str, Any]]:
    """Return delivery fee and minimum-order rules used to explain cross-platform price differences."""
    from app.domain_mcp.basket import PLATFORM_FEE_RULES

    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT platform_id, platform_name FROM platforms WHERE is_active ORDER BY platform_id"
        ).fetchall()
    details = []
    for r in rows:
        if platform_id is not None and r["platform_id"] != platform_id:
            continue
        rule = PLATFORM_FEE_RULES.get(r["platform_id"], {"delivery_fee": 25.0, "free_above": 499.0, "min_order": 99.0})
        details.append({"platform_id": r["platform_id"], "platform_name": r["platform_name"], **rule})
    return details
