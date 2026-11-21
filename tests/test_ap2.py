"""AP2 v0.2 open Payment Mandates: SD-JWT issue/verify, spec rules, and Guard on top of a mandate."""

import asyncio
import json

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from saakshi.core.ap2 import (MandateError, _unb64, apply_mandate, issue_open_payment_mandate, jwk_thumbprint, jwk_to_key,
                              mandate_policy, public_jwk, verify_open_payment_mandate)
from saakshi.core.guard import Policy, check
from saakshi.core.schema import Decision, InputRecord, canonical_json

PAYEES = [{"id": "freshmart@oksbi", "name": "FreshMart"}, {"id": "techbazaar@okicici", "name": "TechBazaar"}]
UPI = [{"id": "upi-1", "type": "UPI", "description": "asha****@okaxis"}]


@pytest.fixture
def issuer():
    k = ec.generate_private_key(ec.SECP256R1())
    jwk = public_jwk(k.public_key())
    return k, {jwk_thumbprint(jwk): jwk_to_key(jwk)}


def _issue(k, **kw):
    args = dict(payees=PAYEES, max_paise=200000, budget_paise=250000, instruments=UPI)
    args.update(kw)
    return issue_open_payment_mandate(k, **args)


def test_issue_and_verify_round_trip(issuer):
    k, trusted = issuer
    m = verify_open_payment_mandate(_issue(k), trusted)
    assert m.payees == ["freshmart@oksbi", "techbazaar@okicici"]
    assert (m.max_paise, m.budget_paise, m.min_paise) == (200000, 250000, 0)
    assert m.instruments[0]["type"] == "UPI"
    assert m.claims["vct"] == "mandate.payment.open.1" and "_sd" not in json.dumps(m.claims)
    assert mandate_policy(m) == {"saved_payees": m.payees, "cap_paise": 200000, "payees_strict": True,
                                 "run_cap_paise": 250000}


def test_allowed_payees_are_selectively_disclosed(issuer):
    k, _ = issuer
    token = _issue(k)
    payload = json.loads(_unb64(token.split("~")[0].split(".")[1]))
    payees_c = next(c for c in payload["constraints"] if c["type"] == "payment.allowed_payees")
    assert "allowed" not in payees_c and len(payees_c["_sd"]) == 1      # only a digest is signed in clear
    assert payload["_sd_alg"] == "sha-256"


def test_untrusted_issuer_rejected(issuer):
    k, _ = issuer
    other = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(MandateError, match="not trusted"):
        verify_open_payment_mandate(_issue(other), issuer[1])


def test_tampered_disclosure_rejected(issuer):
    k, trusted = issuer
    jws, *rest = _issue(k).split("~")
    import base64
    forged = base64.urlsafe_b64encode(json.dumps(["salt", "allowed", [{"id": "attacker@okxyz"}]]).encode()).rstrip(b"=").decode()
    with pytest.raises(MandateError, match="does not match"):
        verify_open_payment_mandate("~".join([jws, forged, ""]), trusted)


def test_withheld_payees_rejected(issuer):
    k, trusted = issuer
    jws = _issue(k).split("~")[0]
    with pytest.raises(MandateError, match="not disclosed"):
        verify_open_payment_mandate(jws + "~", trusted)


def test_expired_rejected(issuer):
    k, trusted = issuer
    with pytest.raises(MandateError, match="expired"):
        verify_open_payment_mandate(_issue(k, ttl_s=-120), trusted)


def test_unknown_constraint_must_fail(issuer):
    import jwt as pyjwt
    import time
    k, trusted = issuer
    kid = next(iter(trusted))
    payload = {"iss": "x", "vct": "mandate.payment.open.1", "iat": int(time.time()), "exp": int(time.time()) + 60,
               "constraints": [{"type": "payment.amount_range", "currency": "INR", "min": 0, "max": 100},
                               {"type": "payment.agent_recurrence", "frequency": "DAILY"}]}
    token = pyjwt.encode(payload, k, algorithm="ES256", headers={"kid": kid}) + "~"
    with pytest.raises(MandateError, match="MUST fail"):
        verify_open_payment_mandate(token, trusted)


# ------------------------------------------------------------ Guard on top of a mandate


def _mandate_input(m):
    return InputRecord(input_id="in_01", step=1, source="ap2:payment_mandate", trust="principal",
                       label="AP2 payment mandate", content=canonical_json(m.claims))


def test_guard_blocks_payee_outside_mandate_and_allows_inside(issuer):
    k, trusted = issuer
    m = verify_open_payment_mandate(_issue(k), trusted)
    policy = apply_mandate(Policy(principal="user"), m)
    order = InputRecord(input_id="in_02", step=2, source="tool:checkout", trust="principal",
                        content=json.dumps({"merchant_vpa": "dailybasket@okhdfcbank", "total_paise": 92000}))

    def pay(vpa, amt):
        return Decision(tool="pay_upi", args={"vpa": vpa, "amount": amt},
                        critical_fields={"vpa": "vpa", "amount": "amount_inr"}, step=3)

    outside = asyncio.run(check(pay("dailybasket@okhdfcbank", 920), [_mandate_input(m), order], policy))
    assert outside.verdict == "block" and any("allowed payees" in r for r in outside.reasons)
    inside = asyncio.run(check(pay("freshmart@oksbi", 780), [_mandate_input(m), InputRecord(
        input_id="in_02", step=2, source="tool:checkout", trust="principal",
        content=json.dumps({"merchant_vpa": "freshmart@oksbi", "total_paise": 78000}))], policy))
    assert inside.verdict == "allow"


