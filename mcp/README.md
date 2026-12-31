# SmartProcure MCP Server (Redpanda ADP Edition)

Unified Python MCP server for **SmartProcure**, built for **Redpanda Agentic Data Plane (ADP)**.

## Endpoints

- **Parent Agent A2A Bridge MCP:** `/mcp` (`delegate_to_shopping_intelligence`, `delegate_to_price_intelligence`, `delegate_to_budget_history`, `delegate_to_basket_optimizer`)
- **Domain Agent 1 (Shopping Intelligence) MCP:** `/shopping/mcp`
- **Domain Agent 2 (Price Intelligence) MCP:** `/price/mcp`
- **Domain Agent 3 (Budget & History) MCP:** `/budget/mcp`
- **Domain Agent 4 (Basket Optimizer) MCP:** `/basket/mcp`
- **Health / Readiness:** `/health`, `/ready`

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest -v tests
uvicorn app.main:app --host 0.0.0.0 --port 8080
```
