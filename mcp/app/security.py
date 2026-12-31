"""Security and credential resolution helpers."""

from __future__ import annotations

import hmac
import os
from fastapi import Request


def resolve_credential(credential_ref: str) -> str | None:
    if not credential_ref:
        return os.environ.get("REDPANDA_ADP_TOKEN") or None
    if credential_ref.startswith("env://"):
        var_name = credential_ref[len("env://") :].strip()
        return os.environ.get(var_name) or os.environ.get("REDPANDA_ADP_TOKEN") or None
    return None


def verify_mcp_bearer_token(request: Request, expected_token: str) -> bool:
    if not expected_token:
        return True
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return False
    return hmac.compare_digest(auth[7:].strip(), expected_token)


def build_a2a_auth_headers(service_token: str | None, user_token: str | None, correlation_id: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json", "X-Correlation-Id": correlation_id}
    if service_token:
        headers["Authorization"] = f"Bearer {service_token}"
    if user_token:
        headers["X-Delegated-User-Token"] = user_token
    return headers
