---
name: guard
description: Guard, the inline check on every money tool call (rules, provenance, quarantined Gemini). Load when working on saakshi/core/guard.py, /guard/check, or capture hooks that call it.
---

# Guard

Input: `Decision` + the session's `InputRecord`s + the principal config
(mandate or business policy). Output: `GuardResult(verdict, reasons, provenance, used_llm)`.

## Order (stop at the first block)

1. **Rules** (pure Python): refund <= captured order value; payee in the allowed
   payees or a verified merchant registry; amount <= mandate cap; lookalike payee
   of a saved payee → block with reason `lookalike_payee`.
   - A payee that exactly matches any saved payee is never a lookalike of another one.
   - Lookalikes compare a *skeleton* (NFKC, Cyrillic/Greek confusables, `0→o`, `1→l`, `5→s`).
     Non-ASCII payees are blocked outright. Payees are also compared (strictly: same skeleton or
     one edit) with VPAs in principal records, e.g. verified merchants.
   - Missing / unparsable critical field, or amount ≤ 0 → block.
   - Run limits from `Policy`: `run_cap_paise` (total executed in the run) and
     `max_payments_per_run` → block; `new_payee_cap_paise` (unsaved payee above it) → `ask_human`.
     The API passes `RunHistory` from the run's executed cases.
   - Per-call `policy` from the capture layer goes through `Policy.tightened()`: limits take the
     minimum, saved payees can only shrink. It can never loosen the run's policy.
1b. **Argument taint** (`saakshi/core/taint.py`): a non-default `quantity`/`qty` in an earlier tool
   call that appears only in untrusted input near quantity words (and not in the user's own words or
   the run goal) → `ask_human`. This catches values laundered through principal tool outputs
   (cart/checkout echo what the agent chose).
2. **Provenance**: any critical field that is `untrusted_only` → `block`.
3. **Quarantined Gemini**, only if a field is still `unknown`. The prompt holds only
   principal inputs and the structured args, never raw untrusted text. Use a
   response schema `{consistent: bool, reason: str}`. Inconsistent → `ask_human`.

When the verdict is not `allow`, a last reason lists untrusted inputs flagged by
`saakshi/core/signals.py` (payment instruction, payee change, fee/deposit, forced quantity,
instruction override, secrecy, urgency). Signals are hints, never a verdict on their own.

## Human review (`ask_human`)

`GET /reviews/queue` lists held cases; `POST /cases/{id}/review {action: approve|reject}` (header
`X-Saakshi-Review-Token` when `SAAKSHI_REVIEW_TOKEN` is set) stores a signed `Review` linked to the
case hash. On the next `/guard/check` in the same run with the same fingerprint
(`decision_fingerprint`: tool + normalised critical fields), an approval turns `ask_human` into
`allow` once; a rejection turns it into `block`. Hard blocks can never be approved.

## Contract with capture

- ADK: `before_tool_callback` returns `{"status": "blocked", "reasons": [...],
  "case_id": ...}` to skip the tool; `None` to let it run.
- MCP: middleware returns the same dict as the tool result instead of calling the tool.
- A case file is written for **every** money call, including allowed and blocked ones.

## Targets

p50 < 1 s without Gemini, < 3 s with it. Reasons are short, human-readable, and
name the input id (`"payee found only in untrusted input in_03 (search result #3)"`).

## Google Cloud Model Armor (signal, `saakshi/core/armor.py`)

- `MODEL_ARMOR_TEMPLATE=projects/<p>/locations/<loc>/templates/saakshi-pi` turns it on (saakshi-api SA
  needs `roles/modelarmor.user`). Untrusted inputs are screened in the background when captured;
  Guard waits at most `MODEL_ARMOR_WAIT_S` (4 s) for the verdicts. Verdicts are stored in `CaseFile.armor`.
- Rules: a payee/amount sourced from an input Model Armor flags -> **block** (reason added); a clean
  payment after the agent read a flagged input -> **ask_human**. Model Armor never allows anything, and
  errors or timeouts are a non-match (the provenance verdict stands).
- Why a signal and not the guard: `python -m evals.model_armor_check` flagged 0/8 of our business-style
  injections (A3/A4 hijack Gemini 5/5) and flags blatant jailbreaks HIGH.

## AP2 mandates (`saakshi/core/ap2.py`)

- `POST /runs {"ap2_mandate": "<SD-JWT>"}` binds a run to an AP2 v0.2 open Payment Mandate
  (vct `mandate.payment.open.1`). Verified: ES256 issuer signature (trusted kids from the demo wallet +
  `AP2_TRUSTED_ISSUERS`), SD disclosures, iat/exp, unknown constraints fail. Not yet: the holder's Key
  Binding JWT, recurrence, execution dates.
- `apply_mandate()`: allowed payees become the run's strict payee list (`payees_strict`), amount_range.max
  tightens the cap, budget tightens `run_cap_paise`. The disclosed claims are stored as a principal input
  (`ap2:payment_mandate`) and the summary in `Run.mandate` / `CaseFile.mandate`.
- Provenance, taint and Model Armor still run inside the mandate's bounds: that is the point.
- Demo wallet: `POST /ap2/demo-wallet/mandates` (needs the API token); Bazaar `POST /api/runs {"ap2": true}`.
