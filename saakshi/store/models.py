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
    mandate: dict | None = None            # verified AP2 mandate summary (the run's authority)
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


class Review(BaseModel):
    """A human decision on a payment Guard held for review (verdict ask_human).

    approve: the next identical call in the same run (same tool, payee and amount) is allowed once.
    Signed as its own record linked to the case hash, like an Investigation.
    """

    review_id: str
    case_id: str
    run_id: str | None = None
    action: Literal["approve", "reject"]
    reviewer: str
    note: str | None = None
    fingerprint: str                       # decision_fingerprint() of the held decision
    consumed_by: str | None = None         # case_id of the call the approval released (not signed)
    created_at: datetime = Field(default_factory=utcnow)
    hash: str = ""
    signature: str = ""

    def signed_payload(self) -> dict:
        return self.model_dump(mode="json", exclude={"consumed_by", "hash", "signature"})


class Dispute(BaseModel):
    dispute_id: str
    case_id: str
    opened_by: str
    reason: str | None = None
    status: Literal["open", "investigating", "resolved"] = "open"
    resolution: str | None = None          # refunded | rejected | evidence_issued
    created_at: datetime = Field(default_factory=utcnow)
