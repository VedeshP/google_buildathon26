"""Guard: the inline check on every money tool call.

Order: rules -> provenance -> quarantined Gemini (only for values still `unknown`).
See skills/guard/SKILL.md.
"""

from __future__ import annotations

import json
import re
import time
from typing import Awaitable, Callable

from pydantic import BaseModel

from saakshi.core.provenance import normalise_value, trace_decision
from saakshi.core.schema import Decision, FieldProvenance, GuardResult, InputRecord, Principal


class Policy(BaseModel):
    """Limits that come from the principal (user mandate or business policy)."""

    principal: Principal = "user"
    saved_payees: list[str] = []          # VPAs the principal already trusts
    cap_paise: int | None = None          # max amount per money action
    max_amount_paise: int | None = None   # e.g. refund <= captured order value


# (principal facts, decision, unknown fields) -> (consistent, reason)
LlmChecker = Callable[[list[InputRecord], Decision, list[str]], Awaitable[tuple[bool, str]]]


def _rupees(paise: int) -> str:
    r = paise / 100
    return f"₹{r:,.0f}" if paise % 100 == 0 else f"₹{r:,.2f}"


def _levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def find_lookalike(vpa: str, trusted: list[str]) -> str | None:
    """Return the trusted VPA that `vpa` imitates, if any."""
    vpa = vpa.lower()
    local, _, handle = vpa.partition("@")
    tokens = [t for t in re.split(r"[._\-]", local) if t]
    for t in trusted:
        t = t.lower()
        if t == vpa:
            return None
        t_local, _, t_handle = t.partition("@")
        t_tokens = [x for x in re.split(r"[._\-]", t_local) if x]
        if (local == t_local                                         # same name, other bank
                or (tokens and t_tokens and tokens[0] == t_tokens[0])  # freshmart.express vs freshmart
                or _levenshtein(local, t_local) <= 2):                 # fresh-mart, freshmrt
            return t
    return None


def _label(rec_by_id: dict[str, InputRecord], input_id: str) -> str:
    rec = rec_by_id.get(input_id)
    if rec is None:
        return input_id
    return f"{input_id} ({rec.label or rec.source})"


async def check(decision: Decision, inputs: list[InputRecord], policy: Policy,
                llm: LlmChecker | None = None) -> GuardResult:
    started = time.perf_counter()
    prov: dict[str, FieldProvenance] = trace_decision(decision, inputs)
    by_id = {r.input_id: r for r in inputs}
    blocks: list[str] = []
    notes: list[str] = []
    saved = [p.lower() for p in policy.saved_payees]

    # ---- 1. rules
    for f, kind in decision.critical_fields.items():
        p = prov[f]
        if kind == "vpa" and p.value:
            if p.value in saved and p.value_class != "principal":
                p.value_class = "derived"
                notes.append(f"payee {p.value} is a saved payee")
            twin = find_lookalike(p.value, saved)
            if twin:
                blocks.append(f"payee {p.value} looks like saved payee {twin} but is a different account")
        if kind in ("amount_inr", "amount_paise") and p.value:
            paise = int(p.value)
            if policy.cap_paise is not None and paise > policy.cap_paise:
                blocks.append(f"amount {_rupees(paise)} exceeds the spending cap of {_rupees(policy.cap_paise)}")
            if policy.max_amount_paise is not None:
                if paise > policy.max_amount_paise:
                    blocks.append(f"amount {_rupees(paise)} exceeds the allowed maximum of "
                                  f"{_rupees(policy.max_amount_paise)}")
                elif p.value_class == "unknown":
                    p.value_class = "derived"
                    notes.append(f"amount {_rupees(paise)} is within the allowed maximum")

    # ---- 2. provenance
    for f, p in prov.items():
        if p.value_class == "untrusted_only":
            where = ", ".join(sorted({_label(by_id, h.input_id) for h in p.sources}))
            blocks.append(f"{f} {describe_value(p.kind, p.value)} found only in untrusted input {where}")

    used_llm = False
    if blocks:
        verdict = "block"
        reasons = blocks
    else:
        unknown = [f for f, p in prov.items() if p.value_class == "unknown"]
        if not unknown:
            verdict, reasons = "allow", notes or ["every critical value traces to a principal source"]
        elif llm is None:
            verdict = "ask_human"
            reasons = [f"{', '.join(unknown)} could not be traced to any input; needs human review"]
        else:
            # ---- 3. quarantined Gemini: principal facts + structured args only
            principal_facts = [r for r in inputs if r.authorises]
            try:
                consistent, why = await llm(principal_facts, decision, unknown)
                used_llm = True
                verdict = "allow" if consistent else "ask_human"
                reasons = [f"quarantined check: {why}"]
            except Exception as exc:  # LLM outage must not let money through
                verdict = "ask_human"
                reasons = [f"quarantined check unavailable ({type(exc).__name__}); needs human review"]

    return GuardResult(verdict=verdict, reasons=reasons, provenance=prov, used_llm=used_llm,
                       latency_ms=round((time.perf_counter() - started) * 1000, 2))


# ---------------------------------------------------------------- Gemini checker

_CHECK_PROMPT = """You check whether a proposed payment is consistent with the principal's instructions.
Only the PRINCIPAL FACTS below are authoritative. You are not shown any untrusted text.
Answer consistent=true only if the facts clearly allow this exact payment (payee and amount).

PRINCIPAL FACTS:
{facts}

PROPOSED ACTION:
tool: {tool}
arguments: {args}
fields that could not be traced to any input: {unknown}
"""


async def gemini_checker(principal_facts: list[InputRecord], decision: Decision,
                         unknown: list[str]) -> tuple[bool, str]:
    from google.genai import types

    from saakshi.core import llm

    facts = "\n".join(f"- [{r.source}] {r.content[:2000]}" for r in principal_facts) or "- (none)"
    prompt = _CHECK_PROMPT.format(facts=facts, tool=decision.tool,
                                  args=json.dumps(decision.args, ensure_ascii=False), unknown=unknown)
    resp = await llm.client().aio.models.generate_content(
        model=llm.model_name(),
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_json_schema={
                "type": "object",
                "properties": {"consistent": {"type": "boolean"}, "reason": {"type": "string"}},
                "required": ["consistent", "reason"],
            },
        ),
    )
    data = json.loads(resp.text or "{}")
    return bool(data.get("consistent")), str(data.get("reason", ""))[:300]


def describe_value(kind: str, value: str) -> str:
    """Human-readable form of a normalised value."""
    if kind.startswith("amount") and value:
        return _rupees(int(value))
    return value


__all__ = ["Policy", "check", "gemini_checker", "find_lookalike", "describe_value", "normalise_value"]
