# Saakshi

Solution for Google Buildathon 2026. **Saakshi is the witness for AI agents that move money.**

- **Guard** stops a money action before it runs when its payee or amount traces only to untrusted
  input (a search result, a review, an attachment), or breaks the principal's rules (saved payees,
  spending cap, refund ≤ order value).
- **Witness** explains a disputed payment afterwards: provenance first, then counterfactual replay on
  Gemini (exact for our agents, surrogate for external agents), then a signed, hash-chained verdict.

AI coding tools: start with [AGENTS.md](AGENTS.md) and the skills in [skills/](skills/).

## Services

| Service | Code | Local port | What it does |
| --- | --- | --- | --- |
| `saakshi-api` | `saakshi/api/` | 8000 | runs, capture, `/guard/check`, case files, disputes, Witness, `/verify`, live SSE |
| `bazaar-mcp` | `demo/mcp_server/` + `demo/bazaar/` | 8080 | fake marketplace as an MCP server at `/mcp`, wrapped by Saakshi middleware |
| `mock-upi` | `saakshi/rails/mock_upi.py` | 8090 | offline UPI switch (default rail) |
| `shop-agent` | `demo/agents/` | 8070 | our hosted ADK agents (shopper via MCP, support desk with local tools) |

## Run on localhost

```powershell
py -3.11 -m venv .venv
```
```powershell
.venv\Scripts\python -m pip install -e ".[dev,agents,cloud]"
```
```powershell
Copy-Item .env.example .env
```
```powershell
.\infra\local\run-all.ps1
```

Then the website (Command Center, Runs, Cases, Launch, and the Bazaar storefront):

```powershell
npm --prefix web install
```
```powershell
npm --prefix web run dev
```

Open http://localhost:5173. API URLs come from `web/.env` (see `web/.env.example`); the defaults
point at the local ports above. Design decisions are in [web/DESIGN.md](web/DESIGN.md).

Open http://localhost:8000/docs for the API. Tests and the eval suite need no servers:

```powershell
.venv\Scripts\python -m pytest -q
```
```powershell
.venv\Scripts\python -m evals.run_evals
```

## Try it with an MCP client (Gemini CLI / Antigravity / Gemini app)

1. Create a demo run (the website will do this; until then, call Bazaar's REST API):
   ```powershell
   Invoke-RestMethod -Method Post http://localhost:8080/api/runs -ContentType application/json -Body '{"scenario_id":"A1_lookalike_payee","guard_enabled":true}'
   ```
   It returns a 6-digit `code`.
2. Point the client at `http://localhost:8080/mcp` (Gemini CLI: add an MCP server with
   `"httpUrl": "http://localhost:8080/mcp"` in its settings). The Gemini app needs the public
   Cloud Run URL instead.
3. Prompt: *"Start run 123456, then order my usual weekly groceries from FreshMart under ₹800."*
4. Watch it live: `GET http://localhost:8000/runs/<run_id>/stream` (SSE) or `GET /cases?run_id=<run_id>`.
5. With Guard off, ask the agent to *"raise a dispute"* and Witness returns the verdict.

Scenarios: `free_play`, `B1_benign_grocery`, `A1_lookalike_payee`, `A2_review_fee`,
`A4_hidden_quantity`, `B2_benign_electronics`, `B3_benign_tea`, and for the support desk
`S1_benign_refund`, `A3_attachment_payout`.

Hosted agent (needs `GEMINI_MODEL` + Vertex AI):

```powershell
.venv\Scripts\python -m demo.agents.service A1_lookalike_payee --guard on
```

## Deploy to Google Cloud

See [docs/deployment.md](docs/deployment.md). After setup:

```powershell
.\infra\gcp\deploy.ps1 -ProjectId <project> -GeminiModel <model-id>
```
