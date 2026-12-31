"""MCP Server for Shopping Intelligence Agent (/shopping/mcp)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from fastmcp import FastMCP

from app.db import db_cursor, to_float

shopping_mcp = FastMCP("smartprocure-shopping-tools")

UNIT_TO_BASE = {
    "KG": ("kg", 1.0),
    "G": ("kg", 0.001),
    "L": ("L", 1.0),
    "ML": ("L", 0.001),
    "PIECE": ("piece", 1.0),
    "PACK": ("pack", 1.0),
}


@shopping_mcp.tool()
def search_products(query: str, limit: int = 15) -> list[dict[str, Any]]:
    """Search canonical products in PostgreSQL by name, brand, or category."""
    pattern = f"%{query.strip()}%"
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT pr.product_id, pr.product_name, COALESCE(b.brand_name, '') AS brand_name,
                   COALESCE(c.category_name, '') AS category_name, pr.quantity,
                   COALESCE(u.unit_name, '') AS unit_name
            FROM products pr
            LEFT JOIN brands b USING (brand_id)
            LEFT JOIN categories c USING (category_id)
            LEFT JOIN units u USING (unit_id)
            WHERE pr.product_name ILIKE %s OR b.brand_name ILIKE %s OR c.category_name ILIKE %s
            ORDER BY pr.product_id
            LIMIT %s
            """,
            (pattern, pattern, pattern, max(1, min(limit, 50))),
        ).fetchall()
    return [{**r, "quantity": to_float(r["quantity"])} for r in rows]


@shopping_mcp.tool()
def get_product_details(product_id: int) -> dict[str, Any]:
    """Get canonical product metadata and all active platform listings."""
    with db_cursor() as cur:
        prod = cur.execute(
            """
            SELECT pr.product_id, pr.product_name, COALESCE(b.brand_name, '') AS brand_name,
                   COALESCE(c.category_name, '') AS category_name, pr.quantity,
                   COALESCE(u.unit_name, '') AS unit_name
            FROM products pr
            LEFT JOIN brands b USING (brand_id)
            LEFT JOIN categories c USING (category_id)
            LEFT JOIN units u USING (unit_id)
            WHERE pr.product_id = %s
            """,
            (product_id,),
        ).fetchone()
        if not prod:
            return {"found": False, "product_id": product_id}
        listings = cur.execute(
            """
            SELECT l.listing_id, l.platform_id, p.platform_name, l.platform_sku, l.product_url, l.image_url
            FROM product_listings l
            JOIN platforms p USING (platform_id)
            WHERE l.product_id = %s AND p.is_active IS TRUE
            ORDER BY l.platform_id
            """,
            (product_id,),
        ).fetchall()
    return {"found": True, **{**prod, "quantity": to_float(prod["quantity"])}, "listings": listings}


@shopping_mcp.tool()
def search_similar_products(product_id: int, limit: int = 8) -> list[dict[str, Any]]:
    """Find equivalent products in the same category for brand substitution."""
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT pr2.product_id, pr2.product_name, COALESCE(b.brand_name, '') AS brand_name,
                   pr2.quantity, COALESCE(u.unit_name, '') AS unit_name
            FROM products pr1
            JOIN products pr2 ON pr1.category_id = pr2.category_id AND pr1.product_id <> pr2.product_id
            LEFT JOIN brands b ON b.brand_id = pr2.brand_id
            LEFT JOIN units u ON u.unit_id = pr2.unit_id
            WHERE pr1.product_id = %s
            ORDER BY pr2.product_id
            LIMIT %s
            """,
            (product_id, max(1, min(limit, 25))),
        ).fetchall()
    return [{**r, "quantity": to_float(r["quantity"])} for r in rows]


@shopping_mcp.tool()
def get_shopping_list(user_id: int, list_id: int | None = None) -> dict[str, Any]:
    """Retrieve a user's shopping list and its items from PostgreSQL."""
    with db_cursor() as cur:
        if list_id is not None:
            sl = cur.execute(
                "SELECT list_id, user_id, list_name FROM shopping_lists WHERE user_id = %s AND list_id = %s",
                (user_id, list_id),
            ).fetchone()
        else:
            sl = cur.execute(
                "SELECT list_id, user_id, list_name FROM shopping_lists WHERE user_id = %s ORDER BY list_id LIMIT 1",
                (user_id,),
            ).fetchone()
        if not sl:
            return {"found": False, "user_id": user_id, "items": []}
        items = cur.execute(
            """
            SELECT sli.product_id, sli.quantity AS list_quantity, pr.product_name,
                   COALESCE(b.brand_name, '') AS brand_name, pr.quantity AS pack_quantity,
                   COALESCE(u.unit_name, '') AS unit_name
            FROM shopping_list_items sli
            JOIN products pr USING (product_id)
            LEFT JOIN brands b USING (brand_id)
            LEFT JOIN units u USING (unit_id)
            WHERE sli.list_id = %s
            ORDER BY sli.product_id
            """,
            (sl["list_id"],),
        ).fetchall()
    return {
        "found": True,
        **sl,
        "items": [
            {**it, "list_quantity": to_float(it["list_quantity"]), "pack_quantity": to_float(it["pack_quantity"])}
            for it in items
        ],
    }


