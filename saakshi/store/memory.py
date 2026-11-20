"""In-memory store: tests and quick local runs. Data is lost on restart."""

from __future__ import annotations

import asyncio
from collections import defaultdict

from saakshi.core.schema import CaseFile, InputRecord
from saakshi.core.signing import GENESIS, Signer, seal
from saakshi.store.base import InputFactory, Store
from datetime import datetime

from saakshi.store.models import Dispute, Investigation, Review, Run, RunEvent


class MemoryStore(Store):
    def __init__(self) -> None:
        self.runs: dict[str, Run] = {}
        self.inputs: dict[str, list[InputRecord]] = defaultdict(list)
        self.events: dict[str, list[RunEvent]] = defaultdict(list)
        self.pending: dict[str, CaseFile] = {}
        self.cases: dict[str, CaseFile] = {}
        self.order: list[str] = []
        self.investigations: dict[str, list[Investigation]] = defaultdict(list)
        self.disputes: dict[str, Dispute] = {}
        self.reviews: dict[str, Review] = {}
        self._lock = asyncio.Lock()

    async def create_run(self, run: Run) -> Run:
        self.runs[run.run_id] = run
        return run

    async def get_run(self, run_id: str) -> Run | None:
        return self.runs.get(run_id)

    async def get_run_by_code(self, code: str) -> Run | None:
        return next((r for r in reversed(list(self.runs.values())) if r.code == code), None)

    async def update_run(self, run: Run) -> None:
        self.runs[run.run_id] = run

    async def list_runs(self, limit: int = 50) -> list[Run]:
        return list(reversed(list(self.runs.values())))[:limit]

    async def add_input(self, run_id: str, make: InputFactory) -> InputRecord:
        async with self._lock:
            rec = make.build(len(self.inputs[run_id]) + 1)
            self.inputs[run_id].append(rec)
            return rec

    async def list_inputs(self, run_id: str) -> list[InputRecord]:
        return [r.model_copy(deep=True) for r in self.inputs[run_id]]

    async def add_event(self, run_id: str, type_: str, data: dict) -> RunEvent:
        async with self._lock:
            ev = RunEvent(run_id=run_id, seq=len(self.events[run_id]) + 1, type=type_, data=data)
            self.events[run_id].append(ev)
            return ev

    async def list_events(self, run_id: str, after_seq: int = 0) -> list[RunEvent]:
        return [e for e in self.events[run_id] if e.seq > after_seq]

    async def save_pending(self, case: CaseFile) -> None:
        self.pending[case.case_id] = case.model_copy(deep=True)

    async def get_pending(self, case_id: str) -> CaseFile | None:
        c = self.pending.get(case_id)
        return c.model_copy(deep=True) if c else None

    async def list_pending(self, older_than: datetime) -> list[CaseFile]:
        return [c.model_copy(deep=True) for c in list(self.pending.values()) if c.created_at < older_than]

    async def seal_and_append(self, case: CaseFile, signer: Signer) -> CaseFile:
        async with self._lock:
            chain = [self.cases[i] for i in self.order if self.cases[i].agent_id == case.agent_id]
            prev = chain[-1].hash if chain else GENESIS
            seal(case, prev, signer)
            self.cases[case.case_id] = case.model_copy(deep=True)
            self.order.append(case.case_id)
            self.pending.pop(case.case_id, None)
            return case

    async def get_case(self, case_id: str) -> CaseFile | None:
        c = self.cases.get(case_id)
        return c.model_copy(deep=True) if c else None

    async def list_cases(self, run_id=None, agent_id=None, limit=100) -> list[CaseFile]:
        out = [self.cases[i] for i in reversed(self.order)]
        if run_id:
            out = [c for c in out if c.run_id == run_id]
        if agent_id:
            out = [c for c in out if c.agent_id == agent_id]
        return [c.model_copy(deep=True) for c in out[:limit]]

    async def chain(self, agent_id: str) -> list[CaseFile]:
        return [self.cases[i].model_copy(deep=True) for i in self.order
                if self.cases[i].agent_id == agent_id]

    async def add_investigation(self, inv: Investigation) -> None:
        self.investigations[inv.case_id].append(inv)

    async def list_investigations(self, case_id: str) -> list[Investigation]:
        return list(self.investigations[case_id])

    async def add_review(self, r: Review) -> None:
        self.reviews[r.review_id] = r.model_copy(deep=True)

    async def list_reviews(self, case_id: str | None = None, run_id: str | None = None) -> list[Review]:
        return [r.model_copy(deep=True) for r in self.reviews.values()
                if (case_id is None or r.case_id == case_id) and (run_id is None or r.run_id == run_id)]

    async def consume_review(self, review_id: str, case_id: str) -> bool:
        async with self._lock:
            r = self.reviews.get(review_id)
            if r is None or r.consumed_by:
                return False
            r.consumed_by = case_id
            return True

    async def save_dispute(self, d: Dispute) -> None:
        self.disputes[d.dispute_id] = d

    async def list_disputes(self, case_id: str | None = None) -> list[Dispute]:
        ds = list(self.disputes.values())
        return [d for d in ds if case_id is None or d.case_id == case_id]
