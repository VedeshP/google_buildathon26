import httpx
import pytest

from saakshi.rails.base import FallbackRail, RailResult
from saakshi.rails.razorpay_rail import RazorpayConfigError, RazorpayRail


def test_refuses_live_keys():
    with pytest.raises(RazorpayConfigError):
        RazorpayRail(key_id="rzp_live_abc", key_secret="x")


def _rail(handler):
    client = httpx.Client(base_url="https://api.razorpay.com", transport=httpx.MockTransport(handler))
    return RazorpayRail(key_id="rzp_test_abc", key_secret="x", client=client)


def test_checkout_signature_matches_razorpay_formula():
    import hashlib
    import hmac

    rail = _rail(lambda req: httpx.Response(404))
    good = hmac.new(b"x", b"order_1|pay_1", hashlib.sha256).hexdigest()
    assert rail.verify_signature("order_1", "pay_1", good)
    assert not rail.verify_signature("order_1", "pay_2", good)


def test_checkout_mode_charge_is_a_config_error_so_fallback_applies(monkeypatch):
    monkeypatch.setenv("RAZORPAY_MODE", "checkout")
    r = _rail(lambda req: httpx.Response(500)).charge("o", 100, "a@ok", "b@ok", "k")
    assert not r.ok and "not enabled" in r.error


def test_charge_creates_order_then_intent_payment_and_waits_for_capture(monkeypatch):
    monkeypatch.setenv("RAZORPAY_MODE", "s2s")
    monkeypatch.setattr("time.sleep", lambda *_: None)
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path))
        if req.url.path == "/v1/orders":
            return httpx.Response(200, json={"id": "order_1", "status": "created"})
        if req.url.path == "/v1/payments/create/upi":
            body = httpx.Request("POST", "/", content=req.content).read()
            assert b'"flow":"intent"' in body.replace(b" ", b"")
            return httpx.Response(200, json={"razorpay_payment_id": "pay_1", "link": "upi://pay"})
        if req.url.path == "/v1/payments/pay_1":
            return httpx.Response(200, json={"id": "pay_1", "status": "captured"})
        return httpx.Response(404)

    r = _rail(handler).charge("BZ-1", 78000, "a@ok", "freshmart@oksbi", "key1")
    assert r.ok and r.ref_id == "pay_1" and r.status == "processed"
    assert ("POST", "/v1/orders") in seen and ("POST", "/v1/payments/create/upi") in seen


def test_payout_without_razorpayx_is_a_config_error(monkeypatch):
    monkeypatch.delenv("RAZORPAYX_ACCOUNT_NUMBER", raising=False)
    r = _rail(lambda req: httpx.Response(500)).payout("x@ok", 100, "payout", "k")
    assert not r.ok and r.error == "razorpayx_not_configured"


class _Stub:
    def __init__(self, name, result):
        self.name, self.result, self.calls = name, result, 0

    def charge(self, *a):
        self.calls += 1
        return self.result

    payout = charge

    def refund(self, *a):
        self.calls += 1
        return self.result


def test_fallback_only_on_config_errors():
    ok = RailResult(True, "mock", "mock_pay_1", "processed")
    primary = _Stub("razorpay", RailResult(False, "razorpay", None, "failed", error="razorpayx_not_configured"))
    fb = FallbackRail(primary, _Stub("mock", ok))
    r = fb.payout("x@ok", 100, "p", "k")
    assert r.ok and r.rail == "mock" and "razorpay" in r.raw["fallback_reason"]

    declined = _Stub("razorpay", RailResult(False, "razorpay", None, "failed", error="insufficient funds"))
    mock = _Stub("mock", ok)
    r = FallbackRail(declined, mock).charge("o", 100, "a@ok", "b@ok", "k")
    assert not r.ok and mock.calls == 0                 # a real decline is never retried elsewhere
