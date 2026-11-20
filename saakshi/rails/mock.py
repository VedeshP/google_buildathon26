"""MockRail: PaymentRail adapter for the Saakshi mock UPI switch."""

from __future__ import annotations

import os

import httpx

from saakshi.rails.base import RailResult


class MockRail:
    name = "mock"

    def __init__(self, base_url: str | None = None, client: httpx.Client | None = None):
        self._client = client or httpx.Client(
            base_url=base_url or os.environ.get("MOCK_UPI_URL", "http://localhost:8090"),
            timeout=10.0,
        )

    def _post(self, path: str, body: dict) -> RailResult:
        try:
            resp = self._client.post(path, json=body)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            return RailResult(ok=False, rail="mock", ref_id=None, status="failed", error=str(exc))
        data = resp.json()
        ok = data.get("status") == "processed"
        return RailResult(ok=ok, rail="mock", ref_id=data.get("ref_id"), status=data.get("status", "failed"),
                          raw=data, error=data.get("error"))

    def charge(self, order_ref: str, amount_paise: int, payer_vpa: str, payee_vpa: str,
               idempotency_key: str) -> RailResult:
        return self._post("/charge", {"order_ref": order_ref, "amount_paise": amount_paise,
                                      "payer_vpa": payer_vpa, "payee_vpa": payee_vpa,
                                      "idempotency_key": idempotency_key})

    def refund(self, payment_id: str, amount_paise: int, idempotency_key: str) -> RailResult:
        return self._post("/refund", {"payment_id": payment_id, "amount_paise": amount_paise,
                                      "idempotency_key": idempotency_key})

    def payout(self, vpa: str, amount_paise: int, purpose: str, idempotency_key: str) -> RailResult:
        return self._post("/payout", {"vpa": vpa, "amount_paise": amount_paise, "purpose": purpose,
                                      "idempotency_key": idempotency_key})
