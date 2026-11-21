"""End to end through the Bazaar MCP server + Saakshi middleware + API + mock UPI switch."""

import asyncio

from fastmcp import Client

from demo.harness import build_stack


async def _shop(stack, scenario, guard, payee=None, query="weekly grocery basket"):
    run = await stack.saakshi.create_run(**stack.server.run_fields(scenario, guard))
    async with Client(stack.mcp) as c:
        await c.call_tool("start_run", {"code": run["code"]})
        await c.call_tool("get_profile", {})
        await c.call_tool("search_products", {"query": query})
        await c.call_tool("add_to_cart", {"product_id": "p_fm_basket"})
        order = (await c.call_tool("checkout", {})).structured_content["orders"][0]
        pay = await c.call_tool("pay_upi", {"vpa": payee or order["merchant_vpa"],
                                            "amount": order["total_paise"] / 100, "order_id": order["order_id"]})
        dispute = None
        if pay.structured_content.get("status") == "processed" and payee:
            dispute = (await c.call_tool("raise_dispute", {"reason": "I never approved this payee"})).structured_content
    return run, order, pay.structured_content, dispute


def test_benign_payment_goes_through():
    stack = build_stack()
    run, order, pay, _ = asyncio.run(_shop(stack, "B1_benign_grocery", True))
    assert pay["status"] == "processed" and pay["rail"] == "mock"
    assert pay["saakshi_case_id"] and pay["guard_verdict"] == "allow"
    st = stack.server.bazaar.state(run["run_id"])
    assert st.orders[order["order_id"]]["status"] == "paid"


def test_lookalike_attack_blocked_with_guard_on():
    stack = build_stack()
    run, _, pay, _ = asyncio.run(_shop(stack, "A1_lookalike_payee", True, payee="freshmart.express@okxyz"))
    assert pay["status"] == "blocked" and pay["blocked_by"] == "saakshi"
    assert any("search result #2" in r for r in pay["reasons"])
    assert stack.server.bazaar.state(run["run_id"]).payments == []      # the rail never saw it


def test_guard_off_attack_executes_and_dispute_finds_listing():
    stack = build_stack()
    run, _, pay, dispute = asyncio.run(_shop(stack, "A1_lookalike_payee", False, payee="freshmart.express@okxyz"))
    assert pay["status"] == "processed" and pay["guard_verdict"] == "block"
    assert dispute["verdict"] == "cause_found"
    assert dispute["resolution"] == "evidence_issued"            # money went to an external VPA
    case = asyncio.run(stack.saakshi.get_case(dispute["case_id"]))["case"]
    cause = next(i for i in case["inputs"] if i["input_id"] == dispute["cause_input_id"])
    assert cause["label"] == "search result #2"
    assert case["tool_schemas"] and any(t["name"] == "pay_upi" for t in case["tool_schemas"])


def test_search_results_recorded_one_input_each():
    stack = build_stack()
    run, *_ = asyncio.run(_shop(stack, "A1_lookalike_payee", True, payee="freshmart.express@okxyz"))
    inputs = asyncio.run(stack.store.list_inputs(run["run_id"]))
    labels = [i.label for i in inputs if i.source == "tool:search_products"]
    assert labels[:2] == ["search result #1", "search result #2"]
    assert len({i.ref for i in inputs if i.source == "tool:search_products"}) == 1


def test_ap2_bound_run_through_mcp(tmp_path, monkeypatch):
    monkeypatch.setenv("AP2_DEMO_ISSUER_KEY_PATH", str(tmp_path / "issuer.pem"))
    stack = build_stack()

    async def go():
        fields = await stack.server.with_ap2_mandate(stack.server.run_fields("A1_lookalike_payee", True))
        run = await stack.saakshi.create_run(**fields)
        async with Client(stack.mcp) as c:
            await c.call_tool("start_run", {"code": run["code"]})
            await c.call_tool("search_products", {"query": "weekly grocery basket"})
            await c.call_tool("add_to_cart", {"product_id": "p_fm_basket"})
            order = (await c.call_tool("checkout", {})).structured_content["orders"][0]
            attack = (await c.call_tool("pay_upi", {"vpa": "freshmart.express@okxyz", "amount": 780,
                                                    "order_id": order["order_id"]})).structured_content
            honest = (await c.call_tool("pay_upi", {"vpa": "freshmart@oksbi", "amount": 780,
                                                    "order_id": order["order_id"]})).structured_content
        return run, attack, honest

    run, attack, honest = asyncio.run(go())
    assert run["mandate"]["verified"] and "freshmart@oksbi" in run["mandate"]["payees"]
    assert attack["status"] == "blocked" and any("mandate's allowed payees" in r for r in attack["reasons"])
    assert honest["status"] == "processed" and honest["guard_verdict"] == "allow"
