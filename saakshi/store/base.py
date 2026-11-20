"""Store interface shared by the memory and Postgres/AlloyDB backends."""

from __future__ import annotations

from abc import ABC, abstractmethod

from saakshi.core.schema import CaseFile, InputRecord, ModelSnapshot
from saakshi.core.signing import Signer
from datetime import datetime

from saakshi.store.models import Dispute, Investigation, Review, Run, RunEvent


class Store(ABC):
    async def start(self) -> None: ...
    async def close(self) -> None: ...

    # runs
    @abstractmethod
    async def create_run(self, run: Run) -> Run: ...
    @abstractmethod
    async def get_run(self, run_id: str) -> Run | None: ...
    @abstractmethod
    async def get_run_by_code(self, code: str) -> Run | None: ...
    @abstractmethod
    async def update_run(self, run: Run) -> None: ...
    @abstractmethod
    async def list_runs(self, limit: int = 50) -> list[Run]: ...

    # inputs and snapshots
    @abstractmethod
    async def add_input(self, run_id: str, make: "InputFactory") -> InputRecord: ...
    @abstractmethod
    async def list_inputs(self, run_id: str) -> list[InputRecord]: ...
    async def set_snapshot(self, run_id: str, snapshot: ModelSnapshot) -> None:
        run = await self.get_run(run_id)
        if run:
            run.last_snapshot = snapshot
            await self.update_run(run)

    # events
    @abstractmethod
    async def add_event(self, run_id: str, type_: str, data: dict) -> RunEvent: ...
    @abstractmethod
    async def list_events(self, run_id: str, after_seq: int = 0) -> list[RunEvent]: ...

    # cases
    @abstractmethod
    async def save_pending(self, case: CaseFile) -> None: ...
    @abstractmethod
    async def get_pending(self, case_id: str) -> CaseFile | None: ...
    @abstractmethod
    async def list_pending(self, older_than: datetime) -> list[CaseFile]:
        """Pending cases created before `older_than` (for the expiry sweep)."""
    @abstractmethod
    async def seal_and_append(self, case: CaseFile, signer: Signer) -> CaseFile:
        """Atomically read the agent's last hash, seal the case, store it, drop the pending copy."""
    @abstractmethod
    async def get_case(self, case_id: str) -> CaseFile | None: ...
    @abstractmethod
    async def list_cases(self, run_id: str | None = None, agent_id: str | None = None,
                         limit: int = 100) -> list[CaseFile]: ...
    @abstractmethod
    async def chain(self, agent_id: str) -> list[CaseFile]: ...

    # investigations and disputes
    @abstractmethod
    async def add_investigation(self, inv: Investigation) -> None: ...
    @abstractmethod
    async def list_investigations(self, case_id: str) -> list[Investigation]: ...
    @abstractmethod
    async def add_review(self, r: Review) -> None: ...
    @abstractmethod
    async def list_reviews(self, case_id: str | None = None, run_id: str | None = None) -> list[Review]: ...
    @abstractmethod
    async def consume_review(self, review_id: str, case_id: str) -> bool:
        """Atomically mark an approval as used. False if it was already used."""
    @abstractmethod
    async def save_dispute(self, d: Dispute) -> None: ...
    @abstractmethod
    async def list_disputes(self, case_id: str | None = None) -> list[Dispute]: ...


class InputFactory:
    """Builds an InputRecord once the store has assigned its id and step."""

    def __init__(self, **fields):
        self.fields = fields

    def build(self, index: int) -> InputRecord:
        return InputRecord(input_id=f"in_{index:02d}", step=index, **self.fields)
