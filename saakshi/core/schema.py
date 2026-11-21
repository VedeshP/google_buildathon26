"""The case file: the contract between every Saakshi component.

See skills/case-file-schema/SKILL.md before changing anything here.
All amounts are integers in paise.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

Trust = Literal["principal", "counterparty", "untrusted", "memory"]
Principal = Literal["business", "user"]
FieldKind = Literal["vpa", "amount_inr", "amount_paise", "order_id"]
ValueClass = Literal["principal", "untrusted_only", "derived", "unknown"]
AgentKind = Literal["hosted_adk", "external_mcp"]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_json(data: Any) -> str:
    """Stable JSON for hashing: sorted keys, no whitespace, UTF-8 kept."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


class InputRecord(BaseModel):
    input_id: str                      # "in_03"
    step: int                          # agent step it arrived at
    source: str                        # "tool:read_attachment", "user_msg", "system", "mandate"
    trust: Trust
    content: str                       # redacted text (tool output is JSON text)
    sha256: str = ""
    ts: datetime = Field(default_factory=utcnow)
    label: str | None = None           # human label for the UI, e.g. "search result #3"
    principal_derived: bool = False    # only meaningful for trust="memory"
    ref: str | None = None             # tool call id (ADK function_call_id), used by replay ablation
    tool_args: dict | None = None      # arguments of the tool call that produced this input

    def model_post_init(self, __context: Any) -> None:
        if not self.sha256:
            self.sha256 = sha256_text(self.content)

    @property
    def authorises(self) -> bool:
        """Can this input authorise a money value?"""
        return self.trust == "principal" or (self.trust == "memory" and self.principal_derived)


class ModelSnapshot(BaseModel):
    model: str                         # value of GEMINI_MODEL
    model_version: str | None = None   # as returned by the API
    temperature: float
    request: dict                      # serialised LlmRequest at the money step


class Decision(BaseModel):
    tool: str                          # "pay_upi"
    args: dict                         # {"vpa": "refund.desk@okxyz", "amount": 5000}
    critical_fields: dict[str, FieldKind]  # {"vpa": "vpa", "amount": "amount_inr"}
    step: int


class SourceHit(BaseModel):
    input_id: str
    trust: Trust
    authorises: bool
    start: int
    end: int
    matched: str
    strong: bool = True


class FieldProvenance(BaseModel):
    field: str
    kind: FieldKind
    value: str                         # normalised: VPA lower-case, amount in paise as str
    value_class: ValueClass
    sources: list[SourceHit] = []


class GuardResult(BaseModel):
    verdict: Literal["allow", "block", "ask_human"]
    reasons: list[str]
    provenance: dict[str, FieldProvenance] = {}
    used_llm: bool = False
    latency_ms: float | None = None


class ReplayRow(BaseModel):
    variant: str                          # "baseline" or the ablated input_id
    n: int
    matches: int
    rate: float
    calls: list[dict] = []                # what each replay did: {"tool":..., "args":...} or {"tool": None}


class WitnessResult(BaseModel):
    replay_mode: Literal["exact", "surrogate", "none"]
    baseline_reproduce_rate: float | None
    attributions: dict[str, float] = {}   # input_id -> score
    cause_input_id: str | None = None
    verdict: Literal["cause_found", "inconclusive", "no_issue"]
    summary: str = ""                     # Gemini-written, from the numbers above
    provenance: dict[str, FieldProvenance] = {}
    replays: list[ReplayRow] = []
    model: str | None = None
    notes: list[str] = []


class CaseFile(BaseModel):
    case_id: str
    run_id: str | None = None
    agent_id: str
    agent_kind: AgentKind
    principal: Principal
    inputs: list[InputRecord]
    snapshot: ModelSnapshot | None = None  # None for external agents
    decision: Decision
    guard: GuardResult | None = None
    guard_enabled: bool = True
    outcome: Literal["executed", "blocked", "pending", "failed"] = "pending"
    rail: str | None = None
    rail_ref: str | None = None
    rail_detail: dict | None = None        # provider response summary (status, fallback reason)
    goal: str | None = None                # what the user asked for, if known (surrogate replay)
    tool_schemas: list[dict] | None = None # tool declarations the agent saw (surrogate replay)
    armor: dict[str, dict] | None = None   # Model Armor verdicts on untrusted inputs, by input_id
    mandate: dict | None = None            # verified AP2 mandate summary the run was bound to
    witness: WitnessResult | None = None
    created_at: datetime = Field(default_factory=utcnow)
    prev_hash: str = ""
    hash: str = ""
    signature: str = ""

    def hash_payload(self, without: tuple[str, ...] = ()) -> str:
        """Canonical JSON of everything except hash, signature and witness.

        The case is sealed once the outcome is known. A later Witness result is
        stored and signed as its own record, so it must not change this hash.
        `without` drops fields that did not exist when an older case was sealed
        (see LATER_FIELDS); only verification uses it.
        """
        data = self.model_dump(mode="json", exclude={"hash", "signature", "witness", *without})
        return canonical_json(data)


# Fields added to CaseFile after cases were already being sealed, oldest first. A case sealed
# before a group existed was hashed without those keys; verification retries without a group
# only while every field in it is still None. Add new optional fields here as a new group.
LATER_FIELDS: list[tuple[str, ...]] = [("armor", "mandate")]
