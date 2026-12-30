import csv
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings


def main() -> None:
    csv_path = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else ROOT.parent / "product_listings_export 1.csv"
    )
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    settings = get_settings()
    rows: list[tuple[str | None, str | None, int]] = []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            listing_id = int(row["listing_id"])
            image_url = (row.get("image_url") or "").strip() or None
            product_url = (row.get("product_url") or "").strip() or None
            if image_url or product_url:
                rows.append((image_url, product_url, listing_id))

    with psycopg.connect(
        host=settings.pghost,
        port=settings.pgport,
        dbname=settings.pgdatabase,
        user=settings.pguser,
        password=settings.pgpassword.get_secret_value(),
    ) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """
                UPDATE product_listings
                SET image_url = COALESCE(%s, image_url),
                    product_url = COALESCE(%s, product_url)
                WHERE listing_id = %s
                """,
                rows,
            )
            cur.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COUNT(image_url) AS with_image,
                    COUNT(product_url) AS with_url
                FROM product_listings
                """
            )
            total, with_image, with_url = cur.fetchone()
        conn.commit()

    print(
        f"Processed {len(rows)} CSV rows. "
        f"product_listings: {with_image}/{total} with image_url, {with_url}/{total} with product_url."
    )


if __name__ == "__main__":
    main()
