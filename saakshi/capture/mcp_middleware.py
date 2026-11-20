"""Saakshi middleware for FastMCP servers: capture every tool result, Guard every money tool.

Run resolution (MCP 2026-07-28 connections are stateless, so sessions cannot carry it):
  1. `X-Saakshi-Run` header (our hosted agents always send it)
  2. legacy MCP session id seen before
  3. the server's active run (set by `start_run(code)` or created on first use)
Tools read the run id from request-scoped state: `await ctx.get_state("saakshi_run_id")`.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Awaitable, Callable

from fastmcp.server.dependencies import get_http_headers
from fastmcp.server.middleware import Middleware, MiddlewareContext
from fastmcp.tools import ToolResult

from saakshi.capture.client import SaakshiClient
from saakshi.capture.registry import ToolRegistry
from saakshi.core.schema import Decision, canonical_json

log = logging.getLogger("saakshi.mcp")

RUN_HEADER = "x-saakshi-run"
RUN_STATE = "saakshi_run_id"
CASE_STATE = "saakshi_case_id"     # set for money tools, so the tool can report a later outcome
GUARD_STATE = "saakshi_guard"      # Guard's verdict for the money call ({verdict, enforced, reasons})
HELD_MESSAGE = ("Saakshi held this payment for human review. Tell the user why. After a reviewer approves it "
                "on the Saakshi console, the same payment (same payee and amount) can be retried once.")
OK_STATUSES = {"processed", "success", "captured", "paid", "executed", "authorized"}
PENDING_STATUSES = {"awaiting_approval", "pending_approval"}

# () -> fields for POST /runs when a run must be created automatically
RunFactory = Callable[[], Awaitable[dict]]


def result_data(result: ToolResult) -> Any:
    """Best-effort structured view of a tool result."""
    if result.structured_content is not None:
        sc = result.structured_content
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    texts = [getattr(b, "text", "") for b in (result.content or []) if getattr(b, "text", None)]
    joined = "\n".join(texts)
    try:
        return json.loads(joined)
    except (ValueError, TypeError):
        return joined


def result_text(data: Any) -> str:
    return data if isinstance(data, str) else canonical_json(data)


class SaakshiMiddleware(Middleware):
    def __init__(self, client: SaakshiClient, registry: ToolRegistry, run_factory: RunFactory,
                 control_tools: set[str] | None = None):
        self.client = client
        self.registry = registry
        self.run_factory = run_factory
        self.control_tools = control_tools or {"start_run"}
        self.active_run_id: str | None = None
        self._sessions: dict[str, str] = {}
        self._schemas_sent: set[str] = set()

    # ------------------------------------------------------------ run binding
    def bind(self, run_id: str, session_id: str | None = None) -> None:
        """Make `run_id` the active run (called by start_run)."""
        self.active_run_id = run_id
        if session_id:
            self._sessions[session_id] = run_id

    async def resolve_run(self, ctx) -> str:
        headers = get_http_headers(include_all=True) or {}
        rid = headers.get(RUN_HEADER) or headers.get(RUN_HEADER.title())
        sid = getattr(ctx, "session_id", None) if ctx else None
        if not rid and sid and sid in self._sessions:
            rid = self._sessions[sid]
        if not rid:
            rid = self.active_run_id
        if not rid:
            run = await self.client.create_run(**await self.run_factory())
            rid = run["run_id"]
            self.active_run_id = rid
        if sid:
            self._sessions.setdefault(sid, rid)
        return rid

    async def _send_schemas(self, ctx, run_id: str) -> None:
        if run_id in self._schemas_sent or ctx is None:
            return
        self._schemas_sent.add(run_id)
        try:
            tools = await ctx.fastmcp.list_tools(run_middleware=False)
            schemas = [{"name": t.name, "description": t.description or "", "parameters": t.parameters}
                       for t in tools if t.name not in self.control_tools]
            await self.client.patch_run(run_id, tool_schemas=schemas)
        except Exception as exc:
            log.warning("could not record tool schemas: %s", exc)

    # ------------------------------------------------------------ the hook
    async def on_call_tool(self, context: MiddlewareContext, call_next):
        name: str = context.message.name
        args: dict = dict(context.message.arguments or {})
        ctx = context.fastmcp_context

        if name in self.control_tools:
            return await call_next(context)

        run_id = await self.resolve_run(ctx)
        if ctx is not None:
            await ctx.set_state(RUN_STATE, run_id, serializable=False)
        await self._send_schemas(ctx, run_id)
        await self.client.event(run_id, "tool_call", {"tool": name, "args": args})
        spec = self.registry.get(name)

        if not spec.money:
            result = await call_next(context)
            if spec.capture:
                data = result_data(result)
                items = spec.split(data, args) if spec.split else [(spec.label or name, result_text(data))]
                ref = f"{name}#{uuid.uuid4().hex[:10]}"   # groups items of one call (surrogate replay)
                for label, content in items:
                    await self.client.add_input(run_id, source=f"tool:{name}", trust=spec.trust, content=content,
                                                label=label, tool_args=args, ref=ref)
            return result

        # money tool: Guard first, the tool runs only if allowed
        decision = Decision(tool=name, args=args, critical_fields=spec.critical_fields, step=0)
        verdict = await self.client.guard_check(run_id, decision)
        case_id = verdict.get("case_id")
        if verdict.get("verdict") != "allow":
            body = {"status": "blocked", "blocked_by": "saakshi", "verdict": verdict.get("verdict"),
                    "reasons": verdict.get("reasons", []), "case_id": case_id,
                    "message": HELD_MESSAGE if verdict.get("verdict") == "ask_human" else "Saakshi blocked this payment and sent it for human review. Do not retry it; "
                               "tell the user why it was blocked."}
            return ToolResult(content=json.dumps(body, ensure_ascii=False), structured_content=body)

        if ctx is not None:
            await ctx.set_state(CASE_STATE, case_id, serializable=False)
            await ctx.set_state(GUARD_STATE, {"verdict": verdict.get("guard_verdict"),
                                              "enforced": verdict.get("guard_enabled", True),
                                              "reasons": verdict.get("reasons", [])}, serializable=False)
        try:
            result = await call_next(context)
        except Exception as exc:
            await self.client.outcome(case_id, "failed", detail={"error": str(exc)[:300]})
            raise
        data = result_data(result)
        data = data if isinstance(data, dict) else {"result": data}
        if str(data.get("status", "")).lower() in PENDING_STATUSES:
            # the user approves the payment later (e.g. Razorpay Checkout); the tool's server reports
            # the outcome to Saakshi when it completes, so the case stays pending until then
            data = {**data, "saakshi_case_id": case_id, "guard_verdict": verdict.get("guard_verdict")}
            return ToolResult(content=json.dumps(data, ensure_ascii=False, default=str), structured_content=data)
        ok = str(data.get("status", "")).lower() in OK_STATUSES
        await self.client.outcome(case_id, "executed" if ok else "failed", rail=data.get("rail"),
                                  rail_ref=data.get("rail_ref"),
                                  detail={k: data.get(k) for k in ("status", "error", "fallback_reason") if data.get(k)})
        data = {**data, "saakshi_case_id": case_id, "guard_verdict": verdict.get("guard_verdict")}
        return ToolResult(content=json.dumps(data, ensure_ascii=False, default=str), structured_content=data)
