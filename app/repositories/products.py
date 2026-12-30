from psycopg import Connection

from app.schemas import ProductSort

# One row per product, with its platform offers for a single pincode.
# Best and highest prices only consider offers that can be bought now.
PRODUCT_CTE = """
    WITH matched AS (
        SELECT
            p.product_id,
            p.product_name,
            b.brand_name,
            c.category_name,
            p.quantity,
            u.unit_name
        FROM products p
        LEFT JOIN brands b ON b.brand_id = p.brand_id
        LEFT JOIN categories c ON c.category_id = p.category_id
        LEFT JOIN units u ON u.unit_id = p.unit_id
        WHERE (%(product_ids)s::bigint[] IS NULL OR p.product_id = ANY(%(product_ids)s))
          AND (%(category_ids)s::bigint[] IS NULL OR p.category_id = ANY(%(category_ids)s))
          AND (%(brand_ids)s::bigint[] IS NULL OR p.brand_id = ANY(%(brand_ids)s))
          AND CONCAT_WS(' ', b.brand_name, p.product_name, c.category_name)
              ILIKE ALL(%(patterns)s::text[])
    ),
    offers AS (
        SELECT
            pl.product_id,
            pl.listing_id,
            pl.platform_id,
            pf.platform_name,
            pl.product_url,
            pl.image_url,
            la.latest_price AS price,
            la.observed_at,
            COALESCE(s.status_name, 'UNKNOWN') AS availability,
            COALESCE(s.status_name = 'AVAILABLE' AND la.latest_price IS NOT NULL, FALSE)
                AS is_buyable
        FROM matched m
        JOIN product_listings pl ON pl.product_id = m.product_id
        JOIN platforms pf ON pf.platform_id = pl.platform_id AND pf.is_active
        LEFT JOIN listing_availability la
            ON la.listing_id = pl.listing_id AND la.pincode_id = %(pincode_id)s
        LEFT JOIN availability_statuses s
            ON s.availability_status_id = la.availability_status_id
        WHERE (%(platform_ids)s::bigint[] IS NULL OR pl.platform_id = ANY(%(platform_ids)s))
    ),
    summary AS (
        SELECT
            product_id,
            MIN(price) FILTER (WHERE is_buyable) AS best_price,
            MAX(price) FILTER (WHERE is_buyable) AS highest_price,
            ROUND(AVG(price) FILTER (WHERE is_buyable), 2) AS average_price,
            COUNT(*) FILTER (WHERE is_buyable) AS available_count,
            JSONB_AGG(
                JSONB_BUILD_OBJECT(
                    'listing_id', listing_id,
                    'platform_id', platform_id,
                    'platform_name', platform_name,
                    'price', price,
                    'availability', availability,
                    'observed_at', observed_at,
                    'product_url', product_url,
                    'image_url', image_url
                )
                ORDER BY is_buyable DESC, price NULLS LAST, platform_id
            ) AS offers
        FROM offers
        GROUP BY product_id
    ),
    result AS (
        SELECT m.*, s.best_price, s.highest_price, s.average_price,
               s.available_count, s.offers
        FROM matched m
        JOIN summary s ON s.product_id = m.product_id
        WHERE (NOT %(in_stock)s OR s.available_count > 0)
          AND (%(min_price)s::numeric IS NULL OR s.best_price >= %(min_price)s)
          AND (%(max_price)s::numeric IS NULL OR s.best_price <= %(max_price)s)
    )
"""

NAME_ORDER = "product_name, brand_name, unit_name, quantity, product_id"

ORDER_BY = {
    ProductSort.NAME: NAME_ORDER,
    ProductSort.PRICE_ASC: f"best_price ASC NULLS LAST, {NAME_ORDER}",
    ProductSort.PRICE_DESC: f"best_price DESC NULLS LAST, {NAME_ORDER}",
    ProductSort.SAVINGS: (
        "(highest_price - best_price) / NULLIF(highest_price, 0) DESC NULLS LAST, "
        f"{NAME_ORDER}"
    ),
}


def _search_patterns(search: str | None) -> list[str]:
    def escape(word: str) -> str:
        return word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    return [f"%{escape(word)}%" for word in (search or "").split()]


def list_products(
    conn: Connection,
    *,
    pincode_id: int,
    search: str | None,
    platform_ids: list[int] | None,
    category_ids: list[int] | None,
    brand_ids: list[int] | None,
    product_ids: list[int] | None,
    min_price: float | None,
    max_price: float | None,
    in_stock: bool,
    sort: ProductSort,
    page: int,
    page_size: int,
) -> tuple[list[dict], int]:
    params = {
        "product_ids": product_ids or None,
        "pincode_id": pincode_id,
        "patterns": _search_patterns(search),
        "platform_ids": platform_ids or None,
        "category_ids": category_ids or None,
        "brand_ids": brand_ids or None,
        "min_price": min_price,
        "max_price": max_price,
        "in_stock": in_stock,
        "limit": page_size,
        "offset": (page - 1) * page_size,
    }
    total = conn.execute(
        PRODUCT_CTE + "SELECT COUNT(*) AS total FROM result", params
    ).fetchone()["total"]
    items = conn.execute(
        PRODUCT_CTE
        + f"SELECT * FROM result ORDER BY {ORDER_BY[sort]} LIMIT %(limit)s OFFSET %(offset)s",
        params,
    ).fetchall()
    return items, total


def get_product(conn: Connection, product_id: int, pincode_id: int) -> dict | None:
    return conn.execute(
        PRODUCT_CTE + "SELECT * FROM result",
        {
            "product_ids": [product_id],
            "pincode_id": pincode_id,
            "patterns": [],
            "platform_ids": None,
            "category_ids": None,
            "brand_ids": None,
            "min_price": None,
            "max_price": None,
            "in_stock": False,
        },
    ).fetchone()
