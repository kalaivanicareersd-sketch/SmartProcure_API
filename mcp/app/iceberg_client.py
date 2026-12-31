"""Spark SQL client for querying Apache Iceberg time-series tables (grocery.smartprocure.*)."""

from __future__ import annotations

import json
import subprocess
from typing import Any

from app.config import settings


def _run_spark_sql(sql: str, timeout_seconds: int = 45) -> dict[str, Any]:
    """Execute Spark SQL inside the configured Spark container and return JSON rows."""
    py_script = (
        "import json; "
        "from pyspark.sql import SparkSession; "
        "spark = SparkSession.builder.getOrCreate(); "
        f"df = spark.sql({sql!r}); "
        "print('__SPARK_JSON__' + json.dumps([r.asDict(recursive=True) for r in df.collect()], default=str))"
    )
    cmd = ["docker", "exec", settings.spark_container_name, "python3", "-c", py_script]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_seconds, check=False)
    except FileNotFoundError:
        return {"available": False, "error": "docker CLI not found on host.", "rows": []}
    except subprocess.TimeoutExpired:
        return {"available": False, "error": f"Spark query timed out after {timeout_seconds}s.", "rows": []}

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or ["Spark execution failed"]
        return {"available": False, "error": err[0], "rows": []}

    for line in proc.stdout.splitlines():
        if line.startswith("__SPARK_JSON__"):
            rows = json.loads(line[len("__SPARK_JSON__") :])
            return {"available": True, "rows": rows}

    return {"available": False, "error": "Spark returned no JSON output.", "rows": []}


def query_product_observations(
    listing_id: int,
    pincode_id: int | None = None,
    days: int = 30,
) -> dict[str, Any]:
    """Query platform-wise price time-series from Iceberg via Spark."""
    fq_table = f"{settings.iceberg_catalog}.{settings.iceberg_namespace}.product_observations"
    safe_days = max(1, min(int(days), 365))
    where_clauses = [
        f"listing_id = {int(listing_id)}",
        f"observed_at >= current_timestamp() - INTERVAL {safe_days} DAYS",
    ]
    if pincode_id is not None:
        where_clauses.append(f"pincode_id = {int(pincode_id)}")

    sql = (
        "SELECT event_id, listing_id, pincode_id, "
        "CAST(price AS DOUBLE) AS price, "
        "CAST(available_quantity AS DOUBLE) AS available_quantity, "
        "availability_status_id, observed_at "
        f"FROM {fq_table} "
        f"WHERE {' AND '.join(where_clauses)} "
        "ORDER BY observed_at ASC"
    )
    res = _run_spark_sql(sql)
    if not res["available"]:
        return {"available": False, "engine": "spark", "error": res["error"], "observations": []}
    rows = res["rows"]
    return {"available": True, "engine": "spark", "count": len(rows), "observations": rows}


def query_user_events(user_id: int, days: int = 30, limit: int = 100) -> dict[str, Any]:
    """Query user activity time-series from Iceberg smartprocure.user_events via Spark."""
    fq_table = f"{settings.iceberg_catalog}.{settings.iceberg_namespace}.user_events"
    safe_days = max(1, min(int(days), 365))
    safe_limit = max(1, min(int(limit), 500))
    sql = (
        "SELECT event_id, user_id, event_type, listing_id, search_query, "
        "CAST(quantity AS DOUBLE) AS quantity, event_timestamp "
        f"FROM {fq_table} "
        f"WHERE user_id = {int(user_id)} "
        f"AND event_timestamp >= current_timestamp() - INTERVAL {safe_days} DAYS "
        "ORDER BY event_timestamp DESC "
        f"LIMIT {safe_limit}"
    )
    res = _run_spark_sql(sql)
    if not res["available"]:
        return {"available": False, "engine": "spark", "error": res["error"], "events": []}
    rows = res["rows"]
    return {"available": True, "engine": "spark", "count": len(rows), "events": rows}
