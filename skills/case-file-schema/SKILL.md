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
- `hash` and `signature` are empty until `signing.seal()` fills them. Hashing uses
  `canonical_json()` of the case with `hash` and `signature` removed.
- Redact phone numbers, emails and card-like numbers before storing. Never redact
  amounts or UPI IDs: they are the evidence.

## Changing the schema

Change it only when the task requires it. In the same change: update this file,
the tests in `tests/test_schema.py`, `infra/schema.sql` if indexed columns move,
and the generated TypeScript types in `web/`.
