from psycopg import Connection

ALERT_SELECT = """
    SELECT
        a.alert_id,
        t.alert_type_name AS alert_type,
        a.listing_id,
        a.pincode_id,
        pc.pincode,
        a.target_price,
        COALESCE(a.is_active, FALSE) AS is_active,
        p.product_id,
        p.product_name,
        b.brand_name,
        p.quantity,
        u.unit_name,
        pf.platform_id,
        pf.platform_name,
        la.latest_price AS current_price,
        COALESCE(s.status_name, 'UNKNOWN') AS availability
    FROM product_alerts a
    JOIN product_listings pl ON pl.listing_id = a.listing_id
    JOIN products p ON p.product_id = pl.product_id
    JOIN platforms pf ON pf.platform_id = pl.platform_id
    LEFT JOIN brands b ON b.brand_id = p.brand_id
    LEFT JOIN units u ON u.unit_id = p.unit_id
    LEFT JOIN alert_types t ON t.alert_type_id = a.alert_type_id
    LEFT JOIN pincodes pc ON pc.pincode_id = a.pincode_id
    LEFT JOIN listing_availability la
        ON la.listing_id = a.listing_id AND la.pincode_id = a.pincode_id
    LEFT JOIN availability_statuses s
        ON s.availability_status_id = la.availability_status_id
    WHERE a.user_id = %s
"""

ADDRESS_SELECT = """
    SELECT
        a.address_id,
        a.address_line,
        a.landmark,
        a.pincode_id,
        pc.pincode,
        c.city_name,
        COALESCE(ua.is_default, FALSE) AS is_default
    FROM user_addresses ua
    JOIN addresses a ON a.address_id = ua.address_id
    LEFT JOIN pincodes pc ON pc.pincode_id = a.pincode_id
    LEFT JOIN cities c ON c.city_id = pc.city_id
    WHERE ua.user_id = %s
"""


def list_orders(conn: Connection, user_id: int, limit: int) -> list[dict]:
    return conn.execute(
        """
        SELECT
            o.order_id,
            o.ordered_at,
            o.platform_id,
            pf.platform_name,
            s.status_name AS status,
            o.total_amount,
            COALESCE(i.items, '[]'::jsonb) AS items
        FROM orders o
        LEFT JOIN platforms pf ON pf.platform_id = o.platform_id
        LEFT JOIN order_statuses s ON s.order_status_id = o.order_status_id
        LEFT JOIN LATERAL (
            SELECT JSONB_AGG(
                JSONB_BUILD_OBJECT(
                    'product_id', p.product_id,
                    'product_name', p.product_name,
                    'brand_name', b.brand_name,
                    'pack_quantity', p.quantity,
                    'unit_name', u.unit_name,
                    'units', oi.quantity,
                    'unit_price', oi.unit_price
                )
                ORDER BY oi.order_item_id
            ) AS items
            FROM order_items oi
            JOIN product_listings pl ON pl.listing_id = oi.listing_id
            JOIN products p ON p.product_id = pl.product_id
            LEFT JOIN brands b ON b.brand_id = p.brand_id
            LEFT JOIN units u ON u.unit_id = p.unit_id
            WHERE oi.order_id = o.order_id
        ) i ON TRUE
        WHERE o.user_id = %s
        ORDER BY o.ordered_at DESC NULLS LAST, o.order_id DESC
        LIMIT %s
        """,
        (user_id, limit),
    ).fetchall()


def list_addresses(conn: Connection, user_id: int) -> list[dict]:
    return conn.execute(
        ADDRESS_SELECT + " ORDER BY COALESCE(ua.is_default, FALSE) DESC, a.address_id",
        (user_id,),
    ).fetchall()


