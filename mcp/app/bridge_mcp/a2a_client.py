"""A2A registry, Agent Card discovery, task polling, and response normalization."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
import httpx

from app.bridge_mcp.schemas import DomainDelegationResponse, NormalizedError
from app.observability import SpanTimer, ensure_correlation_id, get_logger, log_event
from app.security import build_a2a_auth_headers, resolve_credential

TERMINAL_STATES = {"completed", "failed", "rejected", "canceled", "cancelled"}


class AgentCardUnavailableError(RuntimeError):
    """Raised when an Agent Card cannot be fetched and no cached card exists."""


DOMAIN_AGENTS: dict[str, dict[str, Any]] = {
    "shopping_intelligence": {
        "logical_name": "shopping-intelligence-agent",
        "card_url_env": "SHOPPING_INTELLIGENCE_CARD_URL",
        "default_card_url": "https://aigw.dcfmq0br1ufs73a701t0.clusters.rdpa.co/a2a/v1/shopping-intelligence-agent/.well-known/agent-card.json",
        "expected_skills": ["smart_replenishment", "shopping_plan", "brand_substitution"],
        "cred_env": "SHOPPING_INTELLIGENCE_CREDENTIAL_REF",
        "default_cred": "env://SHOPPING_INTELLIGENCE_TOKEN",
    },
    "price_intelligence": {
        "logical_name": "price-intelligence-agent",
        "card_url_env": "PRICE_INTELLIGENCE_CARD_URL",
        "default_card_url": "https://aigw.dcfmq0br1ufs73a701t0.clusters.rdpa.co/a2a/v1/price-intelligence-agent/.well-known/agent-card.json",
        "expected_skills": ["deal_discovery", "purchase_timing", "price_explanation"],
        "cred_env": "PRICE_INTELLIGENCE_CREDENTIAL_REF",
        "default_cred": "env://PRICE_INTELLIGENCE_TOKEN",
    },
    "budget_history": {
        "logical_name": "budget-history-agent",
        "card_url_env": "BUDGET_HISTORY_CARD_URL",
        "default_card_url": "https://aigw.dcfmq0br1ufs73a701t0.clusters.rdpa.co/a2a/v1/budget-history-agent/.well-known/agent-card.json",
        "expected_skills": ["budget_summary", "shopping_history"],
        "cred_env": "BUDGET_HISTORY_CREDENTIAL_REF",
        "default_cred": "env://BUDGET_HISTORY_TOKEN",
    },
    "basket_optimizer": {
        "logical_name": "basket-optimizer-agent",
        "card_url_env": "BASKET_OPTIMIZER_CARD_URL",
        "default_card_url": "https://aigw.dcfmq0br1ufs73a701t0.clusters.rdpa.co/a2a/v1/basket-optimizer-agent/.well-known/agent-card.json",
        "expected_skills": ["basket_optimization"],
        "cred_env": "BASKET_OPTIMIZER_CREDENTIAL_REF",
        "default_cred": "env://BASKET_OPTIMIZER_TOKEN",
    },
}


@dataclass
class AgentRegistration:
    domain_key: str
    logical_name: str
    card_url: str
    expected_skills: list[str]
    credential_ref: str
    service_endpoint: str | None = None
    advertised_skills: list[str] = field(default_factory=list)
    healthy: bool = False


@dataclass
class CachedCard:
    endpoint: str
    skills: list[str]
    fetched_at: datetime


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, AgentRegistration] = {}
        for key, cfg in DOMAIN_AGENTS.items():
            self._agents[key] = AgentRegistration(
                domain_key=key,
                logical_name=cfg["logical_name"],
                card_url=os.environ.get(cfg["card_url_env"], cfg["default_card_url"]),
                expected_skills=list(cfg["expected_skills"]),
                credential_ref=os.environ.get(cfg["cred_env"], cfg["default_cred"]),
            )

    def get(self, key: str) -> AgentRegistration:
        if key not in self._agents:
            raise KeyError(f"Unknown domain agent: {key!r}")
        return self._agents[key]

    def all_agents(self) -> list[AgentRegistration]:
        return list(self._agents.values())


def _extract_parts_data(parts: list[dict[str, Any]]) -> dict[str, Any]:
    texts: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        if isinstance(part.get("data"), dict):
            return part["data"]
        txt = part.get("text")
        if isinstance(txt, str) and txt.strip():
            texts.append(txt)
    joined = "".join(texts).strip()
    if not joined:
        return {}
    try:
        dec = json.loads(joined)
        if isinstance(dec, dict):
            return dec
    except json.JSONDecodeError:
        pass
    return {"summary": joined}


def parse_a2a_result(domain: str, capability: str, correlation_id: str, raw: dict[str, Any]) -> DomainDelegationResponse:
    task_id = raw.get("id") or raw.get("taskId")
    status_obj = raw.get("status")
    state = str((status_obj.get("state") if isinstance(status_obj, dict) else raw.get("state")) or "completed").lower()

    if state in {"rejected", "failed", "canceled", "cancelled"}:
        msg = (status_obj.get("message") if isinstance(status_obj, dict) else None) or f"Task ended in state '{state}'."
        return DomainDelegationResponse(
            status="failed",
            domain=domain,
            capability=capability,
            correlation_id=correlation_id,
            task_id=task_id,
            error=NormalizedError(category="task_rejected" if state == "rejected" else "internal_error", message=str(msg)),
        )

    if state in {"submitted", "working", "input-required", "pending"}:
        question_data: dict[str, Any] = {}
        if isinstance(status_obj, dict) and isinstance(status_obj.get("message"), dict):
            question_data = _extract_parts_data(status_obj["message"].get("parts", []))
        return DomainDelegationResponse(
            status="pending",
            domain=domain,
            capability=capability,
            correlation_id=correlation_id,
            task_id=task_id,
            data=question_data,
            error=NormalizedError(
                category="task_pending",
                message=f"Task {task_id} is {state}.",
                retryable=True,
            ),
        )

    extracted: dict[str, Any] = {}
    artifact_summaries: list[str] = []
    for art in raw.get("artifacts", []) or []:
        if isinstance(art, dict):
            part_data = _extract_parts_data(art.get("parts", []))
            if part_data:
                if set(part_data.keys()) == {"summary"} and isinstance(part_data["summary"], str):
                    artifact_summaries.append(part_data["summary"])
                else:
                    extracted = part_data
                    break
    if not extracted and artifact_summaries:
        extracted = {"summary": "\n\n".join(artifact_summaries)}
    if not extracted and isinstance(raw.get("parts"), list):
        extracted = _extract_parts_data(raw["parts"])
    if not extracted and isinstance(status_obj, dict) and isinstance(status_obj.get("message"), dict):
        extracted = _extract_parts_data(status_obj["message"].get("parts", []))

    assumptions = extracted.pop("assumptions", []) if isinstance(extracted.get("assumptions"), list) else []
    data_as_of = extracted.pop("data_as_of", None)
    kwargs: dict[str, Any] = {
        "status": "completed",
        "domain": domain,
        "capability": capability,
        "correlation_id": correlation_id,
        "task_id": task_id,
        "data": extracted,
        "assumptions": [str(a) for a in assumptions],
    }
    if isinstance(data_as_of, str) and data_as_of:
        kwargs["data_as_of"] = data_as_of
    return DomainDelegationResponse(**kwargs)


class A2AClient:
    """Async A2A JSON-RPC client for invoking the 4 ADP domain agents."""

    def __init__(
        self,
        registry: AgentRegistry,
        ttl_seconds: int = 300,
        timeout_seconds: float = 30.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.registry = registry
        self._ttl = timedelta(seconds=ttl_seconds)
        self.timeout_seconds = timeout_seconds
        self._external_client = http_client
        self._cache: dict[str, CachedCard] = {}
        self._logger = get_logger("smartprocure.a2a")

    async def _discover(self, agent: AgentRegistration, client: httpx.AsyncClient, headers: dict[str, str]) -> CachedCard:
        now = datetime.now(timezone.utc)
        cached = self._cache.get(agent.domain_key)
        if cached and (now - cached.fetched_at) < self._ttl:
            return cached
        try:
            resp = await client.get(agent.card_url, headers=headers, timeout=10.0)
            resp.raise_for_status()
            card = resp.json()
        except Exception as exc:
            if cached:
                return cached
            agent.healthy = False
            raise AgentCardUnavailableError(f"Agent Card unavailable for {agent.logical_name}: {exc}") from exc

        endpoint = (card.get("url") or card.get("serviceEndpoint") or "").strip()
        if not endpoint:
            raise AgentCardUnavailableError(f"Agent Card for {agent.logical_name} missing endpoint URL.")
        skills = [s.get("id") or s.get("name") for s in card.get("skills", []) if isinstance(s, dict) and (s.get("id") or s.get("name"))]
        parsed = CachedCard(endpoint=endpoint, skills=skills, fetched_at=now)
        self._cache[agent.domain_key] = parsed
        agent.service_endpoint = endpoint
        agent.advertised_skills = skills
        agent.healthy = True
        return parsed

    async def invoke(
        self,
        domain_key: str,
        capability: str,
        payload: dict[str, Any],
        correlation_id: str | None = None,
        user_token: str | None = None,
    ) -> DomainDelegationResponse:
        corr_id = ensure_correlation_id(correlation_id)
        agent = self.registry.get(domain_key)
        if agent.expected_skills and capability not in agent.expected_skills:
            return DomainDelegationResponse(
                status="failed",
                domain=domain_key,
                capability=capability,
                correlation_id=corr_id,
                error=NormalizedError(category="invalid_input", message=f"Unsupported capability {capability!r}."),
            )

        headers = build_a2a_auth_headers(resolve_credential(agent.credential_ref), user_token, corr_id)
        client = self._external_client or httpx.AsyncClient()
        owns = self._external_client is None
        try:
            with SpanTimer() as timer:
                card = await self._discover(agent, client, headers)
                rpc_body = {
                    "jsonrpc": "2.0",
                    "id": corr_id,
                    "method": "message/send",
                    "params": {
                        "message": {
                            "role": "user",
                            "messageId": corr_id,
                            "parts": [{"kind": "text", "text": json.dumps({"capability": capability, **payload})}],
                        },
                        "metadata": {"capability": capability, "correlation_id": corr_id},
                    },
                }
                resp = await client.post(card.endpoint, json=rpc_body, headers=headers, timeout=self.timeout_seconds)
                if resp.status_code in (401, 403):
                    return DomainDelegationResponse(
                        status="failed",
                        domain=domain_key,
                        capability=capability,
                        correlation_id=corr_id,
                        error=NormalizedError(category="authentication_failure", message=f"Auth failed ({resp.status_code})."),
                    )
                resp.raise_for_status()
                body = resp.json()
                if "error" in body:
                    return DomainDelegationResponse(
                        status="failed",
                        domain=domain_key,
                        capability=capability,
                        correlation_id=corr_id,
                        error=NormalizedError(category="task_rejected", message=str(body["error"].get("message", "A2A error"))),
                    )

                result = body.get("result", {})
                state = str((result.get("status") or {}).get("state", "completed")).lower()
                task_id = result.get("id") or result.get("taskId")
                deadline = asyncio.get_running_loop().time() + self.timeout_seconds
                while task_id and state not in TERMINAL_STATES and asyncio.get_running_loop().time() < deadline:
                    await asyncio.sleep(0.3)
                    poll = await client.post(
                        card.endpoint,
                        json={"jsonrpc": "2.0", "id": corr_id, "method": "tasks/get", "params": {"id": task_id}},
                        headers=headers,
                        timeout=self.timeout_seconds,
                    )
                    poll.raise_for_status()
                    result = poll.json().get("result", result)
                    state = str((result.get("status") or {}).get("state", "")).lower()

                normalized = parse_a2a_result(domain_key, capability, corr_id, result)
                log_event(self._logger, "a2a_call", correlation_id=corr_id, agent=agent.logical_name, capability=capability, status=normalized.status, latency_ms=timer.elapsed_ms)
                return normalized
        except AgentCardUnavailableError as exc:
            return DomainDelegationResponse(status="failed", domain=domain_key, capability=capability, correlation_id=corr_id, error=NormalizedError(category="agent_card_unavailable", message=str(exc), retryable=True))
        except httpx.TimeoutException:
            return DomainDelegationResponse(status="failed", domain=domain_key, capability=capability, correlation_id=corr_id, error=NormalizedError(category="agent_timeout", message="A2A request timed out.", retryable=True))
        except Exception as exc:
            return DomainDelegationResponse(status="failed", domain=domain_key, capability=capability, correlation_id=corr_id, error=NormalizedError(category="internal_error", message=str(exc)))
        finally:
            if owns:
                await client.aclose()
