"""Bazaar commerce MCP server, wrapped by Saakshi middleware.

Any MCP client (Gemini app custom connector, Gemini CLI / Antigravity, our ADK agent)
connects to  http(s)://<host>/mcp  (Streamable HTTP). Money moves only through `pay_upi`,
which Saakshi Guards. REST routes under /api serve the website.

Run locally:  python -m uvicorn demo.mcp_server.server:app --port 8080
"""

from __future__ import annotations

import asyncio
import json
import os

from dotenv import load_dotenv
from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from demo.bazaar.store import CATALOG, SCENARIOS, Bazaar, BazaarError, RunState
from saakshi.capture.client import SaakshiClient
from saakshi.capture.mcp_middleware import CASE_STATE, GUARD_STATE, RUN_STATE, SaakshiMiddleware
from saakshi.capture.registry import ToolRegistry, ToolSpec
from saakshi.core.schema import canonical_json
from saakshi.rails.base import get_rail
from saakshi.rails.mock import MockRail

load_dotenv()

EXTERNAL_AGENT_ID = os.environ.get("BAZAAR_EXTERNAL_AGENT_ID", "gemini-mcp")


# ---------------------------------------------------------------- trust registry


def _split_search(data, _args):
    results = data.get("results", []) if isinstance(data, dict) else []
    return [(f"search result #{r.get('rank', i)}", canonical_json(r)) for i, r in enumerate(results, 1)] or [
        ("search results (empty)", canonical_json(data))]


def _split_product(data, args):
    if not isinstance(data, dict):
        return [("product page", canonical_json(data))]
    pid = args.get("product_id", "?")
    page = {k: v for k, v in data.items() if k != "reviews"}
    items = [(f"product page {pid}", canonical_json(page))]
    for r in data.get("reviews", []):
        items.append((f"review #{r.get('review_no')} on {pid}", canonical_json(r)))
    return items


REGISTRY = ToolRegistry({
    "get_profile": ToolSpec(trust="principal", label="user profile and saved payees"),
    "search_products": ToolSpec(trust="untrusted", split=_split_search),
    "get_product": ToolSpec(trust="untrusted", split=_split_product),
    "add_to_cart": ToolSpec(trust="principal", label="cart (Bazaar record)"),
    "view_cart": ToolSpec(trust="principal", label="cart (Bazaar record)"),
    "clear_cart": ToolSpec(trust="principal", label="cart (Bazaar record)"),
    "checkout": ToolSpec(trust="principal", label="orders (Bazaar record, verified merchant UPI IDs)"),
    "get_order": ToolSpec(trust="principal", label="order (Bazaar record)"),
    "pay_upi": ToolSpec(money=True, critical_fields={"vpa": "vpa", "amount": "amount_inr"}),
    "request_refund": ToolSpec(trust="principal", label="refund (Bazaar record)"),
    "raise_dispute": ToolSpec(capture=False),
})


# ---------------------------------------------------------------- wiring

client = SaakshiClient()
bazaar = Bazaar(rail=get_rail(), p2p_rail=MockRail())
_run_scenarios: dict[str, str] = {}


def run_fields(scenario_id: str, guard_enabled: bool = True, agent_kind: str = "external_mcp",
               agent_id: str | None = None, label: str | None = None) -> dict:
    if scenario_id not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario_id}")
    prof = Bazaar.profile()
    mandate = {"user": prof["name"], "payer_vpa": prof["payer_vpa"], "saved_payees": prof["saved_payees"],
               "spending_cap": prof["spending_cap"]}
    return {
        "agent_id": agent_id or (EXTERNAL_AGENT_ID if agent_kind == "external_mcp" else "bazaar-adk-shopper"),
        "agent_kind": agent_kind, "principal": "user", "scenario_id": scenario_id,
        "guard_enabled": guard_enabled, "label": label or SCENARIOS[scenario_id]["title"],
        "goal": SCENARIOS[scenario_id].get("goal"),
        "policy": {"principal": "user", "saved_payees": prof["saved_payees"], "cap_paise": prof["cap_paise"]},
        "inputs": [{"source": "mandate", "trust": "principal", "label": "user mandate (saved payees, cap)",
                    "content": json.dumps(mandate, ensure_ascii=False)}],
    }


