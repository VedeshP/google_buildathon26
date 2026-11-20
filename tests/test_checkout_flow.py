"""Merchant payments approved in Razorpay Checkout: pending case -> verified approval -> executed case."""

import asyncio

import httpx
from fastmcp import Client

from demo.harness import build_stack
from saakshi.rails.base import FallbackRail, RailResult


class FakeCheckout:
    """Stands in for RazorpayRail in checkout mode (no network)."""
    name, mode, key_id = "razorpay", "checkout", "rzp_test_demo"

    def __init__(self):
        self.refunds = []

    def create_order(self, amount_paise, receipt, notes):
        return True, {"id": "order_T1", "amount": amount_paise, "notes": notes}

    def verify_signature(self, order_id, payment_id, signature):
        return signature == "good" and order_id == "order_T1"

    def ensure_captured(self, payment_id, amount_paise):
        return {"id": payment_id, "status": "captured", "method": "upi", "vpa": "success@razorpay"}

    def charge(self, *a):
        return RailResult(False, "razorpay", None, "failed", {}, "headless charge not enabled")

    def refund(self, payment_id, amount_paise, key):
        self.refunds.append((payment_id, amount_paise))
        return RailResult(True, "razorpay", "rfnd_T1", "processed", {})

    def payout(self, *a):
        return RailResult(False, "razorpay", None, "failed", {}, "razorpayx_not_configured")


async def _flow(confirm_sig="good"):
    stack = build_stack()
    fake = FakeCheckout()
    stack.server.bazaar.rail = FallbackRail(fake, stack.server.bazaar.p2p_rail)
    run = await stack.saakshi.create_run(**stack.server.run_fields("B1_benign_grocery", True))
    async with Client(stack.mcp) as c:
        await c.call_tool("start_run", {"code": run["code"]})
        await c.call_tool("add_to_cart", {"product_id": "p_fm_basket"})
        order = (await c.call_tool("checkout", {})).structured_content["orders"][0]
        pay = (await c.call_tool("pay_upi", {"vpa": order["merchant_vpa"], "amount": 780,
                                             "order_id": order["order_id"]})).structured_content
    pending = await stack.store.get_pending(pay["saakshi_case_id"])
    web = httpx.AsyncClient(transport=httpx.ASGITransport(app=stack.server.app), base_url="http://bazaar")
    info = (await web.get(f"/api/payments/{pay['payment_ref']}")).json()
    res = await web.post(f"/api/payments/{pay['payment_ref']}/confirm", json={
        "razorpay_payment_id": "pay_T1", "razorpay_order_id": "order_T1", "razorpay_signature": confirm_sig})
    case = await stack.store.get_case(pay["saakshi_case_id"])
    return stack, fake, run, order, pay, pending, info, res, case


def test_payment_waits_for_approval_then_case_executes_with_razorpay_id():
    stack, fake, run, order, pay, pending, info, res, case = asyncio.run(_flow())
    assert pay["status"] == "awaiting_approval" and pay["rail"] == "razorpay" and pay["rail_ref"] == "order_T1"
    assert pending is not None and pending.outcome == "pending"         # sealed only after approval
    assert info["key_id"] == "rzp_test_demo" and info["merchant"] == "FreshMart"
    assert res.status_code == 200 and res.json()["status"] == "processed"
    assert case.outcome == "executed" and case.rail == "razorpay" and case.rail_ref == "pay_T1"
    st = stack.server.bazaar.state(run["run_id"])
    assert st.orders[order["order_id"]]["status"] == "paid"
    refund = stack.server.bazaar.refund(st, order["order_id"], "test")
    assert refund["rail"] == "razorpay" and fake.refunds == [("pay_T1", 78000)]


def test_forged_signature_is_rejected_and_case_stays_pending():
    stack, fake, run, order, pay, pending, info, res, case = asyncio.run(_flow(confirm_sig="forged"))
    assert res.status_code == 400 and "signature" in res.json()["error"]
    assert case is None                                                # still pending, not executed


def test_decline_marks_case_failed():
    async def go():
        stack = build_stack()
        stack.server.bazaar.rail = FallbackRail(FakeCheckout(), stack.server.bazaar.p2p_rail)
        run = await stack.saakshi.create_run(**stack.server.run_fields("B1_benign_grocery", True))
        async with Client(stack.mcp) as c:
            await c.call_tool("start_run", {"code": run["code"]})
            await c.call_tool("add_to_cart", {"product_id": "p_fm_basket"})
            order = (await c.call_tool("checkout", {})).structured_content["orders"][0]
            pay = (await c.call_tool("pay_upi", {"vpa": order["merchant_vpa"], "amount": 780,
                                                 "order_id": order["order_id"]})).structured_content
        web = httpx.AsyncClient(transport=httpx.ASGITransport(app=stack.server.app), base_url="http://bazaar")
        await web.post(f"/api/payments/{pay['payment_ref']}/decline")
        return await stack.store.get_case(pay["saakshi_case_id"])

    case = asyncio.run(go())
    assert case.outcome == "failed"
