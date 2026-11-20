"""Records the API keeps besides case files: runs, events, investigations, disputes."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from saakshi.core.guard import Policy
from saakshi.core.schema import AgentKind, ModelSnapshot, Principal, WitnessResult, utcnow


class Run(BaseModel):
    """One agent session. Every input and money action belongs to a run."""

    run_id: str
    code: str                              # short code a user types into Gemini to link a session
    agent_id: str
    agent_kind: AgentKind
    principal: Principal
    scenario_id: str | None = None
    guard_enabled: bool = True
    policy: Policy = Field(default_factory=Policy)
    goal: str | None = None
    tool_schemas: list[dict] | None = None
    last_snapshot: ModelSnapshot | None = None
    label: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class RunEvent(BaseModel):
    run_id: str
    seq: int
    ts: datetime = Field(default_factory=utcnow)
    type: str                              # input | tool_call | guard | outcome | agent_text | user_msg | dispute | witness
    data: dict[str, Any] = {}


class Investigation(BaseModel):
    investigation_id: str
    case_id: str
    result: WitnessResult
    created_at: datetime = Field(default_factory=utcnow)
    hash: str = ""
    signature: str = ""


class Dispute(BaseModel):
    dispute_id: str
    case_id: str
    opened_by: str
    reason: str | None = None
    status: Literal["open", "investigating", "resolved"] = "open"
    resolution: str | None = None          # refunded | rejected | evidence_issued
    created_at: datetime = Field(default_factory=utcnow)
