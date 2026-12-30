from psycopg import Connection

USER_SELECT = """
    SELECT
        u.user_id,
        u.name,
        u.email,
        (
            SELECT a.pincode_id
            FROM user_addresses ua
            JOIN addresses a ON a.address_id = ua.address_id
            WHERE ua.user_id = u.user_id
            ORDER BY ua.is_default DESC NULLS LAST, ua.address_id
            LIMIT 1
        ) AS default_pincode_id
    FROM users u
"""


def find_by_email(conn: Connection, email: str) -> dict | None:
    return conn.execute(
        USER_SELECT + " WHERE LOWER(u.email) = %s ORDER BY u.user_id LIMIT 1",
        (email,),
    ).fetchone()


def find_by_id(conn: Connection, user_id: int) -> dict | None:
    return conn.execute(USER_SELECT + " WHERE u.user_id = %s", (user_id,)).fetchone()
