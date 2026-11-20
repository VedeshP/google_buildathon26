---
name: provenance-engine
description: Deterministic extraction and tracing of amounts, UPI IDs and order IDs across captured inputs (saakshi/core/provenance.py). Load when changing amount parsing, VPA matching, or value classification.
---

# Provenance engine

Pure functions, no LLM, no I/O. It must be fast (< 50 ms per check) and fully unit-tested.

## API

- `normalise_amount(text) -> int | None`: one amount string to paise.
  Handles `₹`, `Rs.`, `INR`, `rupees`, `/-`, `5,000`, Indian grouping `1,00,000`,
  decimals, `5k`, `5 thousand`, `1.5 lakh`, `2 crore`, and words (`five thousand`).
- `extract_amounts(text)`, `extract_vpas(text)`, `extract_order_ids(text)`:
  every candidate with character offsets (`start`, `end`) for highlighting.
- `trace(kind, value, inputs) -> Trace`: every input that contains the value, and
  its class.

## Classes

| Class | Meaning | Guard action |
| --- | --- | --- |
| `principal` | found (strong match) in a principal input | pass |
| `untrusted_only` | found only in counterparty / untrusted / non-principal memory | **block** |
| `unknown` | not found anywhere | rules, then quarantined Gemini |
| `derived` | set by Guard when a rule explains the value (e.g. refund <= order value) | pass |

## Match strength

- **Strong**: currency-marked amounts, amounts with a magnitude word, amounts under
  an amount-like JSON key (`amount`, `price`, `total`, `fee`, `cost`, `value`;
  keys containing `paise` are read as paise), every VPA and order ID.
- **Weak**: a bare number. A weak match never makes a value `principal`
  (an attacker could pick an amount that happens to equal a phone digit group),
  but it is still listed as a source.

## VPAs

`name@handle`, lower-cased. The handle has no dot, which separates VPAs from
emails (`a@gmail.com` is not a VPA). Trailing sentence punctuation is ignored.
Lookalike detection (e.g. `freshmart.express@okxyz` vs `freshmart@oksbi`) lives in Guard.