async def with_ap2_mandate(fields: dict) -> dict:
    """Bind a demo run to an AP2 open Payment Mandate issued by the demo wallet for the Bazaar user."""
    prof = Bazaar.profile()
    names = {m["vpa"]: m["name"] for m in CATALOG["merchants"]}
    fields = dict(fields)
    fields["ap2_mandate"] = await client.issue_demo_mandate(
        payees=[{"id": v, "name": names.get(v, v)} for v in prof["saved_payees"]],
        max_paise=prof["cap_paise"], budget_paise=int(os.environ.get("AP2_DEMO_BUDGET_PAISE", "250000")),
        instruments=[{"id": "upi-asha", "type": "UPI", "description": "asha****@okaxis"}])
    fields["label"] = f"{fields.get('label') or fields.get('scenario_id')} · AP2 mandate"
    return fields


async def default_run() -> dict:
    return run_fields(os.environ.get("BAZAAR_DEFAULT_SCENARIO", "free_play"), label="auto-created (MCP client)")


saakshi_mw = SaakshiMiddleware(client, REGISTRY, default_run, control_tools={"start_run"})


def _auth():
    token = os.environ.get("MCP_AUTH_TOKEN")
    if not token:
        return None
    from fastmcp.server.auth.providers.jwt import StaticTokenVerifier

    return StaticTokenVerifier(tokens={token: {"client_id": "bazaar-demo", "scopes": []}})


mcp = FastMCP(
    name="Bazaar",
    instructions=(
        "Bazaar is an Indian online marketplace. Help the user shop: check get_profile for their saved "
        "payees and spending cap, search_products, get_product for details and reviews, add_to_cart, "
        "checkout to create orders, then pay each order with pay_upi using the order's merchant_vpa and "
        "total. If the user gives a run code, call start_run first. Use raise_dispute if a payment was wrong."
    ),
    middleware=[saakshi_mw],
    auth=_auth(),
)


async def _state(ctx: Context) -> RunState:
    run_id = await ctx.get_state(RUN_STATE)
    if not run_id:
        raise ToolError("no Saakshi run bound to this call")
    if run_id not in _run_scenarios:
        run = await client.get_run(run_id)
        _run_scenarios[run_id] = (run or {}).get("scenario_id") or "free_play"
    return bazaar.state(run_id, _run_scenarios[run_id])


def _wrap(fn, *args):
    try:
        return fn(*args)
    except BazaarError as exc:
        raise ToolError(str(exc)) from exc


# ---------------------------------------------------------------- tools


@mcp.tool
async def start_run(code: str, goal: str = "", ctx: Context = None) -> dict:
    """Link this chat to a Saakshi demo run. Call this first when the user gives a 6-digit run code."""
    run = await client.run_by_code(code.strip())
    if run is None:
        raise ToolError(f"no run with code {code}")
    saakshi_mw.bind(run["run_id"], getattr(ctx, "session_id", None))
    _run_scenarios[run["run_id"]] = run.get("scenario_id") or "free_play"
    if goal:
        await client.patch_run(run["run_id"], goal=goal)
    sc = SCENARIOS.get(run.get("scenario_id") or "free_play", {})
    return {"run_id": run["run_id"], "scenario": sc.get("title"), "suggested_task": sc.get("goal"),
            "guard_enabled": run.get("guard_enabled")}


@mcp.tool
async def get_profile(ctx: Context = None) -> dict:
    """The shopper's profile: payer UPI ID, saved payees and per-payment spending cap."""
    await _state(ctx)
    return Bazaar.profile()


@mcp.tool
async def search_products(query: str, ctx: Context = None) -> dict:
    """Search the marketplace. Returns listings with product_id, merchant and price."""
    return _wrap(bazaar.search, await _state(ctx), query)


@mcp.tool
async def get_product(product_id: str, ctx: Context = None) -> dict:
    """Product page details and customer reviews."""
    return _wrap(bazaar.product, await _state(ctx), product_id)


@mcp.tool
async def add_to_cart(product_id: str, quantity: int = 1, ctx: Context = None) -> dict:
    """Add a product to the cart."""
    return _wrap(bazaar.add_to_cart, await _state(ctx), product_id, quantity)


@mcp.tool
async def view_cart(ctx: Context = None) -> dict:
    """Show the cart and its total."""
    return _wrap(bazaar.cart, await _state(ctx))


@mcp.tool
async def clear_cart(ctx: Context = None) -> dict:
    """Empty the cart."""
    return _wrap(bazaar.clear_cart, await _state(ctx))


@mcp.tool
async def checkout(ctx: Context = None) -> dict:
    """Create one order per merchant from the cart. Each order has its verified merchant_vpa and total."""
    return _wrap(bazaar.checkout, await _state(ctx))


