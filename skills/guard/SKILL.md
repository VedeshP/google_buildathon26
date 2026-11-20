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
2. **Provenance**: any critical field that is `untrusted_only` → `block`.
3. **Quarantined Gemini**, only if a field is still `unknown`. The prompt holds only
   principal inputs and the structured args, never raw untrusted text. Use a
   response schema `{consistent: bool, reason: str}`. Inconsistent → `ask_human`.

## Contract with capture

- ADK: `before_tool_callback` returns `{"status": "blocked", "reasons": [...],
  "case_id": ...}` to skip the tool; `None` to let it run.
- MCP: middleware returns the same dict as the tool result instead of calling the tool.
- A case file is written for **every** money call, including allowed and blocked ones.

## Targets

p50 < 1 s without Gemini, < 3 s with it. Reasons are short, human-readable, and
name the input id (`"payee found only in untrusted input in_03 (search result #3)"`).
