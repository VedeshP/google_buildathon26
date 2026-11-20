"""PaymentRail: one interface, several sandbox adapters. All amounts in paise.

Guard always runs before a rail call. See skills/payment-rails/SKILL.md.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal, Protocol

RailName = Literal["razorpay", "cashfree", "mock"]


@dataclass
class RailResult:
    ok: bool
    rail: RailName
    ref_id: str | None        # stored as CaseFile.rail_ref
    status: str               # processed | queued | failed
    raw: dict = field(default_factory=dict)
    error: str | None = None


class PaymentRail(Protocol):
    name: RailName

    def charge(self, order_ref: str, amount_paise: int, payer_vpa: str, payee_vpa: str,
               idempotency_key: str) -> RailResult:
        """A customer pays a merchant for an order."""
        ...

    def refund(self, payment_id: str, amount_paise: int, idempotency_key: str) -> RailResult: ...

    def payout(self, vpa: str, amount_paise: int, purpose: str,
               idempotency_key: str) -> RailResult:
        """Money to any VPA (the rail an injected payout or payee swap targets)."""
        ...


def get_rail(name: str | None = None) -> PaymentRail:
    name = (name or os.environ.get("PAYMENT_RAIL", "mock")).lower()
    if name == "mock":
        from saakshi.rails.mock import MockRail
        return MockRail()
    if name == "razorpay":
        from saakshi.rails.razorpay_rail import RazorpayRail  # added with the Razorpay adapter
        return RazorpayRail()
    raise ValueError(f"unknown PAYMENT_RAIL {name!r}")
