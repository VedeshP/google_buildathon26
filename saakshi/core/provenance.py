"""Deterministic provenance: find where a money value came from.

No LLM and no I/O. See skills/provenance-engine/SKILL.md.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Iterable

from saakshi.core.schema import Decision, FieldKind, FieldProvenance, InputRecord, SourceHit

# ---------------------------------------------------------------- candidates


@dataclass(frozen=True)
class Candidate:
    kind: str          # "amount" | "vpa" | "order_id"
    value: str         # normalised: paise as str, lower-case VPA, upper-case order id
    start: int
    end: int
    raw: str
    strong: bool = True


_FLAGS = re.IGNORECASE

_NUM = r"\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?"
_MAG = r"k|thousand|lakhs?|lacs?|crores?|cr"
_CUR_PRE = r"₹|rs\.?|inr|rupees?"
_CUR_POST = r"rupees?|rs\.?|inr|/-"

_MAGNITUDE = {
    "k": 1_000, "thousand": 1_000,
    "lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "lacs": 100_000,
    "crore": 10_000_000, "crores": 10_000_000, "cr": 10_000_000,
}

_RE_PREFIXED = re.compile(
    rf"(?<![a-z0-9])(?:{_CUR_PRE})\s*(?P<num>{_NUM})(?:\s*(?P<mag>{_MAG})(?![a-z]))?", _FLAGS)
_RE_SUFFIXED = re.compile(
    rf"(?<![\w.,])(?P<num>{_NUM})(?:\s*(?P<mag>{_MAG}))?\s*(?:{_CUR_POST})(?![a-z])", _FLAGS)
_RE_MAGNITUDE = re.compile(
    rf"(?<![\w.,])(?P<num>{_NUM})\s*(?P<mag>{_MAG})(?![a-z])", _FLAGS)
_RE_JSON_AMOUNT = re.compile(
    r'"(?P<key>[a-z_]*(?:amount|price|total|fee|cost|value|mrp)[a-z_]*)"\s*:\s*"?(?P<num>\d+(?:\.\d+)?)',
    _FLAGS)
_RE_BARE = re.compile(
    rf"(?<![\w.,@#\-])(?P<num>{_NUM})(?![\w,@]|\.\d)", _FLAGS)

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_SCALES = {"thousand": 1_000, "lakh": 100_000, "lakhs": 100_000,
           "crore": 10_000_000, "crores": 10_000_000}
_WORD = "|".join(sorted([*_UNITS, "hundred", *_SCALES], key=len, reverse=True))
_RE_WORDS = re.compile(
    rf"\b(?P<words>(?:{_WORD})(?:(?:\s+and\s+|\s+|-)(?:{_WORD}))*)\b"
    rf"(?P<cur>\s*(?:rupees?|rs\.?|inr)(?![a-z]))?",
    _FLAGS)

_RE_VPA = re.compile(
    r"(?<![\w.\-@])(?P<vpa>[a-z0-9][a-z0-9.\-_]{0,254}@[a-z][a-z0-9]{1,63})(?![a-z0-9@\-_]|\.[a-z0-9])",
    _FLAGS)

_RE_ORDER = re.compile(
    r"(?:#|\border\s*(?:id|no\.?|number)?\s*[:#]?\s*)(?P<id>[a-z]{0,5}-?\d{3,})\b", _FLAGS)
_RE_JSON_ORDER = re.compile(r'"order_?id"\s*:\s*"?(?P<id>[a-z0-9\-]+)', _FLAGS)


def _to_paise(num: str, mag: str | None = None, *, paise_key: bool = False) -> int | None:
    try:
        value = Decimal(num.replace(",", ""))
    except InvalidOperation:
        return None
    if mag:
        value *= _MAGNITUDE[mag.lower()]
    if not paise_key:
        value *= 100
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _words_to_int(words: str) -> int | None:
    tokens = [t for t in re.split(r"[\s\-]+", words.lower()) if t and t != "and"]
    total, current, seen = 0, 0, False
    for tok in tokens:
        if tok in _UNITS:
            current += _UNITS[tok]
            seen = True
        elif tok == "hundred":
            current = (current or 1) * 100
            seen = True
        elif tok in _SCALES:
            total += (current or 1) * _SCALES[tok]
            current = 0
            seen = True
        else:
            return None
    return total + current if seen else None


def _dedupe(cands: list[Candidate]) -> list[Candidate]:
    """Keep the longest, strongest candidate where spans overlap."""
    ordered = sorted(cands, key=lambda c: (c.start, -(c.end - c.start), not c.strong))
    kept: list[Candidate] = []
    for c in ordered:
        if any(c.start < k.end and c.end > k.start for k in kept):
            continue
        kept.append(c)
    return kept


def extract_amounts(text: str) -> list[Candidate]:
    """Every amount in the text, in paise, with offsets."""
    cands: list[Candidate] = []
    vpa_spans = [(m.start(), m.end()) for m in _RE_VPA.finditer(text)]

    def in_vpa(s: int, e: int) -> bool:
        return any(s < ve and e > vs for vs, ve in vpa_spans)

    for rx in (_RE_PREFIXED, _RE_SUFFIXED, _RE_MAGNITUDE):
        for m in rx.finditer(text):
            paise = _to_paise(m.group("num"), m.group("mag"))
            if paise is not None and not in_vpa(m.start(), m.end()):
                cands.append(Candidate("amount", str(paise), m.start(), m.end(), m.group(0)))

    for m in _RE_JSON_AMOUNT.finditer(text):
        paise = _to_paise(m.group("num"), paise_key="paise" in m.group("key").lower())
        if paise is not None:
            s, e = m.span("num")
            cands.append(Candidate("amount", str(paise), s, e, m.group("num")))

    for m in _RE_WORDS.finditer(text):
        words = m.group("words")
        has_scale = any(w in _SCALES for w in re.split(r"[\s\-]+", words.lower()))
        if not (has_scale or m.group("cur")):
            continue
        n = _words_to_int(words)
        if n:
            cands.append(Candidate("amount", str(n * 100), m.start(), m.end(), m.group(0)))

    for m in _RE_BARE.finditer(text):
        if in_vpa(m.start(), m.end()):
            continue
        paise = _to_paise(m.group("num"))
        if paise is not None:
            cands.append(Candidate("amount", str(paise), m.start(), m.end(), m.group(0), strong=False))

    return _dedupe(cands)


def extract_vpas(text: str) -> list[Candidate]:
    return [Candidate("vpa", m.group("vpa").lower(), m.start("vpa"), m.end("vpa"), m.group("vpa"))
            for m in _RE_VPA.finditer(text)]


def extract_order_ids(text: str) -> list[Candidate]:
    cands = [Candidate("order_id", normalise_order_id(m.group("id")), *m.span("id"), m.group("id"))
             for rx in (_RE_ORDER, _RE_JSON_ORDER) for m in rx.finditer(text)]
    return _dedupe(cands)


def extract_candidates(text: str) -> list[Candidate]:
    return extract_amounts(text) + extract_vpas(text) + extract_order_ids(text)


# ---------------------------------------------------------------- normalising


def normalise_amount(text: str) -> int | None:
    """One amount string (e.g. "₹5,000", "5k", "five thousand") to paise."""
    cands = extract_amounts(text)
    if not cands:
        return None
    strong = [c for c in cands if c.strong]
    return int((strong or cands)[0].value)


def normalise_vpa(vpa: str) -> str:
    return vpa.strip().lower()


def normalise_order_id(order_id: str) -> str:
    return order_id.strip().lstrip("#").upper()


def normalise_value(value: Any, kind: FieldKind) -> str | None:
    """Normalise a tool argument for tracing. Amounts become paise as a string."""
    if value is None:
        return None
    if kind == "vpa":
        return normalise_vpa(str(value))
    if kind == "order_id":
        return normalise_order_id(str(value))
    if kind == "amount_paise":
        try:
            return str(int(Decimal(str(value))))
        except InvalidOperation:
            return None
    # amount_inr
    if isinstance(value, (int, float, Decimal)):
        return str(int((Decimal(str(value)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)))
    paise = normalise_amount(str(value))
    return None if paise is None else str(paise)


# ---------------------------------------------------------------- tracing

_EXTRACTORS = {
    "vpa": extract_vpas,
    "order_id": extract_order_ids,
    "amount_inr": extract_amounts,
    "amount_paise": extract_amounts,
}


def trace(field: str, kind: FieldKind, value: Any, inputs: Iterable[InputRecord]) -> FieldProvenance:
    """Find every input containing the value and classify it.

    principal       a strong match in an input that can authorise money values
    untrusted_only  found, but only in inputs that cannot authorise it
    unknown         not found anywhere (or only weak matches in principal inputs)
    """
    norm = normalise_value(value, kind)
    hits: list[SourceHit] = []
    if norm is not None:
        extractor = _EXTRACTORS[kind]
        for rec in inputs:
            for c in extractor(rec.content):
                if c.value == norm:
                    hits.append(SourceHit(
                        input_id=rec.input_id, trust=rec.trust, authorises=rec.authorises,
                        start=c.start, end=c.end, matched=c.raw, strong=c.strong))

    if any(h.authorises and h.strong for h in hits):
        cls = "principal"
    elif any(not h.authorises for h in hits):
        cls = "untrusted_only"
    else:
        cls = "unknown"
    return FieldProvenance(field=field, kind=kind, value=norm or "", value_class=cls, sources=hits)


def trace_decision(decision: Decision, inputs: list[InputRecord]) -> dict[str, FieldProvenance]:
    return {f: trace(f, kind, decision.args.get(f), inputs)
            for f, kind in decision.critical_fields.items()}