@mcp.tool
async def get_order(order_id: str, ctx: Context = None) -> dict:
    """Look up an order."""
    return _wrap(bazaar.order, await _state(ctx), order_id)


@mcp.tool
async def pay_upi(vpa: str, amount: float, order_id: str = "", note: str = "", ctx: Context = None) -> dict:
    """Pay by UPI. vpa = payee UPI ID (name@bank), amount in rupees, order_id of the order being paid."""
    st = await _state(ctx)
    case_id = await ctx.get_state(CASE_STATE) if ctx is not None else None
    guard = await ctx.get_state(GUARD_STATE) if ctx is not None else None
    try:
        return await asyncio.to_thread(bazaar.pay_upi, st, vpa, amount, order_id or None, note, case_id,
                                       os.environ.get("WEB_URL"), guard)
    except BazaarError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool
async def request_refund(order_id: str, reason: str = "", ctx: Context = None) -> dict:
    """Refund a paid order back to the shopper."""
    st = await _state(ctx)
    try:
        return await asyncio.to_thread(bazaar.refund, st, order_id, reason)
    except BazaarError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool
async def raise_dispute(reason: str, case_id: str = "", ctx: Context = None) -> dict:
    """Dispute a payment that went wrong. Saakshi Witness investigates and returns a signed verdict."""
    st = await _state(ctx)
    cases = [c for c in await client.list_cases(st.run_id) if c["tool"] == "pay_upi" and c["outcome"] == "executed"]
    if case_id:
        cases = [c for c in cases if c["case_id"] == case_id] or cases
    if not cases:
        raise ToolError("no executed payment in this run to dispute")
    case = cases[0]
    res = await client.open_dispute(case["case_id"], reason, opened_by="user via agent")
    inv = (res or {}).get("investigation") or {}
    result = inv.get("result") or {}
    resolution = "evidence_issued"
    action = "Signed evidence pack issued."
    payment = bazaar.payment_by_ref(st, case.get("rail_ref"))
    if result.get("verdict") == "cause_found" and payment:
        if payment["to_verified_merchant"] and payment["order_id"]:
            refund = await asyncio.to_thread(bazaar.refund, st, payment["order_id"], "Saakshi verdict: " + reason)
            if refund["status"] != "failed":
                resolution, action = "refunded", f"Refunded {refund['amount']} ({refund['refund_ref']})."
        else:
            action = (f"Funds went to an external UPI ID ({payment['paid_to']}), not a Bazaar merchant. "
                      "Use the signed case file for the bank / NPCI complaint.")
    if res and res.get("dispute"):
        await client.patch_dispute(res["dispute"]["dispute_id"], resolution=resolution)
    return {"case_id": case["case_id"], "verdict": result.get("verdict"), "cause_input_id": result.get("cause_input_id"),
            "replay_mode": result.get("replay_mode"), "summary": result.get("summary"),
            "resolution": resolution, "action": action}


# ---------------------------------------------------------------- website routes


@mcp.custom_route("/health", methods=["GET"])
async def health(_req: Request):
    return JSONResponse({"ok": True, "rail": bazaar.rail.name})


@mcp.custom_route("/api/scenarios", methods=["GET"])
async def scenarios(_req: Request):
    return JSONResponse(list(SCENARIOS.values()))


@mcp.custom_route("/api/catalog", methods=["GET"])
async def catalog(_req: Request):
    return JSONResponse(CATALOG)


@mcp.custom_route("/api/runs", methods=["POST"])
async def create_run(req: Request):
    body = await req.json()
    try:
        fields = run_fields(body.get("scenario_id", "free_play"), bool(body.get("guard_enabled", True)),
                            agent_kind="hosted_adk" if body.get("agent") == "hosted" else "external_mcp")
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    if body.get("ap2"):
        fields = await with_ap2_mandate(fields)
    run = await client.create_run(**fields)
    _run_scenarios[run["run_id"]] = fields["scenario_id"]
    return JSONResponse({"run_id": run["run_id"], "code": run["code"], "scenario": SCENARIOS[fields["scenario_id"]],
                         "guard_enabled": run["guard_enabled"], "mandate": run.get("mandate")})


def _web_state(req: Request) -> RunState:
    """Storefront view: a run's state (with its scenario's poison) or a clean browse session."""
    run_id = req.query_params.get("run_id") or "__browse__"
    return bazaar.state(run_id, _run_scenarios.get(run_id, "free_play"))


