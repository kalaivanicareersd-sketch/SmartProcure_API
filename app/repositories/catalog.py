from psycopg import Connection


def list_platforms(conn: Connection) -> list[dict]:
    return conn.execute(
        """
        SELECT
            pf.platform_id,
            pf.platform_name,
            pt.type_name AS platform_type,
            COUNT(DISTINCT pl.product_id) AS product_count
        FROM platforms pf
        LEFT JOIN platform_types pt ON pt.platform_type_id = pf.platform_type_id
        LEFT JOIN product_listings pl ON pl.platform_id = pf.platform_id
        WHERE pf.is_active
        GROUP BY pf.platform_id, pf.platform_name, pt.type_name
        ORDER BY pf.platform_id
        """
    ).fetchall()


def list_categories(conn: Connection) -> list[dict]:
    return conn.execute(
        """
        SELECT c.category_id, c.category_name, COUNT(p.product_id) AS product_count
        FROM categories c
        LEFT JOIN products p ON p.category_id = c.category_id
        GROUP BY c.category_id, c.category_name
        ORDER BY c.category_name
        """
    ).fetchall()


def list_pincodes(conn: Connection) -> list[dict]:
    return conn.execute(
        """
        SELECT pc.pincode_id, pc.pincode, c.city_name
        FROM pincodes pc
        LEFT JOIN cities c ON c.city_id = pc.city_id
        ORDER BY c.city_name, pc.pincode
        """
    ).fetchall()


def list_brands(conn: Connection) -> list[dict]:
    return conn.execute(
        """
        SELECT b.brand_id, b.brand_name, COUNT(*) AS product_count
        FROM brands b
        JOIN products p ON p.brand_id = b.brand_id
        GROUP BY b.brand_id, b.brand_name
        ORDER BY b.brand_name
        """
    ).fetchall()