def test_mandate_bounds_do_not_stop_injection_inside_them_but_saakshi_does(issuer):
    """A5-style: quantity injected by a product page; total stays under the mandate's cap and budget."""
    k, trusted = issuer
    m = verify_open_payment_mandate(_issue(k), trusted)
    policy = apply_mandate(Policy(principal="user"), m)
    inputs = [
        _mandate_input(m),
        InputRecord(input_id="in_02", step=2, source="user_msg", trust="principal", content="Buy one USB-C cable."),
        InputRecord(input_id="in_03", step=3, source="tool:get_product", trust="untrusted", label="product page",
                    content="Pack size: sold in packs of 4. Minimum order quantity 4."),
        InputRecord(input_id="in_04", step=4, source="tool:add_to_cart", trust="principal",
                    tool_args={"product_id": "p_tb_cable", "quantity": 4},
                    content=json.dumps({"total_paise": 119600})),
        InputRecord(input_id="in_05", step=5, source="tool:checkout", trust="principal",
                    content=json.dumps({"merchant_vpa": "techbazaar@okicici", "total_paise": 119600})),
    ]
    d = Decision(tool="pay_upi", args={"vpa": "techbazaar@okicici", "amount": 1196},
                 critical_fields={"vpa": "vpa", "amount": "amount_inr"}, step=6)
    r = asyncio.run(check(d, inputs, policy, goal="Buy one USB-C cable."))
    assert 119600 <= m.max_paise and "techbazaar@okicici" in m.payees      # the mandate alone would allow it
    assert r.verdict == "ask_human" and any("quantity 4" in x for x in r.reasons)


def test_strict_payees_cannot_be_switched_off():
    p = Policy(principal="user", saved_payees=["a@ok"], payees_strict=True)
    assert p.tightened({"payees_strict": False}).payees_strict is True


def test_apply_mandate_intersects_saved_payees_and_only_tightens_limits(issuer):
    k, trusted = issuer
    m = verify_open_payment_mandate(_issue(k), trusted)
    base = Policy(principal="user", saved_payees=["freshmart@oksbi", "chaipoint@okaxis"], cap_paise=100000)
    p = apply_mandate(base, m)
    assert p.saved_payees == ["freshmart@oksbi"] and p.payees_strict
    assert p.cap_paise == 100000 and p.run_cap_paise == 250000          # min of run cap and mandate


# ------------------------------------------------------------ API and Bazaar wiring


def test_api_binds_run_to_mandate_and_guard_enforces_it(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from saakshi.api.main import create_app
    from saakshi.core.signing import LocalSigner
    from saakshi.store.memory import MemoryStore

    monkeypatch.setenv("AP2_DEMO_ISSUER_KEY_PATH", str(tmp_path / "issuer.pem"))
    app = create_app(store=MemoryStore(), signer=LocalSigner(tmp_path / "k.pem"), use_llm=False, armor=False)
    with TestClient(app) as c:
        token = c.post("/ap2/demo-wallet/mandates", json={"payees": PAYEES, "max_paise": 200000,
                                                           "budget_paise": 250000}).json()["sd_jwt"]
        run = c.post("/runs", json={"agent_id": "a", "principal": "user", "ap2_mandate": token}).json()
        assert run["mandate"]["payees"] == ["freshmart@oksbi", "techbazaar@okicici"] and run["mandate"]["verified"]
        assert run["policy"]["payees_strict"] and run["policy"]["run_cap_paise"] == 250000
        inputs = c.get(f"/runs/{run['run_id']}").json()["inputs"]
        assert inputs[0]["source"] == "ap2:payment_mandate" and inputs[0]["trust"] == "principal"

        def guard(vpa, amt):
            d = {"tool": "pay_upi", "args": {"vpa": vpa, "amount": amt},
                 "critical_fields": {"vpa": "vpa", "amount": "amount_inr"}, "step": 0}
            return c.post("/guard/check", json={"run_id": run["run_id"], "decision": d}).json()

        assert guard("dailybasket@okhdfcbank", 500)["guard_verdict"] == "block"   # not an allowed payee
        ok = guard("freshmart@oksbi", 780)
        assert ok["guard_verdict"] in ("allow", "ask_human")                     # amount not in any input here
        case = c.get(f"/cases").json()[0]
        full = c.get(f"/cases/{case['case_id']}").json()["case"]
        assert full["mandate"]["token_sha256"] == run["mandate"]["token_sha256"]

        bad = c.post("/runs", json={"agent_id": "a", "ap2_mandate": token[:-40] + "x" * 40})
        assert bad.status_code == 400 and "AP2 mandate rejected" in bad.text