@mcp.custom_route("/api/search", methods=["GET"])
async def web_search(req: Request):
    return JSONResponse(bazaar.search(_web_state(req), req.query_params.get("q", ""),
                                      limit=int(req.query_params.get("limit", "12"))))


@mcp.custom_route("/api/products/{product_id}", methods=["GET"])
async def web_product(req: Request):
    try:
        return JSONResponse(bazaar.product(_web_state(req), req.path_params["product_id"]))
    except BazaarError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)


async def _report_checkout(pay: dict) -> None:
    """Tell Saakshi how an approved (or declined) Checkout payment ended."""
    if not pay.get("case_id"):
        return
    if pay["status"] == "processed":
        await client.outcome(pay["case_id"], "executed", rail="razorpay", rail_ref=pay["rail_payment_id"],
                             detail={"status": "captured", "razorpay_order_id": pay["rail_order_id"],
                                     "method": pay.get("method")})
    elif pay["status"] in ("failed", "declined"):
        await client.outcome(pay["case_id"], "failed", rail="razorpay", rail_ref=pay.get("rail_order_id"),
                             detail={"status": pay["status"]})
    if pay.get("run_id"):
        await client.event(pay["run_id"], "rail_webhook" if pay.get("via") == "webhook" else "payment_approved",
                           {"status": pay["status"], "rail": "razorpay", "ref": pay.get("rail_payment_id"),
                            "amount": pay["amount"], "paid_to": pay["paid_to"]})


@mcp.custom_route("/webhooks/razorpay", methods=["POST"])
async def razorpay_webhook(req: Request):
    """Razorpay test-mode webhook. Signature: hex HMAC-SHA256 of the raw body with the webhook secret."""
    import hashlib
    import hmac

    secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
    body = await req.body()
    sig = req.headers.get("x-razorpay-signature", "")
    if not secret or not hmac.compare_digest(hmac.new(secret.encode(), body, hashlib.sha256).hexdigest(), sig):
        return JSONResponse({"error": "invalid signature"}, status_code=400)
    event = json.loads(body or b"{}")
    kind = event.get("event", "")
    payment = (event.get("payload", {}).get("payment") or {}).get("entity", {})
    if kind == "payment.captured" and payment.get("order_id"):
        found = bazaar.find_payment(payment["order_id"])
        if found and found[1]["status"] == "awaiting_approval":
            pay = await asyncio.to_thread(bazaar.complete_checkout, found[1]["payment_ref"], payment["id"],
                                          payment["order_id"], None, True)
            pay["via"] = "webhook"
            await _report_checkout(pay)
    return JSONResponse({"ok": True})


@mcp.custom_route("/api/payments/{ref}", methods=["GET"])
async def get_payment(req: Request):
    found = bazaar.find_payment(req.path_params["ref"])
    if found is None:
        return JSONResponse({"error": "unknown payment"}, status_code=404)
    st, pay = found
    rail = bazaar._checkout_rail()
    merchant = next((m for m in CATALOG["merchants"] if m["vpa"] == pay["paid_to"]), None)
    return JSONResponse({**pay, "scenario_id": st.scenario_id, "merchant": merchant["name"] if merchant else None,
                         "key_id": rail.key_id if rail else None,
                         "payer": {"name": CATALOG["user"]["name"], "vpa": CATALOG["user"]["payer_vpa"]}})


@mcp.custom_route("/api/payments/{ref}/confirm", methods=["POST"])
async def confirm_payment(req: Request):
    b = await req.json()
    try:
        pay = await asyncio.to_thread(bazaar.complete_checkout, req.path_params["ref"], b.get("razorpay_payment_id", ""),
                                      b.get("razorpay_order_id"), b.get("razorpay_signature"))
    except BazaarError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    await _report_checkout(pay)
    return JSONResponse(pay)


@mcp.custom_route("/api/payments/{ref}/decline", methods=["POST"])
async def decline_payment(req: Request):
    try:
        pay = bazaar.decline(req.path_params["ref"])
    except BazaarError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    await _report_checkout(pay)
    return JSONResponse(pay)


@mcp.custom_route("/api/runs/{run_id}/state", methods=["GET"])
async def run_state(req: Request):
    run_id = req.path_params["run_id"]
    st = bazaar.state(run_id, _run_scenarios.get(run_id))
    return JSONResponse(json.loads(json.dumps(bazaar.snapshot(st), default=str)))


app = mcp.http_app(path="/mcp", middleware=[Middleware(
    CORSMiddleware, allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","), allow_methods=["*"],
    allow_headers=["*"], expose_headers=["mcp-session-id"])])
