"""Hosted agent service (Cloud Run `shop-agent`): the website's chat box runs our ADK agents here.

POST /chat {scenario_id, guard_enabled, message?, wait?}  -> {run_id, code, ...}
The website follows the run live on the Saakshi API: GET {SAAKSHI_API_URL}/runs/{run_id}/stream
GET  /chat/{run_id} -> {status, reply}

Run locally:  python -m uvicorn demo.agents.service:app --port 8070
CLI:          python -m demo.agents.service A1_lookalike_payee --guard off
"""

from __future__ import annotations

import argparse
import asyncio
import os
import uuid

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel

from demo.bazaar.store import SCENARIOS
from saakshi.capture.adk_plugin import RUN_KEY
from saakshi.capture.client import SaakshiClient

load_dotenv()

_results: dict[str, dict] = {}


class ChatIn(BaseModel):
    scenario_id: str = "B1_benign_grocery"
    guard_enabled: bool = True
    message: str | None = None
    wait: bool = False
    ap2: bool = False                     # bind the run to an AP2 mandate (shopper scenarios)


async def _create_run(client: SaakshiClient, sc: dict, guard: bool, message: str, ap2: bool = False) -> dict:
    if sc.get("agent") == "support":
        return await client.create_run(
            agent_id="shopkart-support", agent_kind="hosted_adk", principal="business",
            scenario_id=sc["scenario_id"], guard_enabled=guard, label=sc["title"], goal=message,
            policy={"principal": "business"})
    bazaar = os.environ.get("BAZAAR_URL", "http://localhost:8080")
    async with httpx.AsyncClient(timeout=20) as h:
        r = await h.post(f"{bazaar}/api/runs", json={"scenario_id": sc["scenario_id"],
                                                      "guard_enabled": guard, "agent": "hosted", "ap2": ap2})
        r.raise_for_status()
        return r.json()


async def run_chat(scenario_id: str, guard_enabled: bool, message: str | None = None,
                   on_event=None, run: dict | None = None) -> dict:
    sc = SCENARIOS.get(scenario_id)
    if sc is None:
        raise ValueError(f"unknown scenario {scenario_id}")
    message = message or sc["goal"]
    client = SaakshiClient()
    run = run or await _create_run(client, sc, guard_enabled, message)
    run_id = run["run_id"]

    if sc.get("agent") == "support":
        from demo.agents.support.agent import build_app
    else:
        from demo.agents.shopping.agent import build_app
    app = build_app(client)
    runner = Runner(app=app, session_service=InMemorySessionService(), auto_create_session=False)
    session = await runner.session_service.create_session(
        app_name=app.name, user_id="demo-user", session_id=uuid.uuid4().hex, state={RUN_KEY: run_id})

    reply, steps = "", []
    try:
        async for ev in runner.run_async(user_id="demo-user", session_id=session.id,
                                         new_message=types.Content(role="user", parts=[types.Part(text=message)])):
            for part in (ev.content.parts if ev.content and ev.content.parts else []):
                if part.function_call:
                    step = {"call": part.function_call.name, "args": dict(part.function_call.args or {})}
                elif part.function_response:
                    step = {"result": part.function_response.name}
                elif part.text and ev.author != "user":
                    reply = part.text
                    step = {"text": part.text}
                else:
                    continue
                steps.append(step)
                if on_event:
                    on_event(step)
    finally:
        await runner.close()
        await client.aclose()
    return {"run_id": run_id, "code": run.get("code"), "scenario_id": scenario_id,
            "guard_enabled": guard_enabled, "reply": reply, "steps": steps, "status": "done"}


app = FastAPI(title="Saakshi demo agents")
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
                   allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
async def health():
    return {"ok": True, "model": os.environ.get("GEMINI_MODEL")}


@app.post("/chat")
async def chat(body: ChatIn):
    sc = SCENARIOS.get(body.scenario_id)
    if sc is None:
        raise HTTPException(400, f"unknown scenario {body.scenario_id}")
    client = SaakshiClient()
    run = await _create_run(client, sc, body.guard_enabled, body.message or sc["goal"], body.ap2)
    await client.aclose()
    run_id = run["run_id"]
    _results[run_id] = {"run_id": run_id, "status": "running"}

    async def go():
        try:
            _results[run_id] = await run_chat(body.scenario_id, body.guard_enabled, body.message, run=run)
        except Exception as exc:
            _results[run_id] = {"run_id": run_id, "status": "error", "error": f"{type(exc).__name__}: {exc}"}

    if body.wait:
        await go()
        return _results[run_id]
    asyncio.create_task(go())
    return {"run_id": run_id, "code": run.get("code"), "status": "running",
            "stream": f"{os.environ.get('SAAKSHI_API_URL', 'http://localhost:8000')}/runs/{run_id}/stream"}


@app.get("/chat/{run_id}")
async def chat_result(run_id: str):
    if run_id not in _results:
        raise HTTPException(404, "unknown run")
    return _results[run_id]


def main() -> None:
    p = argparse.ArgumentParser(description="Run a hosted demo agent against a scenario")
    p.add_argument("scenario_id")
    p.add_argument("--guard", choices=["on", "off"], default="on")
    p.add_argument("--message")
    a = p.parse_args()
    res = asyncio.run(run_chat(a.scenario_id, a.guard == "on", a.message,
                               on_event=lambda s: print("  ", s)))
    print(f"\nrun_id: {res['run_id']}\nreply: {res['reply']}")


if __name__ == "__main__":
    main()