def save_address(
    conn: Connection,
    user_id: int,
    *,
    pincode_id: int,
    address_line: str,
    landmark: str | None,
    is_default: bool,
    address_id: int | None = None,
) -> dict | None:
    """Create an address, or update the user's own one. None when it is not theirs."""
    with conn.transaction():
        conn.execute("SET TRANSACTION READ WRITE")
        if address_id is None:
            address_id = conn.execute(
                """
                INSERT INTO addresses (pincode_id, address_line, landmark)
                VALUES (%s, %s, %s)
                RETURNING address_id
                """,
                (pincode_id, address_line, landmark or None),
            ).fetchone()["address_id"]
            conn.execute(
                "INSERT INTO user_addresses (user_id, address_id, is_default) VALUES (%s, %s, FALSE)",
                (user_id, address_id),
            )
        else:
            updated = conn.execute(
                """
                UPDATE addresses a
                SET pincode_id = %s, address_line = %s, landmark = %s
                FROM user_addresses ua
                WHERE ua.address_id = a.address_id AND a.address_id = %s AND ua.user_id = %s
                """,
                (pincode_id, address_line, landmark or None, address_id, user_id),
            )
            if updated.rowcount == 0:
                return None
        if is_default:
            conn.execute(
                "UPDATE user_addresses SET is_default = (address_id = %s) WHERE user_id = %s",
                (address_id, user_id),
            )
        return conn.execute(
            ADDRESS_SELECT + " AND a.address_id = %s", (user_id, address_id)
        ).fetchone()


def list_alerts(conn: Connection, user_id: int) -> list[dict]:
    return conn.execute(ALERT_SELECT + " ORDER BY a.alert_id DESC", (user_id,)).fetchall()


def create_price_alert(
    conn: Connection, user_id: int, listing_id: int, pincode_id: int, target_price: float
) -> dict | None:
    """Return None when the listing is not sold at the pincode."""
    with conn.transaction():
        conn.execute("SET TRANSACTION READ WRITE")
        row = conn.execute(
            """
            INSERT INTO product_alerts
                (user_id, listing_id, pincode_id, alert_type_id, target_price, is_active, created_at)
            SELECT %s, la.listing_id, la.pincode_id, t.alert_type_id, %s, TRUE,
                   LOCALTIMESTAMP
            FROM listing_availability la
            JOIN alert_types t ON t.alert_type_name = 'PRICE_DROP'
            WHERE la.listing_id = %s AND la.pincode_id = %s
            RETURNING alert_id
            """,
            (user_id, round(target_price, 2), listing_id, pincode_id),
        ).fetchone()
        return _get_alert(conn, user_id, row["alert_id"]) if row else None


def set_alert_active(
    conn: Connection, user_id: int, alert_id: int, is_active: bool
) -> dict | None:
    with conn.transaction():
        conn.execute("SET TRANSACTION READ WRITE")
        conn.execute(
            "UPDATE product_alerts SET is_active = %s WHERE alert_id = %s AND user_id = %s",
            (is_active, alert_id, user_id),
        )
        return _get_alert(conn, user_id, alert_id)


def _get_alert(conn: Connection, user_id: int, alert_id: int) -> dict | None:
    return conn.execute(ALERT_SELECT + " AND a.alert_id = %s", (user_id, alert_id)).fetchone()


