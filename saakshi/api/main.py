"""Saakshi API: runs, capture, Guard, case files, disputes, Witness, verification, metrics.

Run locally:  python -m uvicorn saakshi.api.main:app --port 8000 --reload
Capture endpoints need X-Saakshi-Token when SAAKSHI_API_TOKEN is set.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import statistics
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from saakshi import analytics
from saakshi.api.hub import ALL, Hub
from saakshi.core import llm
from saakshi.core.guard import LlmChecker, Policy, check, gemini_checker
from saakshi.core.redact import redact
from saakshi.core.schema import AgentKind, CaseFile, Decision, ModelSnapshot, Principal, Trust
from saakshi.core.signing import Signer, get_signer, seal_record, verify_case, verify_chain, verify_record
from saakshi.core.witness import GenaiReplayer, Replayer, investigate
from saakshi.store import Store, make_store
from saakshi.store.base import InputFactory
from saakshi.store.models import Dispute, Investigation, Run

load_dotenv()


# ---------------------------------------------------------------- request models


class InputIn(BaseModel):
    source: str
    trust: Trust
    content: str
    label: str | None = None
    ref: str | None = None
    tool_args: dict | None = None
    principal_derived: bool = False


class CreateRunIn(BaseModel):
    agent_id: str
    agent_kind: AgentKind = "external_mcp"
    principal: Principal = "user"
    scenario_id: str | None = None
    guard_enabled: bool = True
    policy: Policy | None = None
    goal: str | None = None
    tool_schemas: list[dict] | None = None
    label: str | None = None
    inputs: list[InputIn] = []            # initial inputs, e.g. the user's mandate (principal)


class PatchRunIn(BaseModel):
    guard_enabled: bool | None = None
    goal: str | None = None
    tool_schemas: list[dict] | None = None
    scenario_id: str | None = None
    policy: Policy | None = None
    label: str | None = None


class EventIn(BaseModel):
    type: str
    data: dict = {}


class GuardCheckIn(BaseModel):
    run_id: str
    decision: Decision
    policy: Policy | None = None          # per-call limits from the capture layer (e.g. refund cap)


class OutcomeIn(BaseModel):
    status: Literal["executed", "failed"]
    rail: str | None = None
    rail_ref: str | None = None
    detail: dict | None = None


class DisputeIn(BaseModel):
    opened_by: str = "user"
    reason: str | None = None
    investigate: bool = True
    n: int | None = None


class DisputePatchIn(BaseModel):
    status: Literal["open", "investigating", "resolved"] | None = None
    resolution: str | None = None


# ---------------------------------------------------------------- app factory


def create_app(store: Store | None = None, signer: Signer | None = None,
               replayer: Replayer | None = None, llm_checker: LlmChecker | None = None,
               use_llm: bool | None = None) -> FastAPI:
    store = store or make_store()
    signer = signer or get_signer()
    hub = Hub()
    llm_on = llm.llm_configured() if use_llm is None else use_llm
    checker = llm_checker or (gemini_checker if llm_on else None)
    witness_replayer = replayer or (GenaiReplayer() if llm_on else None)
    witness_model = os.environ.get("GEMINI_MODEL") if (llm_on or replayer) else None
    if replayer and not witness_model:
        witness_model = "test-model"

    @asynccontextmanager
    async def lifespan(_app):
        await store.start()
        yield
        await store.close()

    app = FastAPI(title="Saakshi API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
                       allow_methods=["*"], allow_headers=["*"])
    app.state.store, app.state.signer, app.state.hub = store, signer, hub

    def require_token(x_saakshi_token: str | None = Header(default=None)):
        want = os.environ.get("SAAKSHI_API_TOKEN")
        if want and not secrets.compare_digest(x_saakshi_token or "", want):
            raise HTTPException(401, "missing or invalid X-Saakshi-Token")

    async def emit(run_id: str, type_: str, data: dict):
        ev = await store.add_event(run_id, type_, data)
        hub.publish(ev)
        return ev

    async def get_run_or_404(run_id: str) -> Run:
        run = await store.get_run(run_id)
        if run is None:
            raise HTTPException(404, f"run {run_id} not found")
        return run

    async def add_input(run: Run, body: InputIn):
        rec = await store.add_input(run.run_id, InputFactory(
            source=body.source, trust=body.trust, content=redact(body.content), label=body.label,
            ref=body.ref, tool_args=body.tool_args, principal_derived=body.principal_derived))
        await emit(run.run_id, "input", rec.model_dump(mode="json"))
        return rec

    # ------------------------------------------------------------ health
    @app.get("/health")
    async def health():
        return {"ok": True, "llm": llm_on, "store": type(store).__name__, "signer": signer.key_id}

    @app.get("/public-key")
    async def public_key():
        return {"key_id": signer.key_id, "pem": signer.public_key_pem()}

    # ------------------------------------------------------------ runs
    @app.post("/runs", dependencies=[Depends(require_token)])
    async def create_run(body: CreateRunIn) -> Run:
        code = f"{secrets.randbelow(900000) + 100000}"
        while await store.get_run_by_code(code):
            code = f"{secrets.randbelow(900000) + 100000}"
        run = Run(run_id="run_" + uuid.uuid4().hex[:12], code=code, agent_id=body.agent_id,
                  agent_kind=body.agent_kind, principal=body.principal, scenario_id=body.scenario_id,
                  guard_enabled=body.guard_enabled,
                  policy=body.policy or Policy(principal=body.principal),
                  goal=body.goal, tool_schemas=body.tool_schemas, label=body.label)
        await store.create_run(run)
        await emit(run.run_id, "run_created", {"run": run.model_dump(mode="json", exclude={"tool_schemas"})})
        for i in body.inputs:
            await add_input(run, i)
        return run

    @app.get("/runs")
    async def list_runs(limit: int = 50) -> list[Run]:
        return await store.list_runs(limit)

    @app.get("/runs/by-code/{code}")
    async def run_by_code(code: str) -> Run:
        run = await store.get_run_by_code(code)
        if run is None:
            raise HTTPException(404, f"no run with code {code}")
        return run

    @app.get("/runs/{run_id}")
    async def get_run(run_id: str):
        run = await get_run_or_404(run_id)
        return {"run": run, "inputs": await store.list_inputs(run_id),
                "cases": await store.list_cases(run_id=run_id)}

    @app.patch("/runs/{run_id}", dependencies=[Depends(require_token)])
    async def patch_run(run_id: str, body: PatchRunIn) -> Run:
        run = await get_run_or_404(run_id)
        for k, v in body.model_dump(exclude_none=True).items():
            setattr(run, k, Policy(**v) if k == "policy" else v)
        await store.update_run(run)
        await emit(run_id, "run_updated", body.model_dump(mode="json", exclude_none=True, exclude={"tool_schemas"}))
        return run

    @app.post("/runs/{run_id}/inputs", dependencies=[Depends(require_token)])
    async def post_input(run_id: str, body: InputIn):
        return await add_input(await get_run_or_404(run_id), body)

    @app.post("/runs/{run_id}/snapshot", dependencies=[Depends(require_token)])
    async def post_snapshot(run_id: str, body: ModelSnapshot):
        await get_run_or_404(run_id)
        await store.set_snapshot(run_id, body)
        return {"ok": True}

    @app.post("/runs/{run_id}/events", dependencies=[Depends(require_token)])
    async def post_event(run_id: str, body: EventIn):
        await get_run_or_404(run_id)
        return await emit(run_id, body.type, body.data)

    @app.get("/runs/{run_id}/events")
    async def list_events(run_id: str, after: int = 0):
        return await store.list_events(run_id, after)

    async def _stream(request: Request, run_id: str, after: int):
        q = hub.subscribe(run_id)
        try:
            if run_id != ALL:
                for ev in await store.list_events(run_id, after):
                    yield {"event": ev.type, "id": str(ev.seq), "data": ev.model_dump_json()}
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": "{}"}
                    continue
                if run_id != ALL and ev.seq <= after:
                    continue
                yield {"event": ev.type, "id": str(ev.seq), "data": ev.model_dump_json()}
        finally:
            hub.unsubscribe(run_id, q)

    @app.get("/runs/{run_id}/stream")
    async def stream_run(request: Request, run_id: str, after: int = 0):
        return EventSourceResponse(_stream(request, run_id, after))

    @app.get("/stream")
    async def stream_all(request: Request):
        return EventSourceResponse(_stream(request, ALL, 0))

    # ------------------------------------------------------------ guard
    @app.post("/guard/check", dependencies=[Depends(require_token)])
    async def guard_check(body: GuardCheckIn):
        run = await get_run_or_404(body.run_id)
        inputs = await store.list_inputs(run.run_id)
        policy = run.policy.model_copy()
        if body.policy:
            for k, v in body.policy.model_dump(exclude_unset=True).items():
                setattr(policy, k, v)
        result = await check(body.decision, inputs, policy, llm=checker)
        case = CaseFile(
            case_id="case_" + uuid.uuid4().hex[:12], run_id=run.run_id, agent_id=run.agent_id,
            agent_kind=run.agent_kind, principal=run.principal, inputs=inputs,
            snapshot=run.last_snapshot if run.agent_kind == "hosted_adk" else None,
            decision=body.decision, guard=result, guard_enabled=run.guard_enabled,
            goal=run.goal, tool_schemas=run.tool_schemas)
        effective = result.verdict if run.guard_enabled else "allow"
        if effective != "allow":
            case.outcome = "blocked"
            await store.seal_and_append(case, signer)
            analytics.publish(analytics.case_event("blocked", case, run.scenario_id))
        else:
            await store.save_pending(case)
            analytics.publish(analytics.case_event("guarded", case, run.scenario_id))
        payload = {"case_id": case.case_id, "verdict": effective, "guard_verdict": result.verdict,
                   "guard_enabled": run.guard_enabled, "reasons": result.reasons,
                   "latency_ms": result.latency_ms, "used_llm": result.used_llm}
        await emit(run.run_id, "guard", {**payload, "tool": body.decision.tool, "args": body.decision.args,
                                         "provenance": {k: v.model_dump(mode="json")
                                                        for k, v in result.provenance.items()}})
        return payload

    @app.post("/cases/{case_id}/outcome", dependencies=[Depends(require_token)])
    async def outcome(case_id: str, body: OutcomeIn):
        case = await store.get_pending(case_id)
        if case is None:
            existing = await store.get_case(case_id)
            if existing:
                return {"case_id": case_id, "outcome": existing.outcome, "hash": existing.hash, "already_sealed": True}
            raise HTTPException(404, f"pending case {case_id} not found")
        case.outcome, case.rail, case.rail_ref, case.rail_detail = body.status, body.rail, body.rail_ref, body.detail
        await store.seal_and_append(case, signer)
        run = await store.get_run(case.run_id) if case.run_id else None
        analytics.publish(analytics.case_event(body.status, case, run.scenario_id if run else None))
        if case.run_id:
            await emit(case.run_id, "outcome", {"case_id": case_id, "outcome": case.outcome, "rail": case.rail,
                                                "rail_ref": case.rail_ref, "hash": case.hash})
        return {"case_id": case_id, "outcome": case.outcome, "hash": case.hash}

    # ------------------------------------------------------------ cases
    @app.get("/cases")
    async def list_cases(run_id: str | None = None, agent_id: str | None = None,
                         limit: int = Query(100, le=1000)):
        cases = await store.list_cases(run_id=run_id, agent_id=agent_id, limit=limit)
        out = []
        for c in cases:
            invs = await store.list_investigations(c.case_id)
            amount = payee = None
            for p in (c.guard.provenance.values() if c.guard else []):
                if p.kind.startswith("amount") and p.value:
                    amount = int(p.value)
                elif p.kind == "vpa":
                    payee = p.value
            out.append({
                "amount_paise": amount, "payee_vpa": payee,
                "latency_ms": c.guard.latency_ms if c.guard else None,
                "case_id": c.case_id, "run_id": c.run_id, "agent_id": c.agent_id, "agent_kind": c.agent_kind,
                "tool": c.decision.tool, "args": c.decision.args, "outcome": c.outcome,
                "guard_enabled": c.guard_enabled, "guard_verdict": c.guard.verdict if c.guard else None,
                "reasons": c.guard.reasons if c.guard else [], "rail": c.rail, "rail_ref": c.rail_ref,
                "created_at": c.created_at, "witness_verdict": invs[-1].result.verdict if invs else None,
            })
        return out

    async def case_or_404(case_id: str) -> CaseFile:
        case = await store.get_case(case_id)
        if case is None:
            raise HTTPException(404, f"case {case_id} not found (or still pending)")
        return case

    @app.get("/cases/{case_id}")
    async def get_case(case_id: str):
        case = await case_or_404(case_id)
        return {"case": case, "investigations": await store.list_investigations(case_id),
                "disputes": await store.list_disputes(case_id)}

    @app.get("/cases/{case_id}/verify")
    async def verify(case_id: str):
        case = await case_or_404(case_id)
        chain = verify_chain(await store.chain(case.agent_id), signer)
        invs = [{"investigation_id": i.investigation_id,
                 "ok": verify_record(i.result.model_dump(mode="json"), case.hash, i.hash, i.signature, signer)}
                for i in await store.list_investigations(case_id)]
        this = verify_case(case, signer)
        link = next((r["link_ok"] for r in chain["cases"] if r["case_id"] == case_id), False)
        ok = this["hash_ok"] and this["signature_ok"] and link and all(i["ok"] for i in invs)
        return {"ok": ok, "case": {**this, "link_ok": link}, "chain": {k: chain[k] for k in ("ok", "length", "first_bad_case")},
                "investigations": invs, "key_id": signer.key_id}

    # ------------------------------------------------------------ witness and disputes
    async def run_witness(case: CaseFile, n: int | None, force: bool) -> Investigation:
        existing = await store.list_investigations(case.case_id)
        if existing and not force:
            return existing[-1]
        if case.run_id:
            await emit(case.run_id, "witness_started", {"case_id": case.case_id})
        result = await investigate(case, replayer=witness_replayer, n=n, model=witness_model,
                                   summarise=llm_on)
        inv = Investigation(investigation_id="inv_" + uuid.uuid4().hex[:12], case_id=case.case_id, result=result)
        inv.hash, inv.signature = seal_record(result.model_dump(mode="json"), case.hash, signer)
        await store.add_investigation(inv)
        run = await store.get_run(case.run_id) if case.run_id else None
        analytics.publish(analytics.case_event("investigated", case, run.scenario_id if run else None,
                                               witness_verdict=result.verdict, cause_input_id=result.cause_input_id))
        if case.run_id:
            await emit(case.run_id, "witness", {"case_id": case.case_id, "verdict": result.verdict,
                                                "cause_input_id": result.cause_input_id,
                                                "summary": result.summary, "replay_mode": result.replay_mode})
        return inv

    @app.post("/witness/investigate/{case_id}")
    async def witness(case_id: str, n: int | None = None, force: bool = False):
        return await run_witness(await case_or_404(case_id), n, force)

    @app.post("/cases/{case_id}/disputes")
    async def open_dispute(case_id: str, body: DisputeIn):
        case = await case_or_404(case_id)
        d = Dispute(dispute_id="dsp_" + uuid.uuid4().hex[:12], case_id=case_id, opened_by=body.opened_by,
                    reason=body.reason, status="investigating" if body.investigate else "open")
        await store.save_dispute(d)
        run = await store.get_run(case.run_id) if case.run_id else None
        analytics.publish(analytics.case_event("disputed", case, run.scenario_id if run else None))
        if case.run_id:
            await emit(case.run_id, "dispute", d.model_dump(mode="json"))
        inv = None
        if body.investigate:
            inv = await run_witness(case, body.n, force=False)
            d.status, d.resolution = "resolved", "evidence_issued"
            await store.save_dispute(d)
        return {"dispute": d, "investigation": inv}

    @app.patch("/disputes/{dispute_id}")
    async def patch_dispute(dispute_id: str, body: DisputePatchIn):
        d = next((x for x in await store.list_disputes() if x.dispute_id == dispute_id), None)
        if d is None:
            raise HTTPException(404, "dispute not found")
        for k, v in body.model_dump(exclude_none=True).items():
            setattr(d, k, v)
        await store.save_dispute(d)
        return d

    @app.get("/disputes")
    async def list_disputes():
        return await store.list_disputes()

    # ------------------------------------------------------------ metrics
    @app.get("/metrics")
    async def metrics():
        cases = await store.list_cases(limit=10000)
        guarded = [c for c in cases if c.guard]
        verdicts: dict[str, int] = {}
        for c in guarded:
            verdicts[c.guard.verdict] = verdicts.get(c.guard.verdict, 0) + 1
        lat = [c.guard.latency_ms for c in guarded if c.guard.latency_ms is not None]
        disputes = await store.list_disputes()
        return {
            "cases": len(cases),
            "guard_verdicts": verdicts,
            "outcomes": {o: sum(c.outcome == o for c in cases) for o in ("executed", "blocked", "failed")},
            "executed_with_guard_off": sum(c.outcome == "executed" and not c.guard_enabled for c in cases),
            "would_have_blocked_with_guard_off": sum(not c.guard_enabled and c.guard and c.guard.verdict != "allow"
                                                     for c in cases),
            "guard_latency_ms_p50": statistics.median(lat) if lat else None,
            "disputes": len(disputes),
        }

    return app


app = create_app() if os.environ.get("SAAKSHI_NO_APP") != "1" else None  # type: ignore[assignment]

__all__ = ["create_app", "app", "json"]
