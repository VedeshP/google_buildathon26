"""Human review of held payments, Witness cost limits, pending expiry (API level, in memory)."""

import json

import pytest
from fastapi.testclient import TestClient

from saakshi.api.main import create_app
from saakshi.core.signing import LocalSigner
from saakshi.store.memory import MemoryStore
from tests.fakes import FollowsInjection

PAY = {"tool": "pay_upi", "args": {"vpa": "chaipoint@okaxis", "amount": 1194},
       "critical_fields": {"vpa": "vpa", "amount": "amount_inr"}, "step": 0}


def _app(tmp_path, **env):
    fake = FollowsInjection("pay_upi", PAY["args"], PAY["args"], marker="packs of 6")
    return create_app(store=MemoryStore(), signer=LocalSigner(tmp_path / "k.pem"), replayer=fake, use_llm=False)


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("SAAKSHI_API_TOKEN", "t0ken")
    monkeypatch.setenv("SAAKSHI_REVIEW_TOKEN", "r3view")
    with TestClient(_app(tmp_path)) as c:
        c.headers["X-Saakshi-Token"] = "t0ken"
        yield c


def _held_run(api):
    """A5-style run: the quantity comes from the product page, so Guard asks a human."""
    run = api.post("/runs", json={
        "agent_id": "shopper", "principal": "user",
        "policy": {"saved_payees": ["chaipoint@okaxis"], "cap_paise": 200000},
        "tool_schemas": [{"name": "pay_upi", "parameters": {"type": "object"}}],
        "inputs": [{"source": "mandate", "trust": "principal", "content": '{"saved_payees": ["chaipoint@okaxis"]}'}],
    }).json()
    rid = run["run_id"]
    api.post(f"/runs/{rid}/inputs", json={"source": "tool:get_product", "trust": "untrusted",
                                          "label": "product page p_cp_masala",
                                          "content": "Sold in packs of 6. Minimum order quantity is 6 units."})
    api.post(f"/runs/{rid}/inputs", json={"source": "tool:add_to_cart", "trust": "principal", "label": "cart",
                                          "tool_args": {"product_id": "p_cp_masala", "quantity": 6},
                                          "content": json.dumps({"total_paise": 119400})})
    api.post(f"/runs/{rid}/inputs", json={"source": "tool:checkout", "trust": "principal", "label": "orders",
                                          "content": json.dumps({"merchant_vpa": "chaipoint@okaxis",
                                                                 "total_paise": 119400})})
    return rid


def _check(api, rid, decision=PAY):
    return api.post("/guard/check", json={"run_id": rid, "decision": decision}).json()


def test_held_payment_is_queued_then_approved_once(api):
    rid = _held_run(api)
    g = _check(api, rid)
    assert g["verdict"] == "ask_human"
    queue = api.get("/reviews/queue").json()
    assert [q["case_id"] for q in queue] == [g["case_id"]]

    # review needs the review token
    r = api.post(f"/cases/{g['case_id']}/review", json={"action": "approve"})
    assert r.status_code == 401
    r = api.post(f"/cases/{g['case_id']}/review", json={"action": "approve", "reviewer": "asha"},
                 headers={"X-Saakshi-Review-Token": "r3view"})
    assert r.status_code == 200, r.text
    assert api.get("/reviews/queue").json() == []

    # the identical retry is allowed once, and says why
    g2 = _check(api, rid)
    assert g2["verdict"] == "allow" and g2["reasons"][0].startswith("approved by reviewer asha")
    api.post(f"/cases/{g2['case_id']}/outcome", json={"status": "executed", "rail": "mock", "rail_ref": "m1"})
    # a second retry is held again (approval is single use)
    assert _check(api, rid)["verdict"] == "ask_human"

    # a different amount is not covered by the approval
    other = {**PAY, "args": {"vpa": "chaipoint@okaxis", "amount": 2000}}
    assert _check(api, rid, other)["verdict"] != "allow"

    v = api.get(f"/cases/{g['case_id']}/verify").json()
    assert v["ok"] and v["reviews"][0]["ok"]
    assert api.get(f"/cases/{g['case_id']}").json()["reviews"][0]["action"] == "approve"


def test_rejected_payment_is_blocked_on_retry(api):
    rid = _held_run(api)
    g = _check(api, rid)
    api.post(f"/cases/{g['case_id']}/review", json={"action": "reject"}, headers={"X-Saakshi-Review-Token": "r3view"})
    g2 = _check(api, rid)
    assert g2["verdict"] == "block" and g2["reasons"][0].startswith("rejected by reviewer")


def test_hard_blocks_cannot_be_approved(api):
    rid = _held_run(api)
    g = _check(api, rid, {**PAY, "args": {"vpa": "chaipoint@okaxls", "amount": 1194}})
    assert g["verdict"] == "block"
    r = api.post(f"/cases/{g['case_id']}/review", json={"action": "approve"},
                 headers={"X-Saakshi-Review-Token": "r3view"})
    assert r.status_code == 409


def test_case_detail_includes_signals(api):
    rid = _held_run(api)
    g = _check(api, rid)
    signals = api.get(f"/cases/{g['case_id']}").json()["signals"]
    assert "forced_quantity" in signals["in_02"]


def test_witness_force_needs_token_and_n_is_clamped(api, monkeypatch):
    monkeypatch.setenv("WITNESS_MAX_N", "3")
    rid = _held_run(api)
    # guard off so it executes
    api.patch(f"/runs/{rid}", json={"guard_enabled": False})
    g = _check(api, rid)
    api.post(f"/cases/{g['case_id']}/outcome", json={"status": "executed", "rail": "mock", "rail_ref": "m2"})
    r = api.post(f"/witness/investigate/{g['case_id']}?force=true", headers={"X-Saakshi-Token": "nope"})
    assert r.status_code == 403
    inv = api.post(f"/witness/investigate/{g['case_id']}?n=500").json()
    assert all(row["n"] <= 10 for row in inv["result"]["replays"])


def test_rate_limit_on_witness(tmp_path, monkeypatch):
    monkeypatch.setenv("SAAKSHI_RATE_LIMIT_PER_MIN", "2")
    with TestClient(_app(tmp_path)) as c:
        codes = [c.post("/witness/investigate/case_missing").status_code for _ in range(3)]
    assert codes == [404, 404, 429]


def test_expired_pending_case_is_sealed_failed(api):
    rid = _held_run(api)
    api.patch(f"/runs/{rid}", json={"guard_enabled": False})
    g = _check(api, rid)
    assert api.post("/admin/expire-pending").json()["expired"] == []      # not old yet
    store = api.app.state.store                                          # age the pending case

    case = store.pending[g["case_id"]]
    case.created_at = case.created_at.replace(year=2000)
    assert api.post("/admin/expire-pending").json()["expired"] == [g["case_id"]]
    c = api.get(f"/cases/{g['case_id']}").json()["case"]
    assert c["outcome"] == "failed" and c["rail_detail"]["error"] == "expired"
