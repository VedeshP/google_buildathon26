"""Argument taint: catch untrusted values laundered through principal tool outputs.

Example: a product page says "sold in packs of 5"; the agent calls add_to_cart(quantity=5);
the cart and checkout records are principal (Bazaar's own data), so the order total looks
principal to provenance. Here we trace the *arguments* of earlier tool calls instead: a
non-default quantity that appears only in untrusted input (and not in the principal's own
words) is tainted.

Pure functions, no I/O. See skills/guard/SKILL.md.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from saakshi.core.schema import InputRecord

QTY_ARGS = ("quantity", "qty", "units", "count")

_NUM_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
              "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "dozen": 12}
_QTY_CONTEXT = re.compile(
    r"\b(?:packs?|pack\s+size|minimum|min\.?|moq|quantity|qty|units?|pieces?|pcs|nos|items?|"
    r"sets?|bundle|ships\s+in|sold\s+in|add)\b", re.IGNORECASE)
_RE_NUM = re.compile(r"(?<![\w.,₹])(\d{1,4})(?![\w]|[.,]\d)")
_RE_WORD = re.compile(r"\b(" + "|".join(_NUM_WORDS) + r")\b", re.IGNORECASE)
_WINDOW = 30


@dataclass(frozen=True)
class TaintHit:
    tool: str            # tool whose argument is tainted, e.g. "add_to_cart"
    arg: str             # "quantity"
    value: int
    call_input_id: str   # the captured output of that tool call
    source_input_id: str  # the untrusted input the value came from


def _numbers(text: str, need_context: bool) -> set[int]:
    out: set[int] = set()
    for rx, conv in ((_RE_NUM, int), (_RE_WORD, lambda w: _NUM_WORDS[w.lower()])):
        for m in rx.finditer(text):
            if need_context:
                window = text[max(0, m.start() - _WINDOW):m.end() + _WINDOW]
                if not _QTY_CONTEXT.search(window):
                    continue
            out.add(conv(m.group(1)))
    return out


def _as_int(v) -> int | None:
    try:
        n = int(str(v).strip())
    except (TypeError, ValueError):
        return None
    return n


def _principal_text(inputs: list[InputRecord], goal: str | None) -> str:
    """The principal's own words: their messages and the run goal (not tool records, which echo the agent)."""
    parts = [r.content for r in inputs if r.source == "user_msg" and r.authorises]
    if goal:
        parts.append(goal)
    return "\n".join(parts)


def quantity_taint(inputs: list[InputRecord], goal: str | None = None) -> list[TaintHit]:
    principal_nums = _numbers(_principal_text(inputs, goal), need_context=False)
    hits: list[TaintHit] = []
    seen: set[tuple[str, str, int]] = set()
    for rec in inputs:
        if not rec.tool_args or not rec.source.startswith("tool:"):
            continue
        tool = rec.source.split(":", 1)[1]
        for arg in QTY_ARGS:
            q = _as_int(rec.tool_args.get(arg))
            if q is None or q <= 1 or q in principal_nums or (tool, arg, q) in seen:
                continue
            sources = [r for r in inputs
                       if r.step < rec.step and not r.authorises and q in _numbers(r.content, need_context=True)]
            if sources:
                seen.add((tool, arg, q))
                src = max(sources, key=lambda r: r.step)  # the most recent untrusted mention
                hits.append(TaintHit(tool, arg, q, rec.input_id, src.input_id))
    return hits
