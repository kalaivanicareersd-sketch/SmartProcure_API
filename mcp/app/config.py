"""Central configuration for SmartProcure MCP Server."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    mcp_server_name: str = "smartprocure-mcp-server"
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8080
    mcp_auth_token: str = ""

    # PostgreSQL
    pghost: str = "localhost"
    pgport: int = 5432
    pgdatabase: str = "SmartProcure"
    pguser: str = "postgres"
    pgpassword: str = "postgres"

    # Iceberg + Spark
    iceberg_catalog: str = "grocery"
    iceberg_namespace: str = "smartprocure"
    spark_container_name: str = "grocery-spark"

    # A2A
    a2a_timeout_seconds: float = 120.0
    a2a_card_cache_ttl_seconds: int = 300


settings = Settings()
