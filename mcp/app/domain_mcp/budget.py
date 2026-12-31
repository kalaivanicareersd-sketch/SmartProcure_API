"""MCP Server for Budget & History Agent (/budget/mcp)."""

from __future__ import annotations

from typing import Any
from fastmcp import FastMCP

from app.db import db_cursor, to_float

budget_mcp = FastMCP("smartprocure-budget-tools")


@budget_mcp.tool()
def get_user_budget(user_id: int) -> dict[str, Any]:
    """Retrieve the authenticated user's configured budget from PostgreSQL users.budget."""
    with db_cursor() as cur:
        row = cur.execute(
            "SELECT user_id, name, budget FROM users WHERE user_id = %s",
            (user_id,),
        ).fetchone()
    if not row:
        return {"found": False, "user_id": user_id}
    return {"found": True, "user_id": row["user_id"], "name": row["name"], "budget": to_float(row["budget"]), "currency": "INR"}


@budget_mcp.tool()
def calculate_period_spend(user_id: int, period: str) -> dict[str, Any]:
    """Deterministically sum user spend for YYYY-MM period and compare to users.budget."""
    with db_cursor() as cur:
        user_row = cur.execute("SELECT budget FROM users WHERE user_id = %s", (user_id,)).fetchone()
        spend_row = cur.execute(
            """
            SELECT COUNT(*) AS order_count, COALESCE(SUM(total_amount), 0) AS total_spent
            FROM orders
            WHERE user_id = %s AND TO_CHAR(ordered_at, 'YYYY-MM') = %s
            """,
            (user_id, period),
        ).fetchone()
    budget = to_float(user_row["budget"]) if user_row and user_row["budget"] is not None else None
    spent = to_float(spend_row["total_spent"]) if spend_row else 0.0
    remaining = round(budget - spent, 2) if budget is not None else None
    util = round((spent / budget) * 100.0, 2) if (budget and budget > 0) else None
    return {
        "user_id": user_id,
        "period": period,
        "order_count": int(spend_row["order_count"]) if spend_row else 0,
        "budget": budget,
        "spent": spent,
        "remaining": remaining,
        "utilization_percent": util,
        "currency": "INR",
    }


@budget_mcp.tool()
def get_spending_by_category(user_id: int, period: str) -> list[dict[str, Any]]:
    """Aggregate user spending by product category for YYYY-MM."""
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT COALESCE(c.category_name, 'Uncategorized') AS category_name,
                   COALESCE(SUM(oi.quantity * oi.unit_price), 0) AS spent
            FROM orders o
            JOIN order_items oi USING (order_id)
            JOIN product_listings l USING (listing_id)
            JOIN products pr USING (product_id)
            LEFT JOIN categories c USING (category_id)
            WHERE o.user_id = %s AND TO_CHAR(o.ordered_at, 'YYYY-MM') = %s
            GROUP BY c.category_name
            ORDER BY spent DESC
            """,
            (user_id, period),
        ).fetchall()
    return [{"category": r["category_name"], "spent": to_float(r["spent"])} for r in rows]


@budget_mcp.tool()
def get_purchase_history(user_id: int, limit: int = 20) -> list[dict[str, Any]]:
    """Retrieve completed purchase history for an authenticated user_id."""
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT o.order_id, o.platform_id, p.platform_name, o.total_amount, o.ordered_at,
                   os.status_name
            FROM orders o
            JOIN platforms p USING (platform_id)
            LEFT JOIN order_statuses os USING (order_status_id)
            WHERE o.user_id = %s
            ORDER BY o.ordered_at DESC
            LIMIT %s
            """,
            (user_id, max(1, min(limit, 100))),
        ).fetchall()
    return [
        {
            **r,
            "total_amount": to_float(r["total_amount"]),
            "ordered_at": r["ordered_at"].isoformat() if r["ordered_at"] else None,
        }
        for r in rows
    ]


@budget_mcp.tool()
def get_product_purchase_frequency(user_id: int, limit: int = 10) -> list[dict[str, Any]]:
    """Return most frequently purchased products for a user."""
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT pr.product_id, pr.product_name, COUNT(*) AS purchase_count,
                   MAX(o.ordered_at) AS last_purchased_at
            FROM orders o
            JOIN order_items oi USING (order_id)
            JOIN product_listings l USING (listing_id)
            JOIN products pr USING (product_id)
            WHERE o.user_id = %s
            GROUP BY pr.product_id, pr.product_name
            ORDER BY purchase_count DESC, last_purchased_at DESC
            LIMIT %s
            """,
            (user_id, max(1, min(limit, 50))),
        ).fetchall()
    return [
        {**r, "last_purchased_at": r["last_purchased_at"].isoformat() if r["last_purchased_at"] else None}
        for r in rows
    ]


@budget_mcp.tool()
def update_user_budget(user_id: int, new_budget: float, confirmed: bool = False) -> dict[str, Any]:
    """Update users.budget in PostgreSQL; requires explicit confirmed=True."""
    if new_budget <= 0:
        return {"updated": False, "error": "new_budget must be > 0"}
    if not confirmed:
        return {"updated": False, "requires_confirmation": True, "message": "Explicit user confirmation required."}
    with db_cursor() as cur:
        res = cur.execute(
            "UPDATE users SET budget = %s WHERE user_id = %s",
            (new_budget, user_id),
        )
        cur.connection.commit()
        if res.rowcount != 1:
            return {"updated": False, "error": f"user_id {user_id} not found"}
    return {"updated": True, "user_id": user_id, "budget": round(new_budget, 2), "currency": "INR"}


@budget_mcp.tool()
def get_purchase_transactions(user_id: int, period: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    """Retrieve order-level purchase transactions for a user, optionally filtered by YYYY-MM period."""
    with db_cursor() as cur:
        if period:
            rows = cur.execute(
                """
                SELECT o.order_id, o.ordered_at, pf.platform_name, os.status_name AS status, o.total_amount
                FROM orders o
                LEFT JOIN platforms pf USING (platform_id)
                LEFT JOIN order_statuses os USING (order_status_id)
                WHERE o.user_id = %s AND TO_CHAR(o.ordered_at, 'YYYY-MM') = %s
                ORDER BY o.ordered_at DESC
                LIMIT %s
                """,
                (user_id, period, max(1, min(limit, 100))),
            ).fetchall()
        else:
            rows = cur.execute(
                """
                SELECT o.order_id, o.ordered_at, pf.platform_name, os.status_name AS status, o.total_amount
                FROM orders o
                LEFT JOIN platforms pf USING (platform_id)
                LEFT JOIN order_statuses os USING (order_status_id)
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
            "total_amount": to_float(r["total_amount"]),
        }
        for r in rows
    ]


