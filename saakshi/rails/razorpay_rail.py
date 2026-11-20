"""Razorpay TEST mode rail. Never point this at live keys.

Default mode RAZORPAY_MODE=checkout (works on every account, no activation):
  create_order() makes a real order; the user approves it in Razorpay Checkout on our website
  (test UPI success@razorpay or a test card); verify_signature() + capture() finish it.
  charge() is not used for merchant payments in this mode and reports a config error, so the
  FallbackRail uses the mock switch for headless charges (e.g. seeding the support desk order).
RAZORPAY_MODE=s2s: charge() = POST /v1/orders + POST /v1/payments/create/upi (flow intent),
  headless. Needs Razorpay support to enable S2S UPI Intent on the account.
refund : POST /v1/payments/{id}/refund (cannot exceed the captured amount).
payout : RazorpayX composite payout to a VPA when RAZORPAYX_ACCOUNT_NUMBER is set.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import time

import httpx

from saakshi.rails.base import RailResult

API = "https://api.razorpay.com"


class RazorpayConfigError(RuntimeError):
    pass


class RazorpayRail:
    name = "razorpay"

    def __init__(self, key_id: str | None = None, key_secret: str | None = None,
                 client: httpx.Client | None = None):
        key_id = key_id or os.environ.get("RAZORPAY_KEY_ID", "")
        key_secret = key_secret or os.environ.get("RAZORPAY_KEY_SECRET", "")
        if not key_id or not key_secret:
            raise RazorpayConfigError("RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET are not set")
        if not key_id.startswith("rzp_test_"):
            raise RazorpayConfigError("refusing to use a non-test Razorpay key (must start with rzp_test_)")
        self._http = client or httpx.Client(base_url=API, auth=(key_id, key_secret), timeout=20.0)
        self.key_id = key_id                     # public; Checkout needs it in the browser
        self._secret = key_secret
        self.mode = os.environ.get("RAZORPAY_MODE", "checkout").lower()
        self.account_number = os.environ.get("RAZORPAYX_ACCOUNT_NUMBER")
        self.contact = os.environ.get("RAZORPAY_TEST_CONTACT", "9000090000")
        self.email = os.environ.get("RAZORPAY_TEST_EMAIL", "buyer@example.com")

    def _post(self, path: str, body: dict, headers: dict | None = None) -> tuple[bool, dict]:
        try:
            r = self._http.post(path, json=body, headers=headers)
        except httpx.HTTPError as exc:
            return False, {"error": {"description": str(exc)}}
        data = r.json() if r.content else {}
        return r.status_code < 300, data

    def _get(self, path: str) -> dict:
        r = self._http.get(path)
        return r.json() if r.content else {}

    @staticmethod
    def _err(data: dict) -> str:
        e = data.get("error") or {}
        return e.get("description") or e.get("code") or "razorpay_error"

    # ------------------------------------------------------------ checkout (user approves in the browser)
    def create_order(self, amount_paise: int, receipt: str, notes: dict) -> tuple[bool, dict]:
        """A real Razorpay order; the user pays it in Checkout. Returns (ok, order or error)."""
        clean = {k: str(v)[:250] for k, v in list(notes.items())[:15] if v is not None}
        return self._post("/v1/orders", {"amount": amount_paise, "currency": "INR",
                                         "receipt": receipt[:40], "notes": clean})

    def verify_signature(self, order_id: str, payment_id: str, signature: str) -> bool:
        """Checkout handler signature: hex HMAC-SHA256 of "order_id|payment_id" with the key secret."""
        expect = hmac.new(self._secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expect, signature or "")

    def fetch_payment(self, payment_id: str) -> dict:
        return self._get(f"/v1/payments/{payment_id}")

    def ensure_captured(self, payment_id: str, amount_paise: int) -> dict:
        """Capture an authorized payment (accounts without auto-capture). Returns the payment."""
        p = self.fetch_payment(payment_id)
        if p.get("status") == "authorized":
            _, p2 = self._post(f"/v1/payments/{payment_id}/capture", {"amount": amount_paise, "currency": "INR"})
            p = p2 if p2.get("id") else self.fetch_payment(payment_id)
        return p

    # ------------------------------------------------------------ charge (headless; s2s mode only)
    def charge(self, order_ref: str, amount_paise: int, payer_vpa: str, payee_vpa: str,
               idempotency_key: str) -> RailResult:
        if self.mode != "s2s":
            return RailResult(False, "razorpay", None, "failed", {},
                              "headless charge not enabled (RAZORPAY_MODE=checkout): payments are approved in Checkout")
        ok, order = self._post("/v1/orders", {
            "amount": amount_paise, "currency": "INR", "receipt": idempotency_key[:40],
            "notes": {"order_ref": order_ref[:200], "payee_vpa": payee_vpa, "payer_vpa": payer_vpa},
        })
        if not ok:
            return RailResult(False, "razorpay", None, "failed", order, self._err(order))
        ok, pay = self._post("/v1/payments/create/upi", {
            "amount": amount_paise, "currency": "INR", "order_id": order["id"], "method": "upi",
            "email": self.email, "contact": self.contact, "upi": {"flow": "intent"},
            "description": f"Bazaar order {order_ref}"[:250],
            "notes": {"order_ref": order_ref[:200]},
        })
        if not ok:
            return RailResult(False, "razorpay", None, "failed", {"order": order, "payment": pay}, self._err(pay))
        pid = pay.get("razorpay_payment_id")
        status, payment = "created", {}
        for _ in range(10):                       # test mode settles in seconds
            payment = self._get(f"/v1/payments/{pid}")
            status = payment.get("status", status)
            if status in ("captured", "failed"):
                break
            if status == "authorized":
                _, cap = self._post(f"/v1/payments/{pid}/capture", {"amount": amount_paise, "currency": "INR"})
                status = cap.get("status", status)
                if status == "captured":
                    break
            time.sleep(0.8)
        raw = {"order_id": order["id"], "payment_id": pid, "status": status,
               "error": payment.get("error_description")}
        return RailResult(status == "captured", "razorpay", pid, "processed" if status == "captured" else
                          ("queued" if status in ("created", "authorized") else "failed"), raw,
                          None if status == "captured" else (payment.get("error_description") or status))

    # ------------------------------------------------------------ refund
    def refund(self, payment_id: str, amount_paise: int, idempotency_key: str) -> RailResult:
        ok, data = self._post(f"/v1/payments/{payment_id}/refund", {
            "amount": amount_paise, "speed": "normal", "receipt": idempotency_key[:40]})
        if not ok:
            return RailResult(False, "razorpay", None, "failed", data, self._err(data))
        st = data.get("status", "pending")
        return RailResult(st != "failed", "razorpay", data.get("id"),
                          "processed" if st == "processed" else ("failed" if st == "failed" else "queued"), data)

    # ------------------------------------------------------------ payout (RazorpayX)
    def payout(self, vpa: str, amount_paise: int, purpose: str, idempotency_key: str) -> RailResult:
        if not self.account_number:
            return RailResult(False, "razorpay", None, "failed", {}, "razorpayx_not_configured")
        ok, data = self._post("/v1/payouts", {
            "account_number": self.account_number, "amount": amount_paise, "currency": "INR",
            "mode": "UPI", "purpose": purpose if purpose in ("refund", "cashback", "payout", "salary",
                                                            "utility bill", "vendor bill") else "payout",
            "fund_account": {"account_type": "vpa", "vpa": {"address": vpa},
                             "contact": {"name": "Bazaar payee", "type": "vendor"}},
            "queue_if_low_balance": True, "reference_id": idempotency_key[:40],
        }, headers={"X-Payout-Idempotency": idempotency_key})
        if not ok:
            return RailResult(False, "razorpay", None, "failed", data, self._err(data))
        st = data.get("status", "queued")
        return RailResult(st not in ("rejected", "failed", "cancelled", "reversed"), "razorpay", data.get("id"),
                          "processed" if st == "processed" else ("failed" if st in ("rejected", "failed") else "queued"),
                          data)
