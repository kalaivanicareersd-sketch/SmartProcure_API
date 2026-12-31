"""MCP Server for Basket Optimizer Agent (/basket/mcp)."""

from __future__ import annotations

from typing import Any
from fastmcp import FastMCP

from app.db import db_cursor, to_float

basket_mcp = FastMCP("smartprocure-basket-tools")

PLATFORM_FEE_RULES = {
    1: {"delivery_fee": 25.0, "free_above": 199.0, "min_order": 99.0},
    2: {"delivery_fee": 20.0, "free_above": 199.0, "min_order": 99.0},
    3: {"delivery_fee": 25.0, "free_above": 249.0, "min_order": 99.0},
    4: {"delivery_fee": 30.0, "free_above": 499.0, "min_order": 150.0},
    5: {"delivery_fee": 25.0, "free_above": 299.0, "min_order": 100.0},
    6: {"delivery_fee": 35.0, "free_above": 499.0, "min_order": 150.0},
    7: {"delivery_fee": 20.0, "free_above": 199.0, "min_order": 99.0},
    8: {"delivery_fee": 49.0, "free_above": 999.0, "min_order": 250.0},
}


@basket_mcp.tool()
def get_candidate_basket(user_id: int, list_id: int | None = None) -> list[dict[str, Any]]:
    """Load candidate basket items from shopping_lists / shopping_list_items."""
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT sli.product_id, sli.quantity
            FROM shopping_lists sl
            JOIN shopping_list_items sli USING (list_id)
            WHERE sl.user_id = %s AND (%s IS NULL OR sl.list_id = %s)
            ORDER BY sl.list_id, sli.product_id
            """,
            (user_id, list_id, list_id),
        ).fetchall()
    return [{"product_id": int(r["product_id"]), "quantity": int(to_float(r["quantity"]) or 1)} for r in rows]


@basket_mcp.tool()
def get_platform_listings(product_ids: list[int], pincode: str = "641018") -> list[dict[str, Any]]:
    """Fetch live platform prices, availability, and serviceability for a pincode."""
    if not product_ids:
        return []
    with db_cursor() as cur:
        rows = cur.execute(
            """
            SELECT l.product_id, l.listing_id, l.platform_id, p.platform_name,
                   la.latest_price, ast.status_name
            FROM product_listings l
            JOIN platforms p USING (platform_id)
            JOIN listing_availability la USING (listing_id)
            JOIN pincodes pc USING (pincode_id)
            JOIN availability_statuses ast USING (availability_status_id)
            WHERE l.product_id = ANY(%s) AND pc.pincode = %s AND p.is_active IS TRUE
            ORDER BY l.product_id, l.platform_id
            """,
            (product_ids, pincode),
        ).fetchall()
    return [{**r, "latest_price": to_float(r["latest_price"])} for r in rows]


def optimize_basket_deterministic(
    basket: list[dict[str, Any]],
    offers_by_product: dict[int, list[dict[str, Any]]],
    allow_split_cart: bool = True,
) -> dict[str, Any]:
    """Deterministic single-platform and split-platform cost optimizer."""
    qty_map = {int(item["product_id"]): int(item["quantity"]) for item in basket}
    all_pids = list(qty_map.keys())

    single_candidates: list[dict[str, Any]] = []
    platform_ids = {o["platform_id"] for offers in offers_by_product.values() for o in offers}
    for plat_id in sorted(platform_ids):
        subtotal = 0.0
        items_alloc = []
        missing = []
        plat_name = ""
        for pid in all_pids:
            match = next(
                (o for o in offers_by_product.get(pid, []) if o["platform_id"] == plat_id and o["status_name"] == "AVAILABLE" and o["latest_price"] is not None),
                None,
            )
            if not match:
                missing.append(pid)
                continue
            plat_name = match["platform_name"]
            subtotal += round(match["latest_price"] * qty_map[pid], 2)
            items_alloc.append({"product_id": pid, "quantity": qty_map[pid], "unit_price": match["latest_price"]})

        if missing:
            continue
        rules = PLATFORM_FEE_RULES.get(plat_id, {"delivery_fee": 25.0, "free_above": 299.0, "min_order": 99.0})
        if subtotal < rules["min_order"]:
            continue
        fee = 0.0 if subtotal >= rules["free_above"] else rules["delivery_fee"]
        single_candidates.append(
            {
                "mode": "single_platform",
                "allocation": [{"platform_id": plat_id, "platform_name": plat_name, "items": items_alloc, "subtotal": round(subtotal, 2), "delivery_fee": fee}],
                "final_payable_total": round(subtotal + fee, 2),
            }
        )

    single_candidates.sort(key=lambda c: c["final_payable_total"])
    best_single = single_candidates[0] if single_candidates else None

    best_split = None
    if allow_split_cart:
        per_plat: dict[int, dict[str, Any]] = {}
        unfulfilled = []
        for pid in all_pids:
            avail = [o for o in offers_by_product.get(pid, []) if o["status_name"] == "AVAILABLE" and o["latest_price"] is not None]
            if not avail:
                unfulfilled.append(pid)
                continue
            cheapest = min(avail, key=lambda o: o["latest_price"])
            plat_id = cheapest["platform_id"]
            bucket = per_plat.setdefault(
                plat_id,
                {"platform_id": plat_id, "platform_name": cheapest["platform_name"], "items": [], "subtotal": 0.0},
            )
            bucket["items"].append({"product_id": pid, "quantity": qty_map[pid], "unit_price": cheapest["latest_price"]})
            bucket["subtotal"] = round(bucket["subtotal"] + cheapest["latest_price"] * qty_map[pid], 2)

        if not unfulfilled and per_plat:
            total = 0.0
            allocs = []
            for plat_id, b in per_plat.items():
                rules = PLATFORM_FEE_RULES.get(plat_id, {"delivery_fee": 25.0, "free_above": 299.0, "min_order": 99.0})
                fee = 0.0 if b["subtotal"] >= rules["free_above"] else rules["delivery_fee"]
                allocs.append({**b, "delivery_fee": fee})
                total += b["subtotal"] + fee
            best_split = {"mode": "split_cart", "allocation": allocs, "final_payable_total": round(total, 2)}

    chosen = best_single
    if best_split and (not best_single or best_split["final_payable_total"] < best_single["final_payable_total"]):
        chosen = best_split

    if not chosen:
        return {"constraints_satisfied": False, "recommended_allocation": [], "final_payable_total": None}

    alt_total = best_single["final_payable_total"] if (chosen is best_split and best_single) else chosen["final_payable_total"]
    return {
        "capability": "basket_optimization",
        "currency": "INR",
        "constraints_satisfied": True,
        "mode": chosen["mode"],
        "recommended_allocation": chosen["allocation"],
        "final_payable_total": chosen["final_payable_total"],
        "alternative_total": alt_total,
        "estimated_savings": round(max(0.0, alt_total - chosen["final_payable_total"]), 2),
    }


@basket_mcp.tool()
def run_basket_optimization(
    basket: list[dict[str, Any]],
    pincode: str = "641018",
    allow_split_cart: bool = True,
) -> dict[str, Any]:
    """Run deterministic multi-platform basket optimization using live PostgreSQL prices."""
    pids = [int(item["product_id"]) for item in basket]
    rows = get_platform_listings(pids, pincode)
    by_pid: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        by_pid.setdefault(int(r["product_id"]), []).append(r)
    result = optimize_basket_deterministic(basket, by_pid, allow_split_cart=allow_split_cart)
    result["pincode"] = pincode
    return result


@basket_mcp.tool()
def get_live_stock(product_ids: list[int], pincode: str = "641018") -> list[dict[str, Any]]:
    """Check live stock status and available quantities for candidate products at a pincode."""
    return get_platform_listings(product_ids=product_ids, pincode=pincode)


@basket_mcp.tool()
def get_delivery_fee_rules() -> list[dict[str, Any]]:
    """Return platform delivery fee rules and free-delivery thresholds."""
    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT platform_id, platform_name FROM platforms WHERE is_active ORDER BY platform_id"
        ).fetchall()
    return [
        {
            "platform_id": r["platform_id"],
            "platform_name": r["platform_name"],
            "delivery_fee": PLATFORM_FEE_RULES.get(r["platform_id"], {"delivery_fee": 25.0})["delivery_fee"],
            "free_delivery_above": PLATFORM_FEE_RULES.get(r["platform_id"], {"free_above": 499.0})["free_above"],
            "currency": "INR",
        }
        for r in rows
    ]


@basket_mcp.tool()
def get_platform_minimum_order() -> list[dict[str, Any]]:
    """Return minimum order value constraints per active platform."""
    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT platform_id, platform_name FROM platforms WHERE is_active ORDER BY platform_id"
        ).fetchall()
    return [
        {
            "platform_id": r["platform_id"],
            "platform_name": r["platform_name"],
            "minimum_order_amount": PLATFORM_FEE_RULES.get(r["platform_id"], {"min_order": 99.0})["min_order"],
            "currency": "INR",
        }
        for r in rows
    ]


@basket_mcp.tool()
def explain_basket_allocation(
    basket: list[dict[str, Any]],
    pincode: str = "641018",
    allow_split_cart: bool = True,
) -> dict[str, Any]:
    """Run basket optimization and return a structured explanation of cost savings and constraints."""
    opt = run_basket_optimization(basket=basket, pincode=pincode, allow_split_cart=allow_split_cart)
    if not opt.get("constraints_satisfied"):
        return {
            **opt,
            "explanation": "No feasible allocation satisfied all stock and minimum-order constraints.",
        }
    platforms_used = [a["platform_name"] for a in opt.get("recommended_allocation", [])]
    fees = sum(a["delivery_fee"] for a in opt.get("recommended_allocation", []))
    return {
        **opt,
        "explanation": (
            f"Selected {', '.join(platforms_used)} for a final payable total of "
            f"INR {opt['final_payable_total']} (including INR {round(fees, 2)} delivery fees), "
            f"saving INR {opt['estimated_savings']} compared to the next alternative (INR {opt['alternative_total']})."
        ),
    }
