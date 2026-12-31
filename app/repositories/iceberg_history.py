"""Spark SQL repository for querying Iceberg product_observations time-series."""

from __future__ import annotations

import json
import os
import subprocess
import time
from typing import Any

_CACHE: dict[tuple[int, int, int], tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SECONDS = 600


def get_product_price_history(
    conn: Any,
    product_id: int,
    pincode_id: int,
    days: int = 30,
) -> dict[str, Any]:
    """Resolve listings for product_id from PostgreSQL and query daily Iceberg series via Spark."""
    safe_days = max(1, min(int(days), 365))
    cache_key = (int(product_id), int(pincode_id), safe_days)
    now = time.monotonic()
    cached = _CACHE.get(cache_key)
    if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]

    rows = conn.execute(
        """
        SELECT l.listing_id, l.platform_id, p.platform_name
        FROM product_listings l
        JOIN platforms p USING (platform_id)
        WHERE l.product_id = %s AND p.is_active IS TRUE
        ORDER BY l.platform_id
        """,
        (product_id,),
    ).fetchall()

    if not rows:
        return {"product_id": product_id, "pincode_id": pincode_id, "days": safe_days, "engine": "spark", "available": True, "series": []}

    listing_map = {int(r["listing_id"]): {"platform_id": int(r["platform_id"]), "platform_name": r["platform_name"]} for r in rows}
    ids_sql = ", ".join(str(lid) for lid in listing_map)
    container = os.environ.get("SPARK_CONTAINER_NAME", "grocery-spark")
    table = os.environ.get("ICEBERG_OBSERVATIONS_TABLE", "grocery.smartprocure.product_observations")

    sql = (
        "SELECT listing_id, DATE(observed_at) AS observed_at, "
        "ROUND(AVG(CAST(price AS DOUBLE)), 2) AS price "
        f"FROM {table} "
        f"WHERE listing_id IN ({ids_sql}) "
        f"AND pincode_id = {int(pincode_id)} "
        f"AND observed_at >= current_timestamp() - INTERVAL {safe_days} DAYS "
        "GROUP BY listing_id, DATE(observed_at) "
        "ORDER BY observed_at ASC"
    )
    py_script = (
        "import json; "
        "from pyspark.sql import SparkSession; "
        "spark = SparkSession.builder.getOrCreate(); "
        f"df = spark.sql({sql!r}); "
        "print('__SPARK_JSON__' + json.dumps([r.asDict(recursive=True) for r in df.collect()], default=str))"
    )
    try:
        proc = subprocess.run(
            ["docker", "exec", container, "python3", "-c", py_script],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
    except Exception as exc:
        return {"product_id": product_id, "pincode_id": pincode_id, "days": safe_days, "engine": "spark", "available": False, "error": str(exc), "series": []}

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or ["Spark container unavailable"]
        return {"product_id": product_id, "pincode_id": pincode_id, "days": safe_days, "engine": "spark", "available": False, "error": err[0], "series": []}

    raw_rows: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        if line.startswith("__SPARK_JSON__"):
            raw_rows = json.loads(line[len("__SPARK_JSON__") :])
            break

    by_platform: dict[int, dict[str, Any]] = {}
    for item in raw_rows:
        meta = listing_map.get(int(item["listing_id"]))
        if not meta or item.get("price") is None:
            continue
        pid = meta["platform_id"]
        bucket = by_platform.setdefault(pid, {"platform_id": pid, "platform_name": meta["platform_name"], "points": []})
        bucket["points"].append({"observed_at": str(item["observed_at"]), "price": float(item["price"])})

    payload = {
        "product_id": product_id,
        "pincode_id": pincode_id,
        "days": safe_days,
        "engine": "spark",
        "available": True,
        "series": list(by_platform.values()),
    }
    _CACHE[cache_key] = (now, payload)
    return payload
