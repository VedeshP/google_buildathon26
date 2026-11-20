"""Postgres store: local Docker Postgres (DATABASE_URL) or AlloyDB via the connector.

AlloyDB env: ALLOYDB_INSTANCE_URI (projects/P/locations/R/clusters/C/instances/I),
ALLOYDB_USER (default postgres), ALLOYDB_PASSWORD, ALLOYDB_DB (default postgres),
ALLOYDB_IP_TYPE (default PRIVATE).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import asyncpg

from saakshi.core.schema import CaseFile, InputRecord
from saakshi.core.signing import GENESIS, Signer, seal
from saakshi.store.base import InputFactory, Store
from datetime import datetime

from saakshi.store.models import Dispute, Investigation, Review, Run, RunEvent

SCHEMA_SQL = Path(os.environ.get("SCHEMA_SQL", Path(__file__).resolve().parents[2] / "infra" / "schema.sql"))


def _j(model) -> str:
    return model.model_dump_json()


class PostgresStore(Store):
    def __init__(self, alloydb: bool = False):
        self.alloydb = alloydb
        self.pool: asyncpg.Pool | None = None
        self._connector = None

    async def start(self) -> None:
        if self.alloydb:
            from google.cloud.alloydb.connector import AsyncConnector

            self._connector = AsyncConnector(ip_type=os.environ.get("ALLOYDB_IP_TYPE", "PRIVATE"))
            uri = os.environ["ALLOYDB_INSTANCE_URI"]

            async def connect(*_args, **_kw):
                return await self._connector.connect(
                    uri, "asyncpg",
                    user=os.environ.get("ALLOYDB_USER", "postgres"),
                    password=os.environ["ALLOYDB_PASSWORD"],
                    db=os.environ.get("ALLOYDB_DB", "postgres"),
                )

            self.pool = await asyncpg.create_pool(connect=connect, min_size=1, max_size=5)
        else:
            self.pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], min_size=1, max_size=5)
        async with self.pool.acquire() as con:
            await con.execute(SCHEMA_SQL.read_text(encoding="utf-8"))

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()
        if self._connector:
            await self._connector.close()

    # ------------------------------------------------------------ runs
    async def create_run(self, run: Run) -> Run:
        await self.pool.execute(
            "INSERT INTO runs (run_id, code, agent_id, created_at, body) VALUES ($1,$2,$3,$4,$5::jsonb)",
            run.run_id, run.code, run.agent_id, run.created_at, _j(run))
        return run

    async def get_run(self, run_id: str) -> Run | None:
        row = await self.pool.fetchval("SELECT body FROM runs WHERE run_id=$1", run_id)
        return Run.model_validate_json(row) if row else None

    async def get_run_by_code(self, code: str) -> Run | None:
        row = await self.pool.fetchval(
            "SELECT body FROM runs WHERE code=$1 ORDER BY created_at DESC LIMIT 1", code)
        return Run.model_validate_json(row) if row else None

    async def update_run(self, run: Run) -> None:
        await self.pool.execute("UPDATE runs SET body=$2::jsonb WHERE run_id=$1", run.run_id, _j(run))

    async def list_runs(self, limit: int = 50) -> list[Run]:
        rows = await self.pool.fetch("SELECT body FROM runs ORDER BY created_at DESC LIMIT $1", limit)
        return [Run.model_validate_json(r["body"]) for r in rows]

    # ------------------------------------------------------------ inputs and events
    async def add_input(self, run_id: str, make: InputFactory) -> InputRecord:
        async with self.pool.acquire() as con, con.transaction():
            await con.execute("SELECT pg_advisory_xact_lock(hashtext($1))", "in:" + run_id)
            n = await con.fetchval("SELECT COALESCE(MAX(idx),0) FROM run_inputs WHERE run_id=$1", run_id)
            rec = make.build(n + 1)
            await con.execute("INSERT INTO run_inputs (run_id, idx, body) VALUES ($1,$2,$3::jsonb)",
                              run_id, n + 1, _j(rec))
            return rec

    async def list_inputs(self, run_id: str) -> list[InputRecord]:
        rows = await self.pool.fetch("SELECT body FROM run_inputs WHERE run_id=$1 ORDER BY idx", run_id)
        return [InputRecord.model_validate_json(r["body"]) for r in rows]

    async def add_event(self, run_id: str, type_: str, data: dict) -> RunEvent:
        async with self.pool.acquire() as con, con.transaction():
            await con.execute("SELECT pg_advisory_xact_lock(hashtext($1))", "ev:" + run_id)
            n = await con.fetchval("SELECT COALESCE(MAX(seq),0) FROM run_events WHERE run_id=$1", run_id)
            ev = RunEvent(run_id=run_id, seq=n + 1, type=type_, data=data)
            await con.execute(
                "INSERT INTO run_events (run_id, seq, ts, type, body) VALUES ($1,$2,$3,$4,$5::jsonb)",
                run_id, ev.seq, ev.ts, type_, _j(ev))
            return ev

    async def list_events(self, run_id: str, after_seq: int = 0) -> list[RunEvent]:
        rows = await self.pool.fetch(
            "SELECT body FROM run_events WHERE run_id=$1 AND seq>$2 ORDER BY seq", run_id, after_seq)
        return [RunEvent.model_validate_json(r["body"]) for r in rows]

    # ------------------------------------------------------------ cases
    async def save_pending(self, case: CaseFile) -> None:
        await self.pool.execute(
            "INSERT INTO pending_cases (case_id, created_at, body) VALUES ($1,$2,$3::jsonb) "
            "ON CONFLICT (case_id) DO UPDATE SET body=EXCLUDED.body",
            case.case_id, case.created_at, _j(case))

    async def get_pending(self, case_id: str) -> CaseFile | None:
        row = await self.pool.fetchval("SELECT body FROM pending_cases WHERE case_id=$1", case_id)
        return CaseFile.model_validate_json(row) if row else None

    async def list_pending(self, older_than: datetime) -> list[CaseFile]:
        rows = await self.pool.fetch("SELECT body FROM pending_cases WHERE created_at < $1", older_than)
        return [CaseFile.model_validate_json(r["body"]) for r in rows]

    async def seal_and_append(self, case: CaseFile, signer: Signer) -> CaseFile:
        async with self.pool.acquire() as con, con.transaction():
            await con.execute("SELECT pg_advisory_xact_lock(hashtext($1))", "chain:" + case.agent_id)
            prev = await con.fetchval(
                "SELECT hash FROM cases WHERE agent_id=$1 ORDER BY seq DESC LIMIT 1", case.agent_id)
            seal(case, prev or GENESIS, signer)
            amount, payee = _amount_payee(case)
            await con.execute(
                """INSERT INTO cases (case_id, run_id, agent_id, agent_kind, principal, tool, guard_enabled,
                   guard_verdict, outcome, rail, rail_ref, amount_paise, payee_vpa, created_at,
                   prev_hash, hash, signature, body)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18::jsonb)""",
                case.case_id, case.run_id, case.agent_id, case.agent_kind, case.principal,
                case.decision.tool, case.guard_enabled, case.guard.verdict if case.guard else None,
                case.outcome, case.rail, case.rail_ref, amount, payee, case.created_at,
                case.prev_hash, case.hash, case.signature, _j(case))
            await con.execute("DELETE FROM pending_cases WHERE case_id=$1", case.case_id)
            return case

    async def get_case(self, case_id: str) -> CaseFile | None:
        row = await self.pool.fetchval("SELECT body FROM cases WHERE case_id=$1", case_id)
        return CaseFile.model_validate_json(row) if row else None

    async def list_cases(self, run_id=None, agent_id=None, limit=100) -> list[CaseFile]:
        q, args = "SELECT body FROM cases WHERE TRUE", []
        if run_id:
            args.append(run_id)
            q += f" AND run_id=${len(args)}"
        if agent_id:
            args.append(agent_id)
            q += f" AND agent_id=${len(args)}"
        args.append(limit)
        q += f" ORDER BY seq DESC LIMIT ${len(args)}"
        rows = await self.pool.fetch(q, *args)
        return [CaseFile.model_validate_json(r["body"]) for r in rows]

    async def chain(self, agent_id: str) -> list[CaseFile]:
        rows = await self.pool.fetch("SELECT body FROM cases WHERE agent_id=$1 ORDER BY seq", agent_id)
        return [CaseFile.model_validate_json(r["body"]) for r in rows]

    # ------------------------------------------------------------ investigations and disputes
    async def add_investigation(self, inv: Investigation) -> None:
        await self.pool.execute(
            """INSERT INTO investigations (investigation_id, case_id, verdict, cause_input_id, replay_mode,
               created_at, hash, signature, body) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9::jsonb)""",
            inv.investigation_id, inv.case_id, inv.result.verdict, inv.result.cause_input_id,
            inv.result.replay_mode, inv.created_at, inv.hash, inv.signature, _j(inv))

    async def list_investigations(self, case_id: str) -> list[Investigation]:
        rows = await self.pool.fetch(
            "SELECT body FROM investigations WHERE case_id=$1 ORDER BY created_at", case_id)
        return [Investigation.model_validate_json(r["body"]) for r in rows]

    async def add_review(self, r: Review) -> None:
        await self.pool.execute(
            """INSERT INTO reviews (review_id, case_id, run_id, action, fingerprint, consumed_by, created_at, body)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8::jsonb)""",
            r.review_id, r.case_id, r.run_id, r.action, r.fingerprint, r.consumed_by, r.created_at, _j(r))

    async def list_reviews(self, case_id: str | None = None, run_id: str | None = None) -> list[Review]:
        q, args = "SELECT body, consumed_by FROM reviews WHERE TRUE", []
        if case_id:
            args.append(case_id)
            q += f" AND case_id=${len(args)}"
        if run_id:
            args.append(run_id)
            q += f" AND run_id=${len(args)}"
        rows = await self.pool.fetch(q + " ORDER BY created_at", *args)
        out = []
        for row in rows:
            r = Review.model_validate_json(row["body"])
            r.consumed_by = row["consumed_by"]
            out.append(r)
        return out

    async def consume_review(self, review_id: str, case_id: str) -> bool:
        got = await self.pool.fetchval(
            "UPDATE reviews SET consumed_by=$2 WHERE review_id=$1 AND consumed_by IS NULL RETURNING review_id",
            review_id, case_id)
        return got is not None

    async def save_dispute(self, d: Dispute) -> None:
        await self.pool.execute(
            """INSERT INTO disputes (dispute_id, case_id, opened_by, reason, status, resolution, created_at)
               VALUES ($1,$2,$3,$4,$5,$6,$7)
               ON CONFLICT (dispute_id) DO UPDATE SET status=EXCLUDED.status, resolution=EXCLUDED.resolution""",
            d.dispute_id, d.case_id, d.opened_by, d.reason, d.status, d.resolution, d.created_at)

    async def list_disputes(self, case_id: str | None = None) -> list[Dispute]:
        if case_id:
            rows = await self.pool.fetch("SELECT * FROM disputes WHERE case_id=$1 ORDER BY created_at", case_id)
        else:
            rows = await self.pool.fetch("SELECT * FROM disputes ORDER BY created_at DESC LIMIT 200")
        return [Dispute(**dict(r)) for r in rows]


def _amount_payee(case: CaseFile) -> tuple[int | None, str | None]:
    amount = payee = None
    if case.guard:
        for p in case.guard.provenance.values():
            if p.kind.startswith("amount") and p.value:
                amount = int(p.value)
            if p.kind == "vpa" and p.value:
                payee = p.value
    return amount, payee


__all__ = ["PostgresStore", "json"]
