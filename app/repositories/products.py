from psycopg import Connection

from app.schemas import ProductSort

# One row per product, with its platform offers for a single pincode.
# Best and highest prices only consider offers that can be bought now.
PRODUCT_CTE = """
    WITH matched AS (
        SELECT
            p.product_id,
            p.brand_id,
            p.category_id,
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

VARIANT_ORDER = (
    "CASE WHEN unit_name IN ('KG', 'L') THEN quantity * 1000 ELSE quantity END "
    "ASC NULLS LAST, unit_name, product_id"
)

GROUPED_CTE = (
    PRODUCT_CTE
    + f"""
    , grouped AS (
        SELECT
            (ARRAY_AGG(product_id ORDER BY {VARIANT_ORDER}))[1] AS product_id,
            product_name,
            brand_name,
            category_name,
            (ARRAY_AGG(quantity ORDER BY {VARIANT_ORDER}))[1] AS quantity,
            (ARRAY_AGG(unit_name ORDER BY {VARIANT_ORDER}))[1] AS unit_name,
            (ARRAY_AGG(best_price ORDER BY {VARIANT_ORDER}))[1] AS best_price,
            (ARRAY_AGG(highest_price ORDER BY {VARIANT_ORDER}))[1] AS highest_price,
            (ARRAY_AGG(average_price ORDER BY {VARIANT_ORDER}))[1] AS average_price,
            (ARRAY_AGG(available_count ORDER BY {VARIANT_ORDER}))[1] AS available_count,
            (ARRAY_AGG(offers ORDER BY {VARIANT_ORDER}))[1] AS offers,
            JSONB_AGG(
                JSONB_BUILD_OBJECT(
                    'product_id', product_id,
                    'quantity', quantity,
                    'unit_name', unit_name,
                    'best_price', best_price,
                    'highest_price', highest_price,
                    'average_price', average_price,
                    'available_count', available_count,
                    'offers', offers
                )
                ORDER BY {VARIANT_ORDER}
            ) AS variants
        FROM result
        GROUP BY brand_id, product_name, category_id, brand_name, category_name
    )
"""
)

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
    offset: int | None = None,
) -> tuple[list[dict], int]:
    effective_offset = offset if offset is not None else (page - 1) * page_size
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
        "offset": effective_offset,
    }
    total = conn.execute(
        GROUPED_CTE + "SELECT COUNT(*) AS total FROM grouped", params
    ).fetchone()["total"]
    items = conn.execute(
        GROUPED_CTE
        + f"SELECT * FROM grouped ORDER BY {ORDER_BY[sort]} LIMIT %(limit)s OFFSET %(offset)s",
        params,
    ).fetchall()
    return items, total


def get_product(conn: Connection, product_id: int, pincode_id: int) -> dict | None:
    row = conn.execute(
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
    if row is None:
        return None

    sibling_ids = [
        r["product_id"]
        for r in conn.execute(
            """
            SELECT product_id
            FROM products
            WHERE brand_id IS NOT DISTINCT FROM %s
              AND product_name = %s
              AND category_id IS NOT DISTINCT FROM %s
            ORDER BY product_id
            """,
            (row["brand_id"], row["product_name"], row["category_id"]),
        ).fetchall()
    ]
    if len(sibling_ids) > 1:
        variants = conn.execute(
            PRODUCT_CTE
            + f"""
            SELECT product_id, quantity, unit_name, best_price, highest_price,
                   average_price, available_count, offers
            FROM result
            ORDER BY {VARIANT_ORDER}
            """,
            {
                "product_ids": sibling_ids,
                "pincode_id": pincode_id,
                "patterns": [],
                "platform_ids": None,
                "category_ids": None,
                "brand_ids": None,
                "min_price": None,
                "max_price": None,
                "in_stock": False,
            },
        ).fetchall()
        row["variants"] = variants
    else:
        row["variants"] = []
    return row


def get_product_suggestions(
    conn: Connection,
    product_id: int,
    pincode_id: int,
    limit: int = 8,
) -> dict[str, list[dict]]:
    base = conn.execute(
        "SELECT product_name, category_id FROM products WHERE product_id = %s",
        (product_id,),
    ).fetchone()
    if not base:
        return {"other_brands": [], "similar_products": []}

    other_ids = [
        r["product_id"]
        for r in conn.execute(
            """
            SELECT product_id FROM products
            WHERE product_name = %s AND product_id <> %s
            ORDER BY product_id LIMIT %s
            """,
            (base["product_name"], product_id, limit),
        ).fetchall()
    ]
    similar_ids = [
        r["product_id"]
        for r in conn.execute(
            """
            SELECT product_id FROM products
            WHERE category_id = %s AND product_name <> %s
            ORDER BY product_id LIMIT %s
            """,
            (base["category_id"], base["product_name"], limit),
        ).fetchall()
    ]

    other_brands = (
        list_products(
            conn,
            pincode_id=pincode_id,
            search=None,
            platform_ids=None,
            category_ids=None,
            brand_ids=None,
            product_ids=other_ids,
            min_price=None,
            max_price=None,
            in_stock=False,
            sort=ProductSort.PRICE_ASC,
            page=1,
            page_size=limit,
        )[0]
        if other_ids
        else []
    )
    similar_products = (
        list_products(
            conn,
            pincode_id=pincode_id,
            search=None,
            platform_ids=None,
            category_ids=None,
            brand_ids=None,
            product_ids=similar_ids,
            min_price=None,
            max_price=None,
            in_stock=False,
            sort=ProductSort.SAVINGS,
            page=1,
            page_size=limit,
        )[0]
        if similar_ids
        else []
    )
    return {"other_brands": other_brands, "similar_products": similar_products}
