# Saakshi: instructions for AI coding tools

Saakshi is the witness for AI agents that move money. **Guard** blocks a money
action before it runs when its payee or amount comes only from untrusted input.
**Witness** explains a disputed action afterwards with provenance and replay,
and outputs a signed case file.

This file is the entry point for any agentic coding tool (Antigravity, Claude
Code, Gemini CLI, Codex, Cursor). Read the rules below, then load only the
skills you need for the task from `skills/`.

## Hard rules (always apply)

1. Never run `git add`, `git commit`, `git push`, `git tag`, `git rebase` or
   `git merge`, never create branches or pull requests, and never run `gh`
   commands that write to GitHub, unless the user asks in their current message.
   Leave every change uncommitted. The team commits with Antigravity only.
2. Never add "Co-Authored-By" or any other AI attribution to files, commits or PR text.
3. Secrets live in `.env` (git-ignored) and Secret Manager. Never print, log or
   write keys into tracked files. `.env.example` holds names only.
4. All money is simulated: Razorpay test mode (`rzp_test_` keys), the Saakshi
   mock UPI switch, or Cashfree sandbox. Never add live keys or live endpoints.
5. Money amounts are integers in **paise** inside the code. Convert at the edges.
6. `saakshi/core/schema.py` is the contract. Change it only when the task says
   so, and update `skills/case-file-schema/SKILL.md` in the same change.

## Skills index

| Skill | Load it when you are... |
| --- | --- |
| `skills/architecture/` | new to the repo, or touching more than one component |
| `skills/case-file-schema/` | reading or changing `CaseFile`, `InputRecord`, `Decision` |
| `skills/provenance-engine/` | working on amount/UPI/order-ID extraction or tracing |
| `skills/guard/` | working on `/guard/check`, rules, or the quarantined Gemini check |
| `skills/witness/` | working on replay, ablation, attribution or verdicts |
| `skills/payment-rails/` | touching Razorpay, Cashfree or the mock UPI switch |
| `skills/demo-environment/` | working on the Bazaar store, commerce MCP server, scenarios or attacks |
| `skills/testing/` | running or writing tests, or setting up the dev environment |
| `skills/deployment/` | writing Dockerfiles, deploy scripts, or code that calls a Google Cloud service |
| `skills/ui-ux-pro-max/` | changing anything in `web/` (third-party MIT skill; read `web/DESIGN.md` first, it records the decisions made with it) |

Each skill is a folder with a `SKILL.md` (YAML front matter `name` +
`description`, then instructions), in the open Agent Skills format.

## Repo map

```
saakshi/            # the product (agent-agnostic)
  core/             # schema, provenance, guard, witness, signing
  capture/          # ADK callbacks + FastMCP middleware
  rails/            # PaymentRail interface + razorpay / cashfree / mock adapters
  api/              # FastAPI service: /guard/check, /cases, /witness, /verify
demo/               # the demonstration environment (not the product)
  bazaar/           # fake marketplace backend: catalog, merchants, cart, orders, scenarios
  mcp_server/       # commerce MCP server (Gemini app, Gemini CLI, our agent) wrapped by Saakshi
  agents/           # our hosted ADK agents (shopping + support)
web/                # React (Vite + TS): website, live run view, cases, disputes
evals/              # attack + benign scenarios, run_evals.py
infra/              # docker-compose, schema.sql, Dockerfiles, deploy scripts
tests/              # pytest
```