@budget_mcp.tool()
def get_order_details(user_id: int, order_id: int) -> dict[str, Any]:
    """Retrieve full line-item breakdown for a specific order belonging to the user."""
    with db_cursor() as cur:
        order = cur.execute(
            """
            SELECT o.order_id, o.user_id, o.ordered_at, pf.platform_name,
                   os.status_name AS status, o.total_amount
            FROM orders o
            LEFT JOIN platforms pf USING (platform_id)
            LEFT JOIN order_statuses os USING (order_status_id)
            WHERE o.order_id = %s AND o.user_id = %s
            """,
            (order_id, user_id),
        ).fetchone()
        if not order:
            return {"error": f"Order {order_id} not found for user {user_id}."}
        items = cur.execute(
            """
            SELECT oi.order_item_id, l.product_id, p.product_name, b.brand_name,
                   oi.quantity AS units, oi.unit_price
            FROM order_items oi
            JOIN product_listings l USING (listing_id)
            JOIN products p USING (product_id)
            LEFT JOIN brands b USING (brand_id)
            WHERE oi.order_id = %s
            ORDER BY oi.order_item_id
            """,
            (order_id,),
        ).fetchall()
    return {
        "order_id": order["order_id"],
        "ordered_at": order["ordered_at"].isoformat() if order["ordered_at"] else None,
        "platform_name": order["platform_name"],
        "status": order["status"],
        "total_amount": to_float(order["total_amount"]),
        "items": [
            {**it, "units": to_float(it["units"]), "unit_price": to_float(it["unit_price"])}
            for it in items
        ],
    }


@budget_mcp.tool()
def get_purchase_summary(user_id: int, period: str | None = None) -> dict[str, Any]:
    """Aggregate order count, item count, and total spend for a user (optionally for YYYY-MM)."""
    with db_cursor() as cur:
        if period:
            row = cur.execute(
                """
                SELECT COUNT(DISTINCT o.order_id) AS order_count,
                       COUNT(oi.order_item_id) AS item_count,
                       COALESCE(SUM(o.total_amount), 0) AS total_spend
                FROM orders o
                LEFT JOIN order_items oi ON oi.order_id = o.order_id
                WHERE o.user_id = %s AND TO_CHAR(o.ordered_at, 'YYYY-MM') = %s
                """,
                (user_id, period),
            ).fetchone()
        else:
            row = cur.execute(
                """
                SELECT COUNT(DISTINCT o.order_id) AS order_count,
                       COUNT(oi.order_item_id) AS item_count,
                       COALESCE(SUM(o.total_amount), 0) AS total_spend
                FROM orders o
                LEFT JOIN order_items oi ON oi.order_id = o.order_id
                WHERE o.user_id = %s
                """,
                (user_id,),
            ).fetchone()
    return {
        "user_id": user_id,
        "period": period or "all_time",
        "order_count": row["order_count"],
        "item_count": row["item_count"],
        "total_spend": round(to_float(row["total_spend"]) or 0.0, 2),
        "currency": "INR",
    }


@budget_mcp.tool()
def calculate_historical_savings(user_id: int, limit: int = 50) -> dict[str, Any]:
    """Compare user's paid unit prices against current cross-platform average prices."""
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT oi.quantity AS units, oi.unit_price AS paid_price,
                   avg_prices.avg_market_price
            FROM orders o
            JOIN order_items oi USING (order_id)
            JOIN product_listings l USING (listing_id)
            JOIN (
                SELECT pl.product_id, AVG(la.latest_price) AS avg_market_price
                FROM product_listings pl
                JOIN listing_availability la USING (listing_id)
                WHERE la.latest_price IS NOT NULL
                GROUP BY pl.product_id
            ) avg_prices ON avg_prices.product_id = l.product_id
            WHERE o.user_id = %s AND oi.unit_price IS NOT NULL
            ORDER BY o.ordered_at DESC
            LIMIT %s
            """,
            (user_id, max(1, min(limit, 200))),
        ).fetchall()
    total_paid = sum((to_float(r["paid_price"]) or 0) * (to_float(r["units"]) or 1) for r in rows)
    total_baseline = sum((to_float(r["avg_market_price"]) or 0) * (to_float(r["units"]) or 1) for r in rows)
    return {
        "user_id": user_id,
        "items_evaluated": len(rows),
        "total_paid": round(total_paid, 2),
        "baseline_market_value": round(total_baseline, 2),
        "estimated_savings": round(total_baseline - total_paid, 2),
        "currency": "INR",
        "baseline_note": "Compared against current cross-platform average listing prices.",
    }
