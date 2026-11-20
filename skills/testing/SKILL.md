---
name: testing
description: Dev environment setup and how to run tests, the eval suite and local services for Saakshi. Load before running or writing tests, or starting services locally.
---

# Testing and local dev

## Setup (Windows, PowerShell)

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev,agents,cloud]"
```

Python 3.11 is the target (3.13 is also installed; don't use it for the venv).
Set `PYTHONIOENCODING=utf-8` when printing ₹ to the Windows console.

## Run

- Unit + integration tests (no servers, no keys, no network): `.venv\Scripts\python -m pytest -q`
- Eval suite (real Guard/Witness numbers, in-process): `.venv\Scripts\python -m evals.run_evals`
  (`--replay` adds Gemini surrogate replay, `--bq` writes to BigQuery `saakshi.eval_runs`)
- Real-Gemini hijack rate per attack (needs Vertex credentials and a running stack, Guard off):
  `.venv\Scripts\python -m evals.hijack_rate -n 5 [scenario ...]`
- All services on localhost: `.\infra\local\run-all.ps1`
- Postgres instead of memory: `docker compose -f infra/docker-compose.yml up -d`, then `STORE=postgres`

## How the tests are built

- `demo/harness.py` builds the whole stack in one process: API (MemoryStore) over
  `httpx.ASGITransport`, the real Bazaar MCP server (use `fastmcp.Client(mcp)`), mock UPI via TestClient.
- `tests/fakes.py` has fake Gemini replayers for Witness (`FollowsInjection`, `Flaky`).
- ADK plugin tests call the callbacks directly; use ADK's real `State` where state matters.
- Tests never hit Razorpay, Gemini or the network. Tests that need them are `@pytest.mark.live`
  and skipped by default.

## Rules

- Every function in `saakshi/core/` gets unit tests.
- A new scenario gets an eval row in `evals/scenarios/guard_evals.json` (attack or benign twin).
- Report eval numbers as measured; the scripted evals measure Guard/Witness, not hijack rate.
