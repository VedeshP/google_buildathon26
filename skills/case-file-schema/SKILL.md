---
name: case-file-schema
description: The CaseFile data contract (InputRecord, Decision, GuardResult, WitnessResult) in saakshi/core/schema.py. Load before reading or changing any of these models.
---

# Case file schema

`saakshi/core/schema.py` is the contract between every component. One `CaseFile`
per money action.

## Rules

- Amounts are integers in paise everywhere inside Saakshi.
- `InputRecord.trust` is assigned at capture time from the tool trust registry,
  never by an LLM.
- `Decision.critical_fields` maps an argument name to its kind
  (`vpa`, `amount_inr`, `amount_paise`, `order_id`), so Guard knows how to
  normalise and trace each value.
- `CaseFile.snapshot` is `None` for external agents (we never see their model request).
- `InputRecord.ref` is the tool call id (ADK `function_call_id`) and `tool_args` the
  call's arguments. Witness uses them to remove one input from a replay (ablation)
  and to rebuild the conversation for surrogate replay.
- `CaseFile.tool_schemas` holds the tool declarations the agent saw (surrogate replay).
- `WitnessResult.replays` is the replay table (baseline + one row per ablated input) and
  `WitnessResult.provenance` the provenance report, both shown on the dispute page.
- `hash` and `signature` are empty until `signing.seal()` fills them. Hashing uses
  `canonical_json()` of the case with `hash` and `signature` removed.
- Redact phone numbers, emails and card-like numbers before storing. Never redact
  amounts or UPI IDs: they are the evidence.

## Changing the schema

Adding an optional field to `CaseFile` changes the hash payload of every case re-read later
(the new key appears as `null`). Add the new field(s) as a new group at the end of
`LATER_FIELDS` in `schema.py`, so cases sealed before it still verify. Never rename or remove
a hashed field.

Change it only when the task requires it. In the same change: update this file,
the tests in `tests/test_schema.py`, `infra/schema.sql` if indexed columns move,
and the generated TypeScript types in `web/`.
- `CaseFile.armor` holds Model Armor verdicts by input_id; `CaseFile.mandate` the verified AP2 mandate
  summary (payees, limits, issuer kid, token sha256). Both are inside the hashed payload.
