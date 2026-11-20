"""PaymentRail: one interface, several sandbox adapters. All amounts in paise.

Guard always runs before a rail call. See skills/payment-rails/SKILL.md.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Literal, Protocol

RailName = Literal["razorpay", "cashfree", "mock"]
log = logging.getLogger("saakshi.rails")


@dataclass
class RailResult:
    ok: bool
    rail: RailName
    ref_id: str | None        # stored as CaseFile.rail_ref
    status: str               # processed | queued | failed
    raw: dict = field(default_factory=dict)
    error: str | None = None


class PaymentRail(Protocol):
    name: str

    def charge(self, order_ref: str, amount_paise: int, payer_vpa: str, payee_vpa: str,
               idempotency_key: str) -> RailResult:
        """A customer pays a merchant for an order."""
        ...

    def refund(self, payment_id: str, amount_paise: int, idempotency_key: str) -> RailResult: ...

    def payout(self, vpa: str, amount_paise: int, purpose: str,
               idempotency_key: str) -> RailResult:
        """Money to any VPA (the rail an injected payout or payee swap targets)."""
        ...


class FallbackRail:
    """Primary provider with the mock UPI switch behind it.

    Falls back only when the provider cannot be used at all (not configured, feature not
    enabled, network down) — never when the provider declined a payment. The result says so
    in raw["fallback_reason"], and rail="mock" records what actually moved the money.
    """

    _CONFIG_ERRORS = ("not_configured", "not enabled", "not activated", "unauthorized", "authentication",
                      "feature", "access", "connect", "timed out", "requested url", "not allowed",
                      "not supported")

    def __init__(self, primary: PaymentRail, fallback: PaymentRail):
        self.primary, self.fallback = primary, fallback
        self.name = f"{primary.name}+{fallback.name}"

    def _with_fallback(self, method: str, *args) -> RailResult:
        res: RailResult = getattr(self.primary, method)(*args)
        if res.ok or not res.error or not any(s in res.error.lower() for s in self._CONFIG_ERRORS):
            return res
        log.warning("%s.%s unavailable (%s); using %s", self.primary.name, method, res.error, self.fallback.name)
        fb: RailResult = getattr(self.fallback, method)(*args)
        fb.raw = {**fb.raw, "fallback_reason": f"{self.primary.name}: {res.error}"}
        return fb

    def charge(self, *args) -> RailResult:
        return self._with_fallback("charge", *args)

    def refund(self, payment_id: str, amount_paise: int, idempotency_key: str) -> RailResult:
        # refunds go back through the rail that took the payment
        rail = self.fallback if payment_id.startswith("mock_") else self.primary
        return rail.refund(payment_id, amount_paise, idempotency_key)

    def payout(self, *args) -> RailResult:
        return self._with_fallback("payout", *args)


def get_rail(name: str | None = None) -> PaymentRail:
    name = (name or os.environ.get("PAYMENT_RAIL", "mock")).lower()
    from saakshi.rails.mock import MockRail

    if name == "mock":
        return MockRail()
    if name == "razorpay":
        from saakshi.rails.razorpay_rail import RazorpayRail

        return FallbackRail(RazorpayRail(), MockRail())
    raise ValueError(f"unknown PAYMENT_RAIL {name!r}")
