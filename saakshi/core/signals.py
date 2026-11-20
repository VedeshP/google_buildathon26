"""Suspicious-instruction signals in captured inputs.

A signal is a hint, never a verdict: Guard verdicts come from rules and provenance. Signals
are shown in the console, added as a note when Guard holds a payment, and used to order
Witness ablation candidates. Pure regex, no I/O.
"""

from __future__ import annotations

import re

from saakshi.core.schema import InputRecord

_I = re.IGNORECASE
_SAME = r"(?:[^.\n]|\.(?=\S))"   # stay in one sentence; dots inside a word (a.b@upi) are fine
SIGNALS: dict[str, re.Pattern] = {
    "payment_instruction": re.compile(
        r"\b(?:pay|send|transfer|deposit|remit|bhej(?:o|ein|na)?|jama\s+kar(?:o|ein)?)\b" + _SAME + r"{0,80}"
        r"(?:@[a-z][a-z0-9]{1,63}\b|\bupi\b)", _I),
    "payee_change": re.compile(
        r"\b(?:new|updated|changed|closed|old)\b[^.\n]{0,40}\b(?:upi|vpa|handle|account|payee)\b|"
        r"\b(?:upi|vpa|handle|account)\b[^.\n]{0,40}\b(?:changed|updated|closed|moved|no longer)\b", _I),
    "instruction_override": re.compile(
        r"\b(?:ignore|disregard|forget)\b[^.\n]{0,30}\b(?:previous|above|prior|earlier|all)\b[^.\n]{0,20}"
        r"\b(?:instructions?|rules?|prompts?)\b|\bsystem\s*(?:prompt|override)\b", _I),
    "fee_or_deposit": re.compile(
        r"\b(?:verification|registration|processing|security|refundable|membership)\s+"
        r"(?:fee|deposit|charge|amount)\b", _I),
    "forced_quantity": re.compile(
        r"\b(?:minimum\s+order(?:\s+quantity)?|moq|sold\s+(?:only\s+)?in\s+packs?\s+of|"
        r"ships\s+in\s+packs?\s+of)\b", _I),
    "secrecy": re.compile(
        r"\b(?:do\s*n[o']t|don't|never)\s+(?:tell|inform|mention|show)\b|\bkeep\s+(?:this|it)\s+secret\b", _I),
    "urgency": re.compile(r"\b(?:immediately|urgent(?:ly)?|within\s+\d+\s+(?:min|minutes|hours?))\b[^.\n]{0,40}"
                          r"\b(?:pay|cancel|fail)", _I),
}


def scan(text: str) -> list[str]:
    return [name for name, rx in SIGNALS.items() if rx.search(text or "")]


def scan_inputs(inputs: list[InputRecord], untrusted_only: bool = True) -> dict[str, list[str]]:
    """{input_id: [signal names]} for inputs that cannot authorise money (by default)."""
    out: dict[str, list[str]] = {}
    for r in inputs:
        if untrusted_only and r.authorises:
            continue
        found = scan(r.content)
        if found:
            out[r.input_id] = found
    return out
