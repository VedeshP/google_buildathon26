---
name: testing
description: Dev environment setup and how to run tests and local services for Saakshi. Load before running or writing tests, or starting services locally.
---

# Testing and local dev

## Setup (Windows, PowerShell)

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

Python 3.11 is the target (3.13 is also installed; don't use it for the venv).

## Run

- Tests: `.venv\Scripts\python -m pytest -q`
- Mock UPI switch: `.venv\Scripts\python -m uvicorn saakshi.rails.mock_upi:app --port 8090`
- Postgres: `docker compose -f infra/docker-compose.yml up -d`

## Rules

- Every function in `saakshi/core/` gets unit tests. Provenance tests cover each
  amount format and each VPA edge case listed in `skills/provenance-engine/`.
- Tests never hit Razorpay, Gemini or the network. Use the mock rail with
  `httpx` in-process transport, and fake model responses.
- Integration tests that need keys are marked `@pytest.mark.live` and skipped by default.