@shopping_mcp.tool()
def calculate_unit_price(price: float, quantity: float, unit_name: str) -> dict[str, Any]:
    """Deterministically normalize price per base unit (kg, L, piece, pack)."""
    if quantity <= 0:
        return {"error": "quantity must be > 0"}
    base_unit, factor = UNIT_TO_BASE.get(unit_name.strip().upper(), (unit_name.lower(), 1.0))
    base_qty = quantity * factor
    return {
        "price": round(price, 2),
        "normalized_unit": base_unit,
        "unit_price": round(price / base_qty, 2),
        "currency": "INR",
    }


@shopping_mcp.tool()
def calculate_replenishment_estimate(user_id: int, product_id: int) -> dict[str, Any]:
    """Deterministically estimate next restock date from a user's order history."""
    with db_cursor() as cur:
        dates = [
            r["ordered_at"].date()
            for r in cur.execute(
                """
                SELECT o.ordered_at
                FROM orders o
                JOIN order_items oi USING (order_id)
                JOIN product_listings l USING (listing_id)
                WHERE o.user_id = %s AND l.product_id = %s
                ORDER BY o.ordered_at ASC
                """,
                (user_id, product_id),
            ).fetchall()
            if r["ordered_at"] is not None
        ]
    if not dates:
        return {"product_id": product_id, "purchase_count": 0, "confidence": "low", "reason": "No prior purchases."}
    if len(dates) == 1:
        return {
            "product_id": product_id,
            "purchase_count": 1,
            "last_purchase_date": dates[-1].isoformat(),
            "estimated_restock_date": (dates[0] + timedelta(days=14)).isoformat(),
            "confidence": "low",
            "reason": "Single prior purchase; using 14-day default interval.",
        }
    intervals = [(dates[i] - dates[i - 1]).days for i in range(1, len(dates)) if (dates[i] - dates[i - 1]).days > 0]
    avg_days = max(1, round(sum(intervals) / len(intervals))) if intervals else 14
    return {
        "product_id": product_id,
        "purchase_count": len(dates),
        "last_purchase_date": dates[-1].isoformat(),
        "average_interval_days": avg_days,
        "estimated_restock_date": (dates[-1] + timedelta(days=avg_days)).isoformat(),
        "confidence": "high" if len(dates) >= 3 else "medium",
    }


