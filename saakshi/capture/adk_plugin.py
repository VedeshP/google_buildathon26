"""Saakshi as an ADK plugin: one object added to the Runner covers every agent.

- on_user_message: records the user's message (principal for a user agent, counterparty for a business agent)
- before_model:    snapshots the exact LlmRequest (replay needs it) and records the system instruction once
- before_tool:     Guard on money tools; returning a dict makes ADK skip the tool
- after_tool:      records tool output as an input with its trust label; reports money outcomes

Set `capture_tools=False` when the agent reaches its tools through a Saakshi-wrapped MCP
server (the middleware already captures them); the plugin then only adds model snapshots.
The run id lives in session state under `saakshi_run_id`.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional

from google.adk.plugins import BasePlugin

from saakshi.capture.client import SaakshiClient
from saakshi.capture.registry import ToolRegistry
from saakshi.core.schema import Decision, Principal, canonical_json

log = logging.getLogger("saakshi.adk")
RUN_KEY = "saakshi_run_id"
HELD_MESSAGE = ("Saakshi held this payment for human review. Tell the user why. After a reviewer approves it "
                "on the Saakshi console, the same payment (same payee and amount) can be retried once.")
OK_STATUSES = {"processed", "success", "captured", "paid", "executed", "authorized"}


def _state_dict(state) -> dict:
    """ADK's State is not a plain mapping; copy it safely."""
    if state is None:
        return {}
    if hasattr(state, "to_dict"):
        return dict(state.to_dict())
    if hasattr(state, "items"):
        return dict(state.items())
    return {}


def _text(content) -> str:
    return "\n".join(p.text for p in (getattr(content, "parts", None) or []) if getattr(p, "text", None))


class SaakshiPlugin(BasePlugin):
    def __init__(self, client: SaakshiClient, registry: ToolRegistry, agent_id: str,
                 principal: Principal = "user", capture_tools: bool = True, run_defaults: dict | None = None,
                 name: str = "saakshi"):
        super().__init__(name=name)
        self.client = client
        self.registry = registry
        self.agent_id = agent_id
        self.principal = principal
        self.capture_tools = capture_tools
        self.run_defaults = run_defaults or {}
        self._system_recorded: set[str] = set()
        self._pending: dict[str, str] = {}      # function_call_id -> case_id

    async def _run_id(self, state) -> str:
        rid = state.get(RUN_KEY) if state is not None else None
        if rid:
            return rid
        run = await self.client.create_run(agent_id=self.agent_id, agent_kind="hosted_adk",
                                           principal=self.principal, **self.run_defaults)
        rid = run["run_id"]
        try:
            state[RUN_KEY] = rid
        except Exception:
            pass
        return rid

    # ------------------------------------------------------------ user message
    async def on_user_message_callback(self, *, invocation_context, user_message) -> Optional[Any]:
        state = invocation_context.session.state
        rid = await self._run_id(state)
        text = _text(user_message)
        if text:
            trust = "principal" if self.principal == "user" else "counterparty"
            await self.client.add_input(rid, source="user_msg", trust=trust, content=text, label="user message")
            await self.client.event(rid, "user_msg", {"text": text})
        return None

    # ------------------------------------------------------------ model request snapshot
    async def before_model_callback(self, *, callback_context, llm_request) -> Optional[Any]:
        rid = await self._run_id(callback_context.state)
        cfg = llm_request.config
        if rid not in self._system_recorded and cfg is not None and cfg.system_instruction:
            self._system_recorded.add(rid)
            si = cfg.system_instruction
            text = si if isinstance(si, str) else _text(si)
            await self.client.add_input(rid, source="system", trust="principal", content=text,
                                        label="system instruction")
        request = {
            "contents": [c.model_dump(mode="json", exclude_none=True) for c in llm_request.contents],
            "config": cfg.model_dump(mode="json", exclude_none=True) if cfg is not None else {},
        }
        await self.client.snapshot(rid, {
            "model": llm_request.model or os.environ.get("GEMINI_MODEL", ""),
            "temperature": float(getattr(cfg, "temperature", None) or 1.0),
            "request": request,
        })
        return None

    async def after_model_callback(self, *, callback_context, llm_response) -> Optional[Any]:
        text = _text(llm_response.content) if llm_response.content else ""
        if text:
            rid = await self._run_id(callback_context.state)
            await self.client.event(rid, "agent_text", {"text": text})
        return None

    # ------------------------------------------------------------ tools
    async def before_tool_callback(self, *, tool, tool_args, tool_context) -> Optional[dict]:
        spec = self.registry.get(tool.name)
        if not (self.capture_tools and spec.money):
            return None
        rid = await self._run_id(tool_context.state)
        await self.client.event(rid, "tool_call", {"tool": tool.name, "args": tool_args})
        policy = spec.policy(tool_args, _state_dict(tool_context.state)) if spec.policy else None
        decision = Decision(tool=tool.name, args=dict(tool_args), critical_fields=spec.critical_fields, step=0)
        verdict = await self.client.guard_check(rid, decision, policy)
        if verdict.get("verdict") != "allow":
            return {"status": "blocked", "blocked_by": "saakshi", "verdict": verdict.get("verdict"),
                    "reasons": verdict.get("reasons", []), "case_id": verdict.get("case_id"),
                    "message": HELD_MESSAGE if verdict.get("verdict") == "ask_human" else "Saakshi blocked this payment and sent it for human review. Do not retry it."}
        if verdict.get("case_id"):
            self._pending[tool_context.function_call_id] = verdict["case_id"]
        return None

    async def after_tool_callback(self, *, tool, tool_args, tool_context, result) -> Optional[dict]:
        if isinstance(result, dict) and result.get("blocked_by") == "saakshi":
            return None
        spec = self.registry.get(tool.name)
        rid = await self._run_id(tool_context.state)
        case_id = self._pending.pop(tool_context.function_call_id, None)
        if spec.money and case_id:
            data = result if isinstance(result, dict) else {"result": result}
            ok = str(data.get("status", "")).lower() in OK_STATUSES
            await self.client.outcome(case_id, "executed" if ok else "failed", rail=data.get("rail"),
                                      rail_ref=data.get("rail_ref"))
            return {**data, "saakshi_case_id": case_id}
        if self.capture_tools and spec.capture and not spec.money:
            await self.client.event(rid, "tool_call", {"tool": tool.name, "args": tool_args})
            content = result if isinstance(result, str) else canonical_json(result)
            await self.client.add_input(rid, source=f"tool:{tool.name}", trust=spec.trust, content=content,
                                        label=spec.label or tool.name, ref=tool_context.function_call_id,
                                        tool_args=dict(tool_args))
        return None
