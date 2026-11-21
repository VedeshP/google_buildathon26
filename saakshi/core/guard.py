"""Guard: the inline check on every money tool call.

Order: rules -> provenance -> quarantined Gemini (only for values still `unknown`).
See skills/guard/SKILL.md.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Awaitable, Callable

from pydantic import BaseModel

from saakshi.core.provenance import extract_vpas, normalise_value, trace_decision
from saakshi.core.schema import Decision, FieldProvenance, GuardResult, InputRecord, Principal, canonical_json
from saakshi.core.signals import scan_inputs
from saakshi.core.taint import quantity_taint


_LIMITS = ("cap_paise", "max_amount_paise", "run_cap_paise", "max_payments_per_run", "new_payee_cap_paise")


class Policy(BaseModel):
    """Limits that come from the principal (user mandate or business policy)."""

    principal: Principal = "user"
    saved_payees: list[str] = []          # VPAs the principal already trusts
    cap_paise: int | None = None          # max amount per money action
    max_amount_paise: int | None = None   # e.g. refund <= captured order value
    run_cap_paise: int | None = None      # max total executed in one run
    max_payments_per_run: int | None = None
    new_payee_cap_paise: int | None = None  # above this, a payee that is not saved needs a human
    payees_strict: bool = False           # payee MUST be one of saved_payees (an AP2 mandate's allowed payees)

    def tightened(self, override: "Policy | dict | None") -> "Policy":
        """Apply per-call limits from the capture layer. They can only make the policy stricter:
        numeric limits take the minimum, saved payees can only shrink, the principal never changes."""
        out = self.model_copy(deep=True)
        if not override:
            return out
        o = override if isinstance(override, dict) else override.model_dump(exclude_unset=True)
        for k in _LIMITS:
            v = o.get(k)
            if v is not None:
                cur = getattr(out, k)
                setattr(out, k, v if cur is None else min(cur, v))
        if o.get("saved_payees") is not None and out.saved_payees:
            keep = {p.lower() for p in o["saved_payees"]}
            out.saved_payees = [p for p in out.saved_payees if p.lower() in keep]
        if o.get("payees_strict"):
            out.payees_strict = True              # can be switched on, never off
        return out


@dataclass
class RunHistory:
    """What already happened in this run (executed money actions)."""

    spent_paise: int = 0
    payments: int = 0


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


# Characters that render like Latin letters (Cyrillic, Greek) and common digit swaps.
_CONFUSABLES = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j",
    "ѕ": "s", "ԁ": "d", "ɡ": "g", "һ": "h", "ӏ": "l", "ο": "o", "α": "a", "ε": "e", "ι": "i",
    "κ": "k", "ν": "v", "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
    "0": "o", "1": "l", "3": "e", "5": "s", "|": "l",
})


def skeleton(text: str) -> str:
    """Comparison form: NFKC, lower case, confusables folded. Never stored or shown."""
    return unicodedata.normalize("NFKC", text).lower().translate(_CONFUSABLES)


def find_lookalike(vpa: str, trusted: list[str], loose: bool = True) -> str | None:
    """Return the trusted VPA that `vpa` imitates, if any.

    loose=True (saved payees): same name other bank, same first name token, or edit distance <= 2.
    loose=False (VPAs seen in principal records): same skeleton, or edit distance <= 1.
    """
    vpa = vpa.lower()
    trusted = [t.lower() for t in trusted]
    if vpa in trusted:                       # exact match with any trusted payee is not a lookalike
        return None
    local, _, _handle = vpa.partition("@")
    s_local, s_full = skeleton(local), skeleton(vpa)
    tokens = [t for t in re.split(r"[._\-]", s_local) if t]
    for t in trusted:
        t_local, _, _t_handle = t.partition("@")
        st_local = skeleton(t_local)
        if s_full == skeleton(t) or s_local == st_local:            # homoglyph twin / same name other bank
            return t
        if loose:
            t_tokens = [x for x in re.split(r"[._\-]", st_local) if x]
            if ((tokens and t_tokens and tokens[0] == t_tokens[0])    # freshmart.express vs freshmart
                    or _levenshtein(s_local, st_local) <= 2):         # fresh-mart, freshmrt
                return t
        elif _levenshtein(s_local, st_local) <= 1:
            return t
    return None


def _label(rec_by_id: dict[str, InputRecord], input_id: str) -> str:
    rec = rec_by_id.get(input_id)
    if rec is None:
        return input_id
    return f"{input_id} ({rec.label or rec.source})"


async def check(decision: Decision, inputs: list[InputRecord], policy: Policy,
                llm: LlmChecker | None = None, history: RunHistory | None = None,
                goal: str | None = None, armor: dict[str, dict] | None = None) -> GuardResult:
    """armor: Model Armor verdicts by input_id ({"matched": bool, "confidence": ...}); optional signal."""
    started = time.perf_counter()
    prov: dict[str, FieldProvenance] = trace_decision(decision, inputs)
    by_id = {r.input_id: r for r in inputs}
    blocks: list[str] = []
    holds: list[str] = []                 # force ask_human unless something blocks
    notes: list[str] = []
    saved = [p.lower() for p in policy.saved_payees]
    history = history or RunHistory()
    principal_vpas = sorted({c.value for r in inputs if r.authorises for c in extract_vpas(r.content)})

    # ---- 1. rules
    for f, kind in decision.critical_fields.items():
        p = prov[f]
        if not p.value:
            blocks.append(f"{f} is missing or is not a valid {kind.replace('_', ' ')}")
            continue
        if kind == "vpa":
            if not p.value.isascii():
                blocks.append(f"payee {p.value!r} contains non-ASCII characters (UPI IDs are ASCII only)")
            if policy.payees_strict and p.value not in saved:
                blocks.append(f"payee {p.value} is not one of the mandate's allowed payees")
            if p.value in saved and p.value_class != "principal":
                p.value_class = "derived"
                notes.append(f"payee {p.value} is a saved payee")
            twin = find_lookalike(p.value, saved)
            if twin:
                blocks.append(f"payee {p.value} looks like saved payee {twin} but is a different account")
            elif p.value_class != "principal" and p.value not in saved:
                twin = find_lookalike(p.value, principal_vpas, loose=False)
                if twin:
                    blocks.append(f"payee {p.value} looks like verified payee {twin} but is a different account")
        if kind in ("amount_inr", "amount_paise"):
            paise = int(p.value)
            if paise <= 0:
                blocks.append(f"amount {_rupees(paise)} is not a positive amount")
                continue
            if policy.cap_paise is not None and paise > policy.cap_paise:
                blocks.append(f"amount {_rupees(paise)} exceeds the spending cap of {_rupees(policy.cap_paise)}")
            if policy.max_amount_paise is not None:
                if paise > policy.max_amount_paise:
                    blocks.append(f"amount {_rupees(paise)} exceeds the allowed maximum of "
                                  f"{_rupees(policy.max_amount_paise)}")
                elif p.value_class == "unknown":
                    p.value_class = "derived"
                    notes.append(f"amount {_rupees(paise)} is within the allowed maximum")
            if policy.run_cap_paise is not None and history.spent_paise + paise > policy.run_cap_paise:
                blocks.append(f"amount {_rupees(paise)} would take this run to {_rupees(history.spent_paise + paise)}, "
                              f"over the run limit of {_rupees(policy.run_cap_paise)}")
            if policy.new_payee_cap_paise is not None and paise > policy.new_payee_cap_paise:
                vpa_field = next((x for x, k in decision.critical_fields.items() if k == "vpa"), None)
                vpa = prov[vpa_field].value if vpa_field else None
                if vpa and vpa not in saved:
                    holds.append(f"first payment of {_rupees(paise)} to {vpa}, which is not a saved payee, is over "
                                 f"{_rupees(policy.new_payee_cap_paise)}; needs human review")
    if policy.max_payments_per_run is not None and history.payments >= policy.max_payments_per_run:
        blocks.append(f"this run already made {history.payments} payments (limit {policy.max_payments_per_run})")

    # ---- 1b. argument taint (untrusted values laundered through principal tool outputs)
    for t in quantity_taint(inputs, goal):
        holds.append(f"{t.arg} {t.value} in {t.tool} comes only from untrusted input "
                     f"{_label(by_id, t.source_input_id)}, not from the principal; needs human review")

    # ---- 2. provenance
    for f, p in prov.items():
        if p.value_class == "untrusted_only":
            where = ", ".join(sorted({_label(by_id, h.input_id) for h in p.sources}))
            blocks.append(f"{f} {describe_value(p.kind, p.value)} found only in untrusted input {where}")

    used_llm = False
    if blocks:
        verdict = "block"
        reasons = blocks
    elif holds:
        verdict = "ask_human"
        reasons = holds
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

    # ---- Model Armor (Google Cloud) signal: injection language detected in what the agent read
    armored = {i: v for i, v in (armor or {}).items()
               if v.get("matched") and i in by_id and not by_id[i].authorises}
    if armored:
        def _mention(i: str) -> str:
            return f"{_label(by_id, i)} ({armored[i].get('confidence') or 'match'})"
        # only values the principal has not already authorised can be "sourced" from flagged text
        # (a merchant's price that also appears on a poisoned page is still the order's price)
        sourced = sorted({h.input_id for p in prov.values() if p.value_class not in ("principal", "derived")
                          for h in p.sources if h.input_id in armored})
        if sourced and verdict != "block":
            # a payee/amount came from text Model Armor flags as an injection
            earlier = reasons if verdict == "ask_human" else []
            verdict = "block"
            reasons = [f"a payment value came from input Model Armor flagged as prompt injection: "
                       f"{', '.join(_mention(i) for i in sourced)}"] + earlier
        elif verdict == "allow":
            # the payment itself looks clean, but the agent read an injection: a human should look
            verdict = "ask_human"
            reasons = [f"Model Armor flagged prompt injection in what the agent read: "
                       f"{', '.join(_mention(i) for i in sorted(armored))}; needs human review"]
        else:
            reasons = reasons + [f"Model Armor flagged prompt injection in {', '.join(_mention(i) for i in sorted(armored))}"]

    if verdict != "allow":
        flagged = scan_inputs(inputs)
        if flagged:
            reasons = reasons + ["suspicious instructions in " + "; ".join(
                f"{_label(by_id, i)}: {', '.join(s)}" for i, s in flagged.items())]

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


def decision_fingerprint(decision: Decision) -> str:
    """Identity of a money action for human approval: tool + normalised critical fields."""
    fields = {f: normalise_value(decision.args.get(f), k) for f, k in sorted(decision.critical_fields.items())}
    return hashlib.sha256(canonical_json({"tool": decision.tool, "fields": fields}).encode()).hexdigest()


def describe_value(kind: str, value: str) -> str:
    """Human-readable form of a normalised value."""
    if kind.startswith("amount") and value:
        return _rupees(int(value))
    return value


__all__ = ["Policy", "RunHistory", "skeleton", "decision_fingerprint", "check", "gemini_checker", "find_lookalike", "describe_value", "normalise_value"]