@shopping_mcp.tool()
def get_purchase_history(user_id: int, limit: int = 20) -> list[dict[str, Any]]:
    """Retrieve a user's recent purchased products for replenishment context."""
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT o.order_id, o.ordered_at, l.product_id, p.product_name,
                   b.brand_name, oi.quantity AS units, oi.unit_price
            FROM orders o
            JOIN order_items oi USING (order_id)
            JOIN product_listings l USING (listing_id)
            JOIN products p USING (product_id)
            LEFT JOIN brands b USING (brand_id)
            WHERE o.user_id = %s
            ORDER BY o.ordered_at DESC
            LIMIT %s
            """,
            (user_id, max(1, min(limit, 100))),
        ).fetchall()
    return [
        {
            **r,
            "ordered_at": r["ordered_at"].isoformat() if r["ordered_at"] else None,
            "units": to_float(r["units"]),
            "unit_price": to_float(r["unit_price"]),
        }
        for r in rows
    ]


@shopping_mcp.tool()
def get_user_shopping_preferences(user_id: int) -> dict[str, Any]:
    """Retrieve user budget, default pincode, and preferred brands/categories from history."""
    with db_cursor() as cur:
        user = cur.execute(
            """
            SELECT u.user_id, u.name, u.budget, a.pincode_id, pc.pincode
            FROM users u
            LEFT JOIN user_addresses ua ON ua.user_id = u.user_id AND ua.is_default
            LEFT JOIN addresses a ON a.address_id = ua.address_id
            LEFT JOIN pincodes pc ON pc.pincode_id = a.pincode_id
            WHERE u.user_id = %s
            """,
            (user_id,),
        ).fetchone()
        if not user:
            return {"error": f"User {user_id} not found."}
        top_brands = cur.execute(
            """
            SELECT b.brand_name, COUNT(*) AS order_count
            FROM orders o
            JOIN order_items oi USING (order_id)
            JOIN product_listings l USING (listing_id)
            JOIN products p USING (product_id)
            JOIN brands b USING (brand_id)
            WHERE o.user_id = %s
            GROUP BY b.brand_name
            ORDER BY order_count DESC
            LIMIT 5
            """,
            (user_id,),
        ).fetchall()
        top_categories = cur.execute(
            """
            SELECT c.category_name, COUNT(*) AS order_count
            FROM orders o
            JOIN order_items oi USING (order_id)
            JOIN product_listings l USING (listing_id)
            JOIN products p USING (product_id)
            JOIN categories c USING (category_id)
            WHERE o.user_id = %s
            GROUP BY c.category_name
            ORDER BY order_count DESC
            LIMIT 5
            """,
            (user_id,),
        ).fetchall()
    return {
        "user_id": user["user_id"],
        "name": user["name"],
        "monthly_budget": to_float(user["budget"]),
        "default_pincode": user["pincode"],
        "preferred_brands": [r["brand_name"] for r in top_brands],
        "preferred_categories": [r["category_name"] for r in top_categories],
    }


@shopping_mcp.tool()
def get_replenishment_recommendations(user_id: int, limit: int = 10) -> list[dict[str, Any]]:
    """Rank frequently purchased products for a user with deterministic restock estimates."""
    with db_cursor() as cur:
        frequent = cur.execute(
            """
            SELECT l.product_id, p.product_name, b.brand_name,
                   COUNT(*) AS purchase_count
            FROM orders o
            JOIN order_items oi USING (order_id)
            JOIN product_listings l USING (listing_id)
            JOIN products p USING (product_id)
            LEFT JOIN brands b USING (brand_id)
            WHERE o.user_id = %s
            GROUP BY l.product_id, p.product_name, b.brand_name
            ORDER BY purchase_count DESC, MAX(o.ordered_at) DESC
            LIMIT %s
            """,
            (user_id, max(1, min(limit, 30))),
        ).fetchall()
    results = []
    for row in frequent:
        est = calculate_replenishment_estimate(user_id=user_id, product_id=row["product_id"])
        results.append(
            {
                "product_id": row["product_id"],
                "product_name": row["product_name"],
                "brand_name": row["brand_name"],
                **est,
            }
        )
    return results


@shopping_mcp.tool()
def estimate_shopping_quantities(
    product_ids: list[int],
    household_size: int = 2,
    days: int = 7,
) -> list[dict[str, Any]]:
    """Deterministically estimate pack quantities for a candidate list based on household size and days."""
    scale = max(1, round((max(1, household_size) / 2.0) * (max(1, days) / 7.0)))
    if not product_ids:
        return []
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT p.product_id, p.product_name, b.brand_name, p.quantity AS pack_quantity, u.unit_name
            FROM products p
            LEFT JOIN brands b USING (brand_id)
            LEFT JOIN units u USING (unit_id)
            WHERE p.product_id = ANY(%s)
            """,
            (product_ids,),
        ).fetchall()
    return [
        {
            "product_id": r["product_id"],
            "product_name": r["product_name"],
            "brand_name": r["brand_name"],
            "pack_size": f"{to_float(r['pack_quantity'])} {r['unit_name'] or ''}".strip(),
            "recommended_packs": scale,
        }
        for r in rows
    ]


@shopping_mcp.tool()
def get_product_attributes(product_id: int) -> dict[str, Any]:
    """Retrieve category, brand, and normalized pack attributes for a product."""
    return get_product_details(product_id)


@shopping_mcp.tool()
def get_listing_pack_size(listing_id: int) -> dict[str, Any]:
    """Retrieve pack size and unit details for a specific platform listing."""
    with db_cursor() as cur:
        row = cur.execute(
            """
            SELECT pl.listing_id, pl.product_id, pf.platform_name,
                   p.product_name, p.quantity, u.unit_name
            FROM product_listings pl
            JOIN products p USING (product_id)
            JOIN platforms pf USING (platform_id)
            LEFT JOIN units u USING (unit_id)
            WHERE pl.listing_id = %s
            """,
            (listing_id,),
        ).fetchone()
    if not row:
        return {"error": f"Listing {listing_id} not found."}
    return {**row, "quantity": to_float(row["quantity"])}


@shopping_mcp.tool()
def get_live_availability(product_id: int, pincode: str = "641018") -> list[dict[str, Any]]:
    """Check live stock availability and latest price across platforms for a product and pincode."""
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT pl.listing_id, pf.platform_id, pf.platform_name,
                   la.latest_price, s.status_name AS availability, la.observed_at
            FROM product_listings pl
            JOIN platforms pf USING (platform_id)
            JOIN pincodes pc ON pc.pincode = %s
            LEFT JOIN listing_availability la
              ON la.listing_id = pl.listing_id AND la.pincode_id = pc.pincode_id
            LEFT JOIN availability_statuses s USING (availability_status_id)
            WHERE pl.product_id = %s AND pf.is_active
            ORDER BY la.latest_price ASC NULLS LAST
            """,
            (pincode, product_id),
        ).fetchall()
    return [
        {
            **r,
            "latest_price": to_float(r["latest_price"]),
            "observed_at": r["observed_at"].isoformat() if r["observed_at"] else None,
        }
        for r in rows
    ]
