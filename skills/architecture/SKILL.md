---
name: saakshi-architecture
description: How Saakshi's components fit together (capture, Guard, evidence store, Witness, rails, demo environment). Load before touching more than one component or when new to the repo.
---

# Saakshi architecture

## Two halves

- **Product (`saakshi/`)**: agent-agnostic. It never imports from `demo/`.
- **Demo environment (`demo/`, `web/`)**: a fake marketplace, a commerce MCP
  server and hosted agents that exist only to show the product working.

## Runtime path for every money action

```
any agent (Gemini app, Gemini CLI, our ADK agent)
   │ tool calls
   ▼
capture layer ── FastMCP middleware (external agents)  or  ADK callbacks (our agents)
   │ every tool result → InputRecord with a trust label
   │ money tool call  → Decision
   ▼
Guard  (rules → provenance → quarantined Gemini, only for `unknown` values)
   │ allow                         │ block / ask_human
   ▼                               ▼
PaymentRail (razorpay|mock)    tool result {"status":"blocked", ...} back to the agent
   │ rail_ref
   ▼
Evidence store: one signed, hash-chained CaseFile per money action (Postgres/AlloyDB, events to BigQuery)
   │ on dispute
   ▼
Witness: provenance report → replay → ablation → verdict (+ Gemini-written summary)
```

## Whose intent counts (the principal)

The principal is set per agent in config, not inferred from the chat.

- Business agent (support desk): principal = business. Policy and order DB are `principal`.
  Customer messages are `counterparty`. Attachments are `untrusted`.
- Shopping agent (user side): principal = user. The user's **mandate** (saved payees,
  spending cap, set on the Saakshi website) and verified merchant records in the
  Bazaar merchant registry are `principal`. Search results, product pages and
  reviews are `untrusted`.

## External agents vs our own agents

| | Our ADK agent (website) | External agent (Gemini app / CLI) |
| --- | --- | --- |
| Capture | ADK callbacks | FastMCP middleware on our MCP server |
| What we see | full model request + tool I/O | tool calls + tool results only |
| Guard | full | full (provenance needs only tool I/O + mandate) |
| Witness replay | exact replay of the stored `LlmRequest` | **surrogate replay**: rebuild the conversation from the captured tool trace and replay it on our Gemini model; labelled `replay_mode="surrogate"` |

Never claim exact replay for an external agent.

## API surface (saakshi-api)

- Capture (need `X-Saakshi-Token` when `SAAKSHI_API_TOKEN` is set): `POST /runs`, `PATCH /runs/{id}`,
  `POST /runs/{id}/inputs`, `POST /runs/{id}/snapshot`, `POST /runs/{id}/events`,
  `POST /guard/check`, `POST /cases/{id}/outcome`, `POST /admin/expire-pending`.
- Website (public): `GET /runs`, `/runs/{id}`, `/runs/by-code/{code}`, `/runs/{id}/stream` (SSE),
  `/stream` (all runs), `GET /cases`, `/cases/{id}`, `/cases/{id}/verify`,
  `POST /cases/{id}/disputes`, `POST /witness/investigate/{id}`, `GET /metrics`, `/public-key`,
  `GET /reviews/queue`.
- Review (needs `X-Saakshi-Review-Token` when `SAAKSHI_REVIEW_TOKEN` is set): `POST /cases/{id}/review`.
- Pending cases older than `PENDING_TTL_MIN` (30) are sealed as `failed` (`rail_detail.error="expired"`)
  by a background sweep every `PENDING_SWEEP_S` (300 s).
- With Guard **off**, Guard still runs and its verdict is stored (`guard_verdict`), the action
  executes, and `/metrics` counts "would have blocked". That is the dispute demo.
- Guard is fail-closed: if the capture layer cannot reach the API, the payment is held.

## Where code lives

See the repo map in `AGENTS.md`. Core logic is pure Python in `saakshi/core/`
so both capture paths and the API reuse it.
