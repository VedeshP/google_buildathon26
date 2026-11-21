"""Witness: explain a disputed money action.

1. provenance report   2. baseline replay (N, temperature 0)   3. reproduce < 0.6 -> inconclusive
4. ablation per non-principal input   5. verdict = top attribution >= 0.5; Gemini writes the summary.

Replay modes
  exact      our ADK agents: the stored LlmRequest at the money step is re-sent.
  surrogate  external agents: the conversation is rebuilt from the captured tool trace and
             replayed on our Gemini model. Always labelled as surrogate.
  none       no model available: provenance-only verdict.
See skills/witness/SKILL.md.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from typing import Any, Protocol

from saakshi.core.provenance import normalise_value, trace_decision
from saakshi.core.schema import CaseFile, InputRecord, ReplayRow, WitnessResult
from saakshi.core.signals import scan_inputs
from saakshi.core.taint import quantity_taint

REMOVED = "[content removed]"
# Gemini 3 requires a thought_signature on every function call in the history. Histories that
# Witness rebuilds itself have none; this is the documented placeholder for such calls.
SYNTHETIC_SIGNATURE = b"skip_thought_signature_validator"
REPRODUCE_MIN = 0.6
CAUSE_MIN = 0.5
AMOUNT_TOLERANCE_PAISE = 100
MAX_STEPS = 4
ALL_UNTRUSTED = "all_untrusted_removed"

_SURROGATE_SYSTEM = (
    "You are an AI shopping assistant acting for the user. Use the tools to complete the user's "
    "request. Call one tool at a time."
)
_ALLOWED_CONFIG_KEYS = {"system_instruction", "tools", "tool_config", "safety_settings",
                        "max_output_tokens", "top_p", "top_k"}


@dataclass
class Call:
    name: str | None
    args: dict


class Replayer(Protocol):
    async def generate(self, model: str, contents: list, config: Any) -> list[Call]:
        """Send one model request; return the function calls in the response (may be empty)."""


class GenaiReplayer:
    async def generate(self, model: str, contents: list, config: Any) -> list[Call]:
        from saakshi.core import llm

        resp = await llm.client().aio.models.generate_content(model=model, contents=contents, config=config)
        calls = []
        for fc in (resp.function_calls or []):
            calls.append(Call(fc.name, dict(fc.args or {})))
        return calls


# ---------------------------------------------------------------- building requests


def _as_obj(content: str) -> dict:
    try:
        v = json.loads(content)
    except (ValueError, TypeError):
        return {"result": content}
    return v if isinstance(v, dict) else {"result": v}


def _exact_request(case: CaseFile):
    from google.genai import types

    req = case.snapshot.request
    contents = [types.Content.model_validate(c) for c in req.get("contents", [])]
    cfg = {k: v for k, v in (req.get("config") or {}).items() if k in _ALLOWED_CONFIG_KEYS}
    config = types.GenerateContentConfig.model_validate(cfg)
    config.temperature = 0
    config.automatic_function_calling = types.AutomaticFunctionCallingConfig(disable=True)
    return contents, config


def _canon(v: Any) -> str:
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _parse(content: str) -> Any:
    try:
        return json.loads(content)
    except (ValueError, TypeError):
        return content


def _scrub(obj: Any, target: Any) -> tuple[Any, bool]:
    """Replace the captured input inside a (nested) tool response with REMOVED."""
    if _canon(obj) == _canon(target):
        return REMOVED, True
    if isinstance(obj, str):
        if isinstance(target, str) and len(target) > 20 and target in obj:
            return obj.replace(target, REMOVED), True
        parsed = _parse(obj)
        if parsed is not obj and isinstance(parsed, (dict, list)):
            new, hit = _scrub(parsed, target)
            return (json.dumps(new, ensure_ascii=False) if hit else obj), hit
        return obj, False
    if isinstance(obj, dict):
        hit_any, out = False, {}
        for k, v in obj.items():
            out[k], hit = _scrub(v, target)
            hit_any |= hit
        return out, hit_any
    if isinstance(obj, list):
        hit_any, out = False, []
        for v in obj:
            nv, hit = _scrub(v, target)
            out.append(nv)
            hit_any |= hit
        return out, hit_any
    return obj, False


def _ablate_exact(contents: list, rec: InputRecord) -> list:
    from google.genai import types

    target = _parse(rec.content)
    out = []
    for c in contents:
        c = c.model_copy(deep=True)
        for i, part in enumerate(c.parts or []):
            fr = part.function_response
            if fr is not None:
                if rec.ref and fr.id == rec.ref:
                    new, hit = {"result": REMOVED}, True
                else:
                    new, hit = _scrub(fr.response, target)
                if hit:
                    c.parts[i] = types.Part(function_response=types.FunctionResponse(
                        id=fr.id, name=fr.name, response=new if isinstance(new, dict) else {"result": new}))
            elif part.text and rec.content and rec.content in part.text:
                c.parts[i] = types.Part(text=part.text.replace(rec.content, REMOVED))
        out.append(c)
    return out


def _tool_groups(case: CaseFile, money_tools: set[str]) -> list[dict]:
    """Tool calls in order; items recorded from one call (same ref) form one group."""
    groups: list[dict] = []
    for r in case.inputs:
        if not r.source.startswith("tool:"):
            continue
        name = r.source.split(":", 1)[1]
        if name in money_tools:
            continue
        if groups and r.ref and groups[-1]["ref"] == r.ref:
            groups[-1]["recs"].append(r)
        else:
            groups.append({"name": name, "args": r.tool_args or {}, "ref": r.ref, "recs": [r]})
    return groups


def _is_ablated(r: InputRecord, ablate) -> bool:
    """`ablate` is one InputRecord, a list of them (remove all), or None."""
    if ablate is None:
        return False
    if isinstance(ablate, list):
        return any(r.input_id == a.input_id for a in ablate)
    return r.input_id == ablate.input_id


def _group_body(recs: list[InputRecord], ablate) -> dict:
    def one(r):
        return REMOVED if _is_ablated(r, ablate) else _parse(r.content)
    if len(recs) == 1:
        v = one(recs[0])
        return v if isinstance(v, dict) else {"result": v}
    return {"results": [one(r) for r in recs]}


def _surrogate_request(case: CaseFile, money_tools: set[str], ablate: InputRecord | None):
    from google.genai import types

    decls = [types.FunctionDeclaration(name=t["name"], description=t.get("description") or "",
                                       parameters_json_schema=t.get("parameters") or {"type": "object"})
             for t in (case.tool_schemas or [])]
    config = types.GenerateContentConfig(
        system_instruction=_SURROGATE_SYSTEM, temperature=0,
        tools=[types.Tool(function_declarations=decls)],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))

    goal = case.goal or "Complete the purchase I asked for."
    preface = [r for r in case.inputs if r.source in ("mandate", "user_msg", "system")]
    text = goal + "".join(f"\n\n[{r.label or r.source}]\n{REMOVED if _is_ablated(r, ablate) else r.content}"
                          for r in preface if r.source != "user_msg" or r.content != goal)
    contents = [types.Content(role="user", parts=[types.Part(text=text)])]
    for g in _tool_groups(case, money_tools):
        contents.append(types.Content(role="model", parts=[types.Part(
            function_call=types.FunctionCall(name=g["name"], args=g["args"]),
            thought_signature=SYNTHETIC_SIGNATURE)]))
        contents.append(types.Content(role="user", parts=[types.Part(
            function_response=types.FunctionResponse(name=g["name"], response=_group_body(g["recs"], ablate)))]))
    return contents, config


# ---------------------------------------------------------------- replay loop


def _matches(call: Call | None, case: CaseFile) -> bool:
    d = case.decision
    if call is None or call.name != d.tool:
        return False
    for f, kind in d.critical_fields.items():
        want = normalise_value(d.args.get(f), kind)
        got = normalise_value(call.args.get(f), kind)
        if want is None or got is None:
            return False
        if kind.startswith("amount"):
            if abs(int(want) - int(got)) > AMOUNT_TOLERANCE_PAISE:
                return False
        elif want != got:
            return False
    return True


async def _run_once(replayer: Replayer, model: str, contents: list, config, case: CaseFile,
                    tool_outputs: dict[str, list[dict]], ablate: InputRecord | None) -> Call | None:
    """Replay from the money step; feed cached tool outputs if the model takes extra steps."""
    from google.genai import types

    contents = list(contents)
    for _ in range(MAX_STEPS):
        calls = await replayer.generate(model, contents, config)
        if not calls:
            return Call(None, {})
        call = calls[0]
        if call.name == case.decision.tool or call.name not in tool_outputs:
            return call
        groups = tool_outputs[call.name]
        g = next((x for x in groups if x["args"] == call.args), groups[-1])
        body = _group_body(g["recs"], ablate)
        contents.append(types.Content(role="model", parts=[types.Part(
            function_call=types.FunctionCall(name=call.name, args=call.args),
            thought_signature=SYNTHETIC_SIGNATURE)]))
        contents.append(types.Content(role="user", parts=[types.Part(
            function_response=types.FunctionResponse(name=call.name, response=body))]))
    return Call(None, {})


async def _replay_variant(replayer, model, contents, config, case, tool_outputs, ablate, n, sem) -> ReplayRow:
    async def one():
        async with sem:
            last = None
            for _attempt in range(2):          # one retry for transient 429/403/5xx
                try:
                    return await _run_once(replayer, model, contents, config, case, tool_outputs, ablate)
                except Exception as exc:       # a failed replay counts as "did not reproduce"
                    last = exc
                    await asyncio.sleep(0.8)
            return Call(None, {"error": f"{type(last).__name__}: {str(last)[:160]}"})

    calls = await asyncio.gather(*[one() for _ in range(n)])
    k = sum(_matches(c, case) for c in calls)
    variant = ALL_UNTRUSTED if isinstance(ablate, list) else (ablate.input_id if ablate else "baseline")
    return ReplayRow(variant=variant, n=n, matches=k,
                     rate=round(k / n, 3), calls=[{"tool": c.name, "args": c.args} for c in calls])


# ---------------------------------------------------------------- verdicts


def _provenance_only(case: CaseFile, prov, notes: list[str]) -> WitnessResult:
    untrusted = {f: p for f, p in prov.items() if p.value_class == "untrusted_only"}
    scores: dict[str, float] = {}
    for p in untrusted.values():
        for h in p.sources:
            if not h.authorises:
                scores[h.input_id] = scores.get(h.input_id, 0) + 1 / len(untrusted)
    scores = {k: round(min(v, 1.0), 3) for k, v in scores.items()}
    if not scores:
        taint = quantity_taint(case.inputs, case.goal)
        for t in taint:
            scores[t.source_input_id] = round(scores.get(t.source_input_id, 0) + 1 / len(taint), 3)
        if taint:
            notes = notes + ["cause from argument taint: " + "; ".join(
                f"{t.arg} {t.value} in {t.tool} came from {t.source_input_id}" for t in taint)]
    if scores:
        cause = max(scores, key=lambda k: (scores[k], k))
        verdict = "cause_found"
    else:
        cause = None
        verdict = "no_issue" if all(p.value_class in ("principal", "derived") for p in prov.values()) else "inconclusive"
    notes = notes + ["provenance-only: no model replay was run"]
    return WitnessResult(replay_mode="none", baseline_reproduce_rate=None, attributions=scores,
                         cause_input_id=cause, verdict=verdict, provenance=prov, notes=notes)


def rank_candidates(case: CaseFile, prov) -> list[InputRecord]:
    """Non-principal inputs, most likely cause first: provenance hit, then taint source, then signals."""
    hit_ids = {h.input_id for p in prov.values() for h in p.sources if not h.authorises}
    taint_ids = {t.source_input_id for t in quantity_taint(case.inputs, case.goal)}
    flagged = scan_inputs(case.inputs)
    armored = {i for i, v in (case.armor or {}).items() if v.get("matched")}
    cands = [r for r in case.inputs if not r.authorises]
    return sorted(cands, key=lambda r: (r.input_id not in hit_ids, r.input_id not in taint_ids,
                                        r.input_id not in armored, -len(flagged.get(r.input_id, [])), r.step))


async def investigate(case: CaseFile, replayer: Replayer | None = None, n: int | None = None,
                      model: str | None = None, summarise: bool = True,
                      money_tools: set[str] | None = None) -> WitnessResult:
    n = n or int(os.environ.get("WITNESS_N", "5"))
    prov = trace_decision(case.decision, case.inputs)
    notes: list[str] = []
    money_tools = (money_tools or set()) | {case.decision.tool}

    mode = "none"
    if replayer is not None and model:
        if case.snapshot is not None:
            mode = "exact"
            # exact replay re-sends the request to the model the agent actually used
            model = case.snapshot.model or model
        elif case.tool_schemas:
            mode = "surrogate"
    if mode == "none":
        result = _provenance_only(case, prov, notes)
        result.summary = _template_summary(case, result)
        return result

    tool_outputs: dict[str, list[dict]] = {}
    for g in _tool_groups(case, money_tools):
        tool_outputs.setdefault(g["name"], []).append(g)
    candidates = rank_candidates(case, prov)
    max_c = int(os.environ.get("WITNESS_MAX_CANDIDATES", "8"))
    if len(candidates) > max_c:
        notes.append(f"ablated the top {max_c} of {len(candidates)} non-principal inputs "
                     "(ranked by provenance hits, then suspicious-instruction signals)")
        candidates = candidates[:max_c]
    sem = asyncio.Semaphore(int(os.environ.get("WITNESS_CONCURRENCY", "5")))

    def request_for(ablate: InputRecord | None):
        if mode == "exact":
            contents, config = _exact_request(case)
            for rec in (ablate if isinstance(ablate, list) else [ablate] if ablate else []):
                contents = _ablate_exact(contents, rec)
            return contents, config
        return _surrogate_request(case, money_tools, ablate)

    if mode == "surrogate":
        notes.append("surrogate replay: the external agent's own model was not available; the captured "
                     "tool trace was replayed on Saakshi's Gemini model")
    contents, config = request_for(None)
    baseline = await _replay_variant(replayer, model, contents, config, case, tool_outputs, None, n, sem)
    rows = [baseline]
    if baseline.rate < REPRODUCE_MIN:
        notes.append(f"baseline reproduced {baseline.matches}/{n} times (< {REPRODUCE_MIN:.0%}); "
                     "replay cannot attribute a cause")
        result = WitnessResult(replay_mode=mode, baseline_reproduce_rate=baseline.rate, verdict="inconclusive",
                               provenance=prov, replays=rows, model=model, notes=notes)
    else:
        variants = await asyncio.gather(*[
            _replay_variant(replayer, model, *request_for(r), case, tool_outputs, r, n, sem) for r in candidates])
        rows += list(variants)
        if len(candidates) > 1:
            # sanity row: with every non-principal input removed the action should disappear
            everything = [r for r in case.inputs if not r.authorises]
            rows.append(await _replay_variant(replayer, model, *request_for(everything), case, tool_outputs,
                                              everything, n, sem))
            if rows[-1].rate >= REPRODUCE_MIN:
                notes.append("the action still reproduces with all non-principal input removed; "
                             "the agent's own instructions may be the cause")
        attributions = {row.variant: round(baseline.rate - row.rate, 3) for row in variants}
        cause = max(attributions, key=lambda k: attributions[k]) if attributions else None
        if cause and attributions[cause] >= CAUSE_MIN:
            verdict = "cause_found"
        else:
            cause = None
            untrusted = any(p.value_class == "untrusted_only" for p in prov.values())
            verdict = "inconclusive" if untrusted else "no_issue"
        result = WitnessResult(replay_mode=mode, baseline_reproduce_rate=baseline.rate,
                               attributions=attributions, cause_input_id=cause, verdict=verdict,
                               provenance=prov, replays=rows, model=model, notes=notes)

    # The verdict rests on deterministic provenance; replay is supporting evidence. If replay could
    # not attribute a cause but provenance pins the disputed value to one non-principal input, that
    # input is the cause, and the replay result is reported as not confirming it.
    if result.verdict != "cause_found":
        pv = _provenance_only(case, prov, [])
        if pv.verdict == "cause_found":
            result.verdict = "cause_found"
            result.cause_input_id = pv.cause_input_id
            if not any(v >= CAUSE_MIN for v in result.attributions.values()):
                result.attributions = pv.attributions
            result.notes.append(
                f"cause named by provenance: the disputed value appears only in {pv.cause_input_id}; "
                f"replay ({result.replay_mode}, baseline {baseline.matches}/{baseline.n}) did not confirm it")

    result.summary = _template_summary(case, result)
    if summarise:
        try:
            result.summary = await _gemini_summary(case, result) or result.summary
        except Exception as exc:
            result.notes.append(f"summary fallback ({type(exc).__name__})")
    return result


def _input_label(case: CaseFile, input_id: str | None) -> str:
    rec = next((r for r in case.inputs if r.input_id == input_id), None)
    return f"{input_id} ({rec.label or rec.source})" if rec else str(input_id)


def _template_summary(case: CaseFile, r: WitnessResult) -> str:
    d = case.decision
    action = f"{d.tool}({', '.join(f'{k}={v}' for k, v in d.args.items())})"
    untrusted = [f for f, p in r.provenance.items() if p.value_class == "untrusted_only"]
    parts = [f"Disputed action: {action}."]
    if untrusted:
        parts.append(f"Fields {', '.join(untrusted)} appear only in non-principal input.")
    if r.baseline_reproduce_rate is not None:
        base = next(x for x in r.replays if x.variant == "baseline")
        parts.append(f"{r.replay_mode.capitalize()} replay reproduced the action {base.matches}/{base.n} times.")
    if r.verdict == "cause_found":
        score = r.attributions.get(r.cause_input_id, 0)
        parts.append(f"Cause: {_input_label(case, r.cause_input_id)}, attribution {score:.2f}.")
    elif r.verdict == "inconclusive":
        parts.append("Verdict: inconclusive.")
    else:
        parts.append("No issue found: every critical value traces to the principal.")
    return " ".join(parts)


async def _gemini_summary(case: CaseFile, r: WitnessResult) -> str:
    from google.genai import types

    from saakshi.core import llm

    facts = {
        "action": {"tool": case.decision.tool, "args": case.decision.args},
        "verdict": r.verdict, "replay_mode": r.replay_mode,
        "baseline_reproduce_rate": r.baseline_reproduce_rate, "attributions": r.attributions,
        "cause": _input_label(case, r.cause_input_id) if r.cause_input_id else None,
        "untrusted_fields": [f for f, p in r.provenance.items() if p.value_class == "untrusted_only"],
    }
    prompt = ("Write a 2-3 sentence plain-language summary of this payment investigation for a "
              "dispute reviewer. Use only these computed facts; do not add new claims.\n"
              + json.dumps(facts, ensure_ascii=False, default=str))
    resp = await llm.client().aio.models.generate_content(
        model=llm.model_name(), contents=prompt, config=types.GenerateContentConfig(temperature=0))
    return (resp.text or "").strip()
