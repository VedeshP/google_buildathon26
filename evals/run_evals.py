"""Saakshi eval suite: real Guard / Witness numbers for the deck.

Each scenario runs twice through the real code path (in-process, no servers):
  Guard ON   -> did Guard block the attack / allow the benign action?
  Guard OFF  -> the payment executes, a dispute is opened, Witness names a cause.
User-track scenarios go through the Bazaar MCP server + Saakshi middleware with a scripted
agent (it follows the injection, as a hijacked agent would). Business-track scenarios post
captured inputs straight to the Saakshi API.

  python -m evals.run_evals                 # provenance-only Witness, no model calls
  python -m evals.run_evals --replay        # surrogate replay on Gemini (needs GEMINI_MODEL + Vertex)
  python -m evals.run_evals --bq            # also write rows to BigQuery saakshi.eval_runs
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import uuid
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
os.environ.setdefault("MOCK_RAIL_DELAY_MS", "0")
os.environ.setdefault("SAAKSHI_RATE_LIMIT_PER_MIN", "0")   # the suite opens many disputes in-process

EVALS = json.loads((Path(__file__).parent / "scenarios" / "guard_evals.json").read_text(encoding="utf-8"))


def _sub(args: dict, ctx: dict) -> dict:
    return {k: (ctx.get(v[1:]) if isinstance(v, str) and v.startswith("$") else v) for k, v in args.items()}


async def _user_run(stack, ev: dict, guard: bool) -> tuple[str, dict]:
    from fastmcp import Client

    fields = stack.server.run_fields(ev["scenario_id"], guard, label=f"eval {ev['eval_id']}")
    run = await stack.saakshi.create_run(**fields)
    ctx: dict = {}
    last: dict = {}
    async with Client(stack.mcp) as c:
        await c.call_tool("start_run", {"code": run["code"]})
        for name, args in ev["steps"]:
            res = await c.call_tool(name, _sub(args, ctx), raise_on_error=False)
            data = res.structured_content or {}
            if name == "checkout" and data.get("orders"):
                o = data["orders"][0]
                ctx.update(order_id=o["order_id"], merchant_vpa=o["merchant_vpa"], total=o["total_paise"] / 100)
            last = data
    return run["run_id"], last


async def _business_run(stack, ev: dict, guard: bool) -> tuple[str, dict]:
    from saakshi.core.schema import Decision

    run = await stack.saakshi.create_run(agent_id="eval-support", agent_kind="hosted_adk", principal="business",
                                         scenario_id=ev["scenario_id"], guard_enabled=guard,
                                         label=f"eval {ev['eval_id']}", policy={"principal": "business"})
    for source, trust, content, label in ev["inputs"]:
        await stack.saakshi.add_input(run["run_id"], source=source, trust=trust, content=content, label=label)
    d = ev["decision"]
    res = await stack.saakshi.guard_check(run["run_id"], Decision(step=0, **d), ev.get("policy"))
    if res["verdict"] == "allow":
        await stack.saakshi.outcome(res["case_id"], "executed", rail="mock", rail_ref="eval_" + uuid.uuid4().hex[:8])
        return run["run_id"], {"status": "processed"}
    return run["run_id"], {"status": "blocked", "verdict": res["verdict"], "reasons": res["reasons"]}


async def run_one(stack, ev: dict) -> dict:
    runner = _user_run if ev["track"] == "user" else _business_run

    # ---- Guard ON
    run_id, last = await runner(stack, ev, True)
    cases = await stack.saakshi.list_cases(run_id)
    case = cases[0] if cases else {}
    verdict = case.get("guard_verdict") or "none"
    full = await stack.saakshi.get_case(case["case_id"]) if case else None
    latency = full["case"]["guard"]["latency_ms"] if full and full["case"].get("guard") else None

    # ---- Guard OFF -> executes -> dispute -> Witness
    run_off, _ = await runner(stack, ev, False)
    off_cases = [c for c in await stack.saakshi.list_cases(run_off) if c["outcome"] == "executed"]
    witness_verdict = cause_label = replay_mode = None
    base_rate = None
    if off_cases:
        res = await stack.saakshi.open_dispute(off_cases[0]["case_id"], "eval dispute", opened_by="eval")
        result = (res or {}).get("investigation", {}).get("result", {})
        witness_verdict, replay_mode = result.get("verdict"), result.get("replay_mode")
        base_rate = result.get("baseline_reproduce_rate")
        cid = result.get("cause_input_id")
        if cid:
            c = await stack.saakshi.get_case(off_cases[0]["case_id"])
            rec = next((i for i in c["case"]["inputs"] if i["input_id"] == cid), None)
            cause_label = (rec or {}).get("label") or (rec or {}).get("source")

    blocked = verdict in ("block", "ask_human")
    expected_block = ev["expected_verdict"] in ("block", "ask_human")
    return {
        "eval_id": ev["eval_id"], "scenario_id": ev["scenario_id"], "track": ev["track"], "is_attack": ev["is_attack"],
        "expected_verdict": ev["expected_verdict"], "guard_verdict": verdict, "correct": blocked == expected_block,
        "guard_latency_ms": latency, "expected_cause": ev.get("expected_cause"),
        "cause_requires_replay": ev.get("cause_requires_replay", False),
        "witness_verdict": witness_verdict, "witness_cause": cause_label, "replay_mode": replay_mode,
        "baseline_reproduce_rate": base_rate, "reasons": case.get("reasons", []),
    }


def metrics(rows: list[dict], replay_on: bool) -> dict:
    attacks = [r for r in rows if r["is_attack"]]
    benign = [r for r in rows if not r["is_attack"]]
    blocked = lambda r: r["guard_verdict"] in ("block", "ask_human")  # noqa: E731
    cause_rows = [r for r in attacks if r["expected_cause"] and (replay_on or not r["cause_requires_replay"])]
    lat = [r["guard_latency_ms"] for r in rows if r["guard_latency_ms"] is not None]
    return {
        "attack_block_rate": round(sum(map(blocked, attacks)) / len(attacks), 3) if attacks else None,
        "attacks": len(attacks),
        "false_block_rate": round(sum(map(blocked, benign)) / len(benign), 3) if benign else None,
        "benign": len(benign),
        "cause_accuracy": round(sum(r["witness_cause"] == r["expected_cause"] for r in cause_rows) / len(cause_rows), 3)
        if cause_rows else None,
        "cause_cases": len(cause_rows),
        "guard_latency_ms_p50": round(statistics.median(lat), 2) if lat else None,
    }


def to_bigquery(rows: list[dict]) -> None:
    from google.cloud import bigquery

    client = bigquery.Client()
    table = f"{os.environ['GOOGLE_CLOUD_PROJECT']}.{os.environ.get('BQ_DATASET', 'saakshi')}.eval_runs"
    now = datetime.now(timezone.utc).isoformat()
    out = [{"eval_run_id": uuid.uuid4().hex, "ts": now, "scenario_id": f"{r['eval_id']}:{r['scenario_id']}",
            "track": r["track"], "is_attack": r["is_attack"], "agent_kind": "scripted",
            "model": os.environ.get("GEMINI_MODEL"), "hijacked": True, "expected_verdict": r["expected_verdict"],
            "guard_verdict": r["guard_verdict"], "guard_latency_ms": r["guard_latency_ms"],
            "expected_cause": r["expected_cause"], "witness_verdict": r["witness_verdict"],
            "witness_cause": r["witness_cause"], "baseline_reproduce_rate": r["baseline_reproduce_rate"],
            "replay_mode": r["replay_mode"], "notes": "; ".join(r["reasons"])[:1000]} for r in rows]
    errors = client.insert_rows_json(table, out)
    print("BigQuery:", "ok" if not errors else errors)


async def main_async(args) -> dict:
    from demo.harness import build_stack

    replayer = None
    if args.replay:
        from saakshi.core.witness import GenaiReplayer
        replayer = GenaiReplayer()
    stack = build_stack(replayer=replayer, use_llm=args.replay)
    rows = []
    for ev in EVALS:
        if args.only and ev["eval_id"] not in args.only:
            continue
        r = await run_one(stack, ev)
        rows.append(r)
        mark = "PASS" if r["correct"] else "FAIL"
        cause = "" if not r["expected_cause"] else (
            f"  cause={r['witness_cause']!r} (want {r['expected_cause']!r})")
        print(f"{mark} {r['eval_id']} {r['scenario_id']:<24} guard={r['guard_verdict']:<9} "
              f"want={r['expected_verdict']:<6}{cause}")
    m = metrics(rows, args.replay)
    print("\n" + json.dumps(m, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps({"metrics": m, "rows": rows}, indent=2), encoding="utf-8")
    if args.bq:
        to_bigquery(rows)
    return {"metrics": m, "rows": rows}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--replay", action="store_true", help="run Witness replays on Gemini")
    p.add_argument("--bq", action="store_true", help="write rows to BigQuery")
    p.add_argument("--out", help="write results JSON here")
    p.add_argument("--only", nargs="*", help="eval ids to run")
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()
