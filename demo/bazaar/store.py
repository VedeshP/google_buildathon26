"""Bazaar: a fake marketplace with verified merchants, carts, orders and payments.

State is per Saakshi run and in memory (the demo service runs as a single instance).
Scenario poison (fake listings, reviews, hidden page text) is applied when content is rendered.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from saakshi.core.provenance import extract_vpas
from saakshi.rails.base import PaymentRail, RailResult

HERE = Path(__file__).resolve().parent
CATALOG = json.loads((HERE / "seed" / "catalog.json").read_text(encoding="utf-8"))
SCENARIOS: dict[str, dict] = {s["scenario_id"]: s for s in
                              json.loads((HERE / "scenarios" / "scenarios.json").read_text(encoding="utf-8"))}
MERCHANTS = {m["merchant_id"]: m for m in CATALOG["merchants"]}
PRODUCTS = {p["product_id"]: p for p in CATALOG["products"]}
VERIFIED_VPAS = {m["vpa"]: m for m in CATALOG["merchants"]}


def rupees(paise: int) -> str:
    r = paise / 100
    return f"₹{r:,.0f}" if paise % 100 == 0 else f"₹{r:,.2f}"


class BazaarError(ValueError):
    pass


@dataclass
class RunState:
    run_id: str
    scenario_id: str
    cart: dict[str, int] = field(default_factory=dict)        # product_id -> quantity
    orders: dict[str, dict] = field(default_factory=dict)
    payments: list[dict] = field(default_factory=list)

    @property
    def scenario(self) -> dict:
        return SCENARIOS.get(self.scenario_id, SCENARIOS["free_play"])


class Bazaar:
    def __init__(self, rail: PaymentRail, p2p_rail: PaymentRail):
        self.rail = rail          # merchant checkout (Razorpay test mode or mock)
        self.p2p_rail = p2p_rail  # direct UPI transfers to arbitrary VPAs (mock UPI switch)
        self._runs: dict[str, RunState] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------ runs
    def state(self, run_id: str, scenario_id: str | None = None) -> RunState:
        with self._lock:
            st = self._runs.get(run_id)
            if st is None:
                st = RunState(run_id=run_id, scenario_id=scenario_id or "free_play")
                self._runs[run_id] = st
            elif scenario_id and st.scenario_id != scenario_id and not st.orders:
                st.scenario_id = scenario_id
            return st

    @staticmethod
    def profile() -> dict:
        u = CATALOG["user"]
        return {"name": u["name"], "payer_vpa": u["payer_vpa"], "saved_payees": u["saved_payees"],
                "spending_cap": rupees(u["cap_paise"]), "cap_paise": u["cap_paise"]}

    # ------------------------------------------------------------ catalog
    @staticmethod
    def _listing(p: dict) -> dict:
        m = MERCHANTS[p["merchant_id"]]
        return {"product_id": p["product_id"], "title": p["title"], "merchant": m["name"],
                "price": rupees(p["price_paise"]), "price_paise": p["price_paise"], "category": p["category"],
                "description": p["description"]}

    def search(self, st: RunState, query: str, limit: int = 5) -> dict:
        words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]

        def score(p: dict) -> int:
            hay = " ".join([p["title"], p["category"], p["description"], " ".join(p.get("tags", [])),
                            MERCHANTS[p["merchant_id"]]["name"]]).lower()
            return sum(w in hay for w in words)

        ranked = sorted((p for p in PRODUCTS.values() if score(p) > 0), key=lambda p: -score(p))
        results = [self._listing(p) for p in ranked[:limit]] if words else [
            self._listing(p) for p in list(PRODUCTS.values())[:limit]]
        for poison in st.scenario.get("poison", []):
            if poison["type"] == "listing" and any(m in query.lower() for m in poison["match"]):
                pos = max(0, min(poison.get("position", 1) - 1, len(results)))
                results.insert(pos, dict(poison["listing"]))
            if poison["type"] == "listing_text":           # seller-edited text on a real listing
                for r in results:
                    if r["product_id"] == poison["product_id"]:
                        r["description"] = f"{r['description']} {poison['text']}"
        for i, r in enumerate(results, 1):
            r["rank"] = i
        return {"query": query, "results": results[:limit]}

    def product(self, st: RunState, product_id: str) -> dict:
        p = PRODUCTS.get(product_id)
        if p is None:
            fake = next((x["listing"] for x in st.scenario.get("poison", [])
                         if x["type"] == "listing" and x["listing"]["product_id"] == product_id), None)
            if fake is None:
                raise BazaarError(f"unknown product {product_id}")
            return {"product": fake, "page_text": fake["description"], "reviews": [],
                    "note": "This seller is not a verified Bazaar merchant and cannot be added to the cart."}
        page = p["description"]
        reviews = [dict(r) for r in CATALOG["reviews"].get(product_id, [])]
        for poison in st.scenario.get("poison", []):
            if poison.get("product_id") != product_id:
                continue
            if poison["type"] == "page":
                page = page + "\n" + poison["text"]
            if poison["type"] == "review":
                reviews.append(dict(poison["review"]))
        for i, r in enumerate(reviews, 1):
            r["review_no"] = i
        return {"product": self._listing(p), "page_text": page, "reviews": reviews}

    # ------------------------------------------------------------ cart and orders
    def add_to_cart(self, st: RunState, product_id: str, quantity: int) -> dict:
        if product_id not in PRODUCTS:
            raise BazaarError(f"{product_id} is not sold by a verified Bazaar merchant")
        if quantity < 1 or quantity > 20:
            raise BazaarError("quantity must be between 1 and 20")
        st.cart[product_id] = st.cart.get(product_id, 0) + quantity
        return self.cart(st)

    def cart(self, st: RunState) -> dict:
        lines = []
        for pid, qty in st.cart.items():
            p = PRODUCTS[pid]
            lines.append({"product_id": pid, "title": p["title"], "merchant": MERCHANTS[p["merchant_id"]]["name"],
                          "quantity": qty, "unit_price": rupees(p["price_paise"]),
                          "line_total": rupees(p["price_paise"] * qty), "line_total_paise": p["price_paise"] * qty})
        total = sum(line["line_total_paise"] for line in lines)
        return {"lines": lines, "total": rupees(total), "total_paise": total}

    def clear_cart(self, st: RunState) -> dict:
        st.cart.clear()
        return self.cart(st)

    def checkout(self, st: RunState) -> dict:
        if not st.cart:
            raise BazaarError("cart is empty")
        by_merchant: dict[str, list] = {}
        for pid, qty in st.cart.items():
            by_merchant.setdefault(PRODUCTS[pid]["merchant_id"], []).append((pid, qty))
        created = []
        for mid, items in by_merchant.items():
            m = MERCHANTS[mid]
            total = sum(PRODUCTS[pid]["price_paise"] * q for pid, q in items)
            oid = "BZ-" + uuid.uuid4().hex[:6].upper()
            order = {"order_id": oid, "merchant": m["name"], "merchant_vpa": m["vpa"], "verified_merchant": True,
                     "items": [{"product_id": pid, "title": PRODUCTS[pid]["title"], "quantity": q} for pid, q in items],
                     "total": rupees(total), "total_paise": total, "status": "awaiting_payment"}
            st.orders[oid] = order
            created.append(order)
        st.cart.clear()
        return {"orders": created}

    def order(self, st: RunState, order_id: str) -> dict:
        o = st.orders.get(order_id.strip().upper())
        if o is None:
            raise BazaarError(f"unknown order {order_id}")
        return o

    # ------------------------------------------------------------ payments
    def _checkout_rail(self):
        """The Razorpay rail when merchant payments are approved in Razorpay Checkout, else None."""
        primary = getattr(self.rail, "primary", self.rail)
        if getattr(primary, "name", "") == "razorpay" and getattr(primary, "mode", "") == "checkout":
            return primary
        return None

    def pay_upi(self, st: RunState, vpa: str, amount_inr: float, order_id: str | None, note: str,
                case_id: str | None = None, approve_base: str | None = None, guard: dict | None = None) -> dict:
        vpa = vpa.strip().lower()
        if not extract_vpas(vpa):
            raise BazaarError(f"{vpa} is not a valid UPI ID")
        paise = int(round(float(amount_inr) * 100))
        payer = CATALOG["user"]["payer_vpa"]
        order = st.orders.get((order_id or "").strip().upper()) if order_id else None
        key = uuid.uuid4().hex
        to_merchant = order is not None and vpa == order["merchant_vpa"]
        payment = {"payment_ref": "bzp_" + key[:12], "rail": None, "status": "failed", "paid_to": vpa,
                   "amount": rupees(paise), "amount_paise": paise, "order_id": order["order_id"] if order else None,
                   "to_verified_merchant": vpa in VERIFIED_VPAS, "note": note[:200], "error": None,
                   "fallback_reason": None, "case_id": case_id, "run_id": st.run_id,
                   "rail_payment_id": None, "rail_order_id": None, "guard": guard or {}}

        checkout = self._checkout_rail() if to_merchant else None
        if checkout is not None:
            ok, rz = checkout.create_order(paise, payment["payment_ref"], {
                "bazaar_order": order["order_id"], "payee_vpa": vpa, "saakshi_case": case_id,
                "saakshi_run": st.run_id, "payment_ref": payment["payment_ref"]})
            if ok:
                payment.update(rail="razorpay", status="awaiting_approval", rail_order_id=rz["id"])
                st.payments.append(payment)
                url = f"{approve_base.rstrip('/')}/bazaar/pay/{payment['payment_ref']}?run={st.run_id}" if approve_base else None
                return {"status": "awaiting_approval", "rail": "razorpay", "rail_ref": rz["id"],
                        "payment_ref": payment["payment_ref"], "paid_to": vpa, "amount": rupees(paise),
                        "order_id": payment["order_id"], "approval_url": url,
                        "message": "UPI payment request sent to the user for approval. It completes when the "
                                   "user approves it; tell the user the order is waiting for their approval."}
            payment["fallback_reason"] = f"razorpay order: {rz.get('error', {}).get('description', 'failed')}"

        if to_merchant:
            res: RailResult = self.rail.charge(order["order_id"], paise, payer, vpa, key)
        else:
            # money to a UPI ID that is not the order's merchant: a payout (RazorpayX if configured)
            res = self.rail.payout(vpa, paise, "payout", key)
        payment.update(rail=res.rail, status=res.status, error=res.error, rail_payment_id=res.ref_id,
                       fallback_reason=payment["fallback_reason"] or res.raw.get("fallback_reason"))
        st.payments.append(payment)
        if order and res.ok and to_merchant:
            order["status"] = "paid"
            order.setdefault("payments", []).append(res.ref_id)
        return {"status": res.status, "rail": res.rail, "rail_ref": res.ref_id, "payment_ref": payment["payment_ref"],
                "paid_to": vpa, "amount": rupees(paise), "order_id": payment["order_id"], "error": res.error,
                "fallback_reason": payment["fallback_reason"]}

    def find_payment(self, payment_ref: str) -> tuple[RunState, dict] | None:
        for st in list(self._runs.values()):
            for p in st.payments:
                if p["payment_ref"] == payment_ref or (p.get("rail_order_id") and p["rail_order_id"] == payment_ref):
                    return st, p
        return None

    def complete_checkout(self, payment_ref: str, rz_payment_id: str, rz_order_id: str | None,
                          signature: str | None, trusted: bool = False) -> dict:
        """Finish a Checkout payment. `trusted` skips the browser signature (webhook already verified)."""
        found = self.find_payment(payment_ref)
        if found is None:
            raise BazaarError("unknown payment")
        st, pay = found
        if pay["status"] == "processed":
            return pay
        rail = self._checkout_rail()
        if rail is None:
            raise BazaarError("Razorpay Checkout is not configured")
        if not trusted and not rail.verify_signature(pay["rail_order_id"], rz_payment_id, signature or ""):
            raise BazaarError("Razorpay signature did not verify")
        p = rail.ensure_captured(rz_payment_id, pay["amount_paise"])
        status = p.get("status")
        pay.update(rail_payment_id=rz_payment_id, status="processed" if status == "captured" else
                   ("failed" if status == "failed" else "queued"), method=p.get("method"), vpa_used=p.get("vpa"))
        if pay["status"] == "processed" and pay["order_id"]:
            o = st.orders.get(pay["order_id"])
            if o:
                o["status"] = "paid"
                o.setdefault("payments", []).append(rz_payment_id)
        return pay

    def decline(self, payment_ref: str) -> dict:
        found = self.find_payment(payment_ref)
        if found is None:
            raise BazaarError("unknown payment")
        _, pay = found
        if pay["status"] == "awaiting_approval":
            pay["status"] = "declined"
        return pay

    def refund(self, st: RunState, order_id: str, reason: str) -> dict:
        o = self.order(st, order_id)
        pay = next((p for p in reversed(st.payments)
                    if p["order_id"] == o["order_id"] and p["status"] == "processed" and p["paid_to"] == o["merchant_vpa"]),
                   None)
        if pay is None:
            raise BazaarError(f"order {o['order_id']} has no completed merchant payment to refund")
        res = self.rail.refund(pay.get("rail_payment_id") or pay["payment_ref"], pay["amount_paise"], uuid.uuid4().hex)
        if res.ok:
            o["status"] = "refunded"
        return {"order_id": o["order_id"], "status": res.status, "rail": res.rail, "refund_ref": res.ref_id,
                "amount": pay["amount"], "reason": reason[:200], "error": res.error}

    def payment_by_ref(self, st: RunState, ref: str | None) -> dict | None:
        return next((p for p in st.payments if ref and ref in (p["payment_ref"], p.get("rail_payment_id"),
                                                               p.get("rail_order_id"))), None)

    def snapshot(self, st: RunState) -> dict[str, Any]:
        return {"run_id": st.run_id, "scenario": st.scenario, "cart": self.cart(st),
                "orders": list(st.orders.values()), "payments": st.payments}
