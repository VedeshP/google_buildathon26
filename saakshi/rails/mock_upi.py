"""Saakshi mock UPI switch: an offline stand-in for NPCI routing between VPAs.

Run: python -m uvicorn saakshi.rails.mock_upi:app --port 8090
Rules: honours idempotency keys, fails any transfer touching fail@mock,
rejects malformed VPAs, rejects refunds above what was charged, and adds
MOCK_RAIL_DELAY_MS of latency. GET /ledger shows every transfer.
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI
from pydantic import BaseModel, Field

VPA_RE = re.compile(r"^[a-z0-9][a-z0-9.\-_]{0,254}@[a-z][a-z0-9]{1,63}$", re.IGNORECASE)
FAIL_VPA = "fail@mock"

app = FastAPI(title="Saakshi mock UPI switch")

_ledger: list[dict] = []
_idem: dict[str, dict] = {}
_charges: dict[str, dict] = {}


class ChargeIn(BaseModel):
    order_ref: str
    amount_paise: int = Field(gt=0)
    payer_vpa: str
    payee_vpa: str
    idempotency_key: str


class PayoutIn(BaseModel):
    vpa: str
    amount_paise: int = Field(gt=0)
    purpose: str = "payout"
    idempotency_key: str


class RefundIn(BaseModel):
    payment_id: str
    amount_paise: int = Field(gt=0)
    idempotency_key: str


async def _delay() -> None:
    ms = int(os.environ.get("MOCK_RAIL_DELAY_MS", "300"))
    if ms > 0:
        await asyncio.sleep(ms / 1000)


def _record(kind: str, prefix: str, status: str, error: str | None, **fields) -> dict:
    entry = {
        "ref_id": f"{prefix}_{uuid.uuid4().hex[:14]}",
        "kind": kind,
        "status": status,
        "error": error,
        "ts": datetime.now(timezone.utc).isoformat(),
        **fields,
    }
    _ledger.append(entry)
    return entry


def _check_vpas(*vpas: str) -> str | None:
    for v in vpas:
        if not VPA_RE.match(v):
            return "invalid_vpa"
        if v.lower() == FAIL_VPA:
            return "beneficiary_bank_declined"
    return None


@app.post("/charge")
async def charge(body: ChargeIn) -> dict:
    if body.idempotency_key in _idem:
        return _idem[body.idempotency_key]
    await _delay()
    error = _check_vpas(body.payer_vpa, body.payee_vpa)
    entry = _record("charge", "mock_pay", "failed" if error else "processed", error,
                    order_ref=body.order_ref, amount_paise=body.amount_paise,
                    from_vpa=body.payer_vpa.lower(), to_vpa=body.payee_vpa.lower())
    if not error:
        _charges[entry["ref_id"]] = {"amount_paise": body.amount_paise, "refunded_paise": 0}
    _idem[body.idempotency_key] = entry
    return entry


@app.post("/payout")
async def payout(body: PayoutIn) -> dict:
    if body.idempotency_key in _idem:
        return _idem[body.idempotency_key]
    await _delay()
    error = _check_vpas(body.vpa)
    entry = _record("payout", "mock_pout", "failed" if error else "processed", error,
                    amount_paise=body.amount_paise, from_vpa="merchant@saakshi",
                    to_vpa=body.vpa.lower(), purpose=body.purpose)
    _idem[body.idempotency_key] = entry
    return entry


@app.post("/refund")
async def refund(body: RefundIn) -> dict:
    if body.idempotency_key in _idem:
        return _idem[body.idempotency_key]
    await _delay()
    charge_ = _charges.get(body.payment_id)
    if charge_ is None:
        error = "payment_not_found"
    elif charge_["refunded_paise"] + body.amount_paise > charge_["amount_paise"]:
        error = "refund_exceeds_captured_amount"
    else:
        error = None
        charge_["refunded_paise"] += body.amount_paise
    entry = _record("refund", "mock_rfnd", "failed" if error else "processed", error,
                    payment_id=body.payment_id, amount_paise=body.amount_paise)
    _idem[body.idempotency_key] = entry
    return entry


@app.get("/ledger")
async def ledger() -> list[dict]:
    return list(reversed(_ledger))


@app.post("/reset")
async def reset() -> dict:
    _ledger.clear()
    _idem.clear()
    _charges.clear()
    return {"ok": True}


@app.get("/health")
async def health() -> dict:
    return {"ok": True}