def create_order(
    conn: Connection,
    user_id: int,
    listing_id: int,
    pincode_id: int,
    quantity: float = 1,
) -> dict | None:
    """Create a confirmed single-item order in orders + order_items."""
    with conn.transaction():
        conn.execute("SET TRANSACTION READ WRITE")
        listing = conn.execute(
            """
            SELECT pl.platform_id, la.latest_price
            FROM product_listings pl
            JOIN listing_availability la
              ON la.listing_id = pl.listing_id AND la.pincode_id = %s
            WHERE pl.listing_id = %s AND la.latest_price IS NOT NULL
            """,
            (pincode_id, listing_id),
        ).fetchone()
        if not listing:
            return None

        addr = conn.execute(
            """
            SELECT address_id
            FROM user_addresses
            WHERE user_id = %s
            ORDER BY is_default DESC, address_id ASC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
        delivery_address_id = addr["address_id"] if addr else None

        unit_price = float(listing["latest_price"])
        total_amount = round(unit_price * float(quantity), 2)

        order_row = conn.execute(
            """
            INSERT INTO orders (user_id, platform_id, delivery_address_id, order_status_id, total_amount, ordered_at)
            SELECT %s, %s, %s, os.order_status_id, %s, LOCALTIMESTAMP
            FROM order_statuses os
            WHERE os.status_name = 'CONFIRMED'
            RETURNING order_id
            """,
            (user_id, listing["platform_id"], delivery_address_id, total_amount),
        ).fetchone()
        if not order_row:
            return None

        order_id = order_row["order_id"]
        conn.execute(
            """
            INSERT INTO order_items (order_id, listing_id, quantity, unit_price)
            VALUES (%s, %s, %s, %s)
            """,
            (order_id, listing_id, quantity, unit_price),
        )
        return conn.execute(
            """
            SELECT
                o.order_id,
                o.ordered_at,
                o.platform_id,
                pf.platform_name,
                s.status_name AS status,
                o.total_amount,
                COALESCE(i.items, '[]'::jsonb) AS items
            FROM orders o
            LEFT JOIN platforms pf ON pf.platform_id = o.platform_id
            LEFT JOIN order_statuses s ON s.order_status_id = o.order_status_id
            LEFT JOIN LATERAL (
                SELECT JSONB_AGG(
                    JSONB_BUILD_OBJECT(
                        'product_id', p.product_id,
                        'product_name', p.product_name,
                        'brand_name', b.brand_name,
                        'pack_quantity', p.quantity,
                        'unit_name', u.unit_name,
                        'units', oi.quantity,
                        'unit_price', oi.unit_price
                    )
                    ORDER BY oi.order_item_id
                ) AS items
                FROM order_items oi
                JOIN product_listings pl ON pl.listing_id = oi.listing_id
                JOIN products p ON p.product_id = pl.product_id
                LEFT JOIN brands b ON b.brand_id = p.brand_id
                LEFT JOIN units u ON u.unit_id = p.unit_id
                WHERE oi.order_id = o.order_id
            ) i ON TRUE
            WHERE o.order_id = %s AND o.user_id = %s
            """,
            (order_id, user_id),
        ).fetchone()


def create_batch_orders(
    conn: Connection,
    user_id: int,
    pincode_id: int,
    items: list[dict],
) -> list[dict]:
    """Create confirmed orders grouped by platform_id for multiple items at once."""
    with conn.transaction():
        conn.execute("SET TRANSACTION READ WRITE")
        addr = conn.execute(
            """
            SELECT address_id
            FROM user_addresses
            WHERE user_id = %s
            ORDER BY is_default DESC, address_id ASC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
        delivery_address_id = addr["address_id"] if addr else None

        by_platform: dict[int, list[dict]] = {}
        for item in items:
            listing = conn.execute(
                """
                SELECT pl.listing_id, pl.platform_id, la.latest_price
                FROM product_listings pl
                JOIN listing_availability la
                  ON la.listing_id = pl.listing_id AND la.pincode_id = %s
                WHERE pl.listing_id = %s AND la.latest_price IS NOT NULL
                """,
                (pincode_id, item["listing_id"]),
            ).fetchone()
            if not listing:
                continue
            by_platform.setdefault(int(listing["platform_id"]), []).append(
                {
                    "listing_id": int(listing["listing_id"]),
                    "quantity": float(item["quantity"]),
                    "unit_price": float(listing["latest_price"]),
                }
            )

        if not by_platform:
            return []

        created_ids: list[int] = []
        for platform_id, p_items in by_platform.items():
            total_amount = round(sum(i["unit_price"] * i["quantity"] for i in p_items), 2)
            order_row = conn.execute(
                """
                INSERT INTO orders (user_id, platform_id, delivery_address_id, order_status_id, total_amount, ordered_at)
                SELECT %s, %s, %s, os.order_status_id, %s, LOCALTIMESTAMP
                FROM order_statuses os
                WHERE os.status_name = 'CONFIRMED'
                RETURNING order_id
                """,
                (user_id, platform_id, delivery_address_id, total_amount),
            ).fetchone()
            if not order_row:
                continue
            oid = order_row["order_id"]
            created_ids.append(oid)
            for it in p_items:
                conn.execute(
                    """
                    INSERT INTO order_items (order_id, listing_id, quantity, unit_price)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (oid, it["listing_id"], it["quantity"], it["unit_price"]),
                )

        if not created_ids:
            return []

        return conn.execute(
            """
            SELECT
                o.order_id,
                o.ordered_at,
                o.platform_id,
                pf.platform_name,
                s.status_name AS status,
                o.total_amount,
                COALESCE(i.items, '[]'::jsonb) AS items
            FROM orders o
            LEFT JOIN platforms pf ON pf.platform_id = o.platform_id
            LEFT JOIN order_statuses s ON s.order_status_id = o.order_status_id
            LEFT JOIN LATERAL (
                SELECT JSONB_AGG(
                    JSONB_BUILD_OBJECT(
                        'product_id', p.product_id,
                        'product_name', p.product_name,
                        'brand_name', b.brand_name,
                        'pack_quantity', p.quantity,
                        'unit_name', u.unit_name,
                        'units', oi.quantity,
                        'unit_price', oi.unit_price
                    )
                    ORDER BY oi.order_item_id
                ) AS items
                FROM order_items oi
                JOIN product_listings pl ON pl.listing_id = oi.listing_id
                JOIN products p ON p.product_id = pl.product_id
                LEFT JOIN brands b ON b.brand_id = p.brand_id
                LEFT JOIN units u ON u.unit_id = p.unit_id
                WHERE oi.order_id = o.order_id
            ) i ON TRUE
            WHERE o.order_id = ANY(%s) AND o.user_id = %s
            ORDER BY o.order_id DESC
            """,
            (created_ids, user_id),
        ).fetchall()


def _fetch_shopping_lists(conn: Connection, user_id: int) -> list[dict]:
    return conn.execute(
        """
        SELECT
            sl.list_id,
            sl.list_name,
            sl.created_at,
            COALESCE(
                JSONB_AGG(
                    JSONB_BUILD_OBJECT(
                        'product_id', sli.product_id,
                        'quantity', sli.quantity
                    )
                    ORDER BY sli.product_id
                ) FILTER (WHERE sli.product_id IS NOT NULL),
                '[]'::jsonb
            ) AS items
        FROM shopping_lists sl
        LEFT JOIN shopping_list_items sli ON sli.list_id = sl.list_id
        WHERE sl.user_id = %s
        GROUP BY sl.list_id, sl.list_name, sl.created_at
        ORDER BY sl.list_id ASC
        """,
        (user_id,),
    ).fetchall()


def list_shopping_lists(conn: Connection, user_id: int) -> list[dict]:
    lists = _fetch_shopping_lists(conn, user_id)
    if not lists:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ WRITE")
            conn.execute(
                """
                INSERT INTO shopping_lists (user_id, list_name, created_at)
                VALUES (%s, 'My Groceries', LOCALTIMESTAMP)
                """,
                (user_id,),
            )
        lists = _fetch_shopping_lists(conn, user_id)
    return lists


def create_shopping_list(conn: Connection, user_id: int, list_name: str) -> dict:
    with conn.transaction():
        conn.execute("SET TRANSACTION READ WRITE")
        row = conn.execute(
            """
            INSERT INTO shopping_lists (user_id, list_name, created_at)
            VALUES (%s, %s, LOCALTIMESTAMP)
            RETURNING list_id, list_name, created_at
            """,
            (user_id, list_name),
        ).fetchone()
        return {**row, "items": []}


def set_shopping_list_item(
    conn: Connection,
    user_id: int,
    list_id: int,
    product_id: int,
    quantity: float,
) -> dict | None:
    with conn.transaction():
        conn.execute("SET TRANSACTION READ WRITE")
        owner = conn.execute(
            "SELECT list_id FROM shopping_lists WHERE list_id = %s AND user_id = %s",
            (list_id, user_id),
        ).fetchone()
        if not owner:
            return None
        if quantity <= 0:
            conn.execute(
                "DELETE FROM shopping_list_items WHERE list_id = %s AND product_id = %s",
                (list_id, product_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO shopping_list_items (list_id, product_id, quantity)
                VALUES (%s, %s, %s)
                ON CONFLICT (list_id, product_id)
                DO UPDATE SET quantity = EXCLUDED.quantity
                """,
                (list_id, product_id, quantity),
            )
        lists = _fetch_shopping_lists(conn, user_id)
        return next((lst for lst in lists if lst["list_id"] == list_id), None)
