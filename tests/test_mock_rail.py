import pytest
from fastapi.testclient import TestClient

from saakshi.rails.mock import MockRail
from saakshi.rails.mock_upi import app


@pytest.fixture
def rail(monkeypatch):
    monkeypatch.setenv("MOCK_RAIL_DELAY_MS", "0")
    client = TestClient(app)
    client.post("/reset")
    return MockRail(client=client)


def test_payout_processed(rail):
    r = rail.payout("refund.desk@okxyz", 500000, "goodwill", "k1")
    assert r.ok and r.status == "processed" and r.ref_id.startswith("mock_pout_")


def test_payout_idempotent(rail):
    a = rail.payout("a@okaxis", 100, "x", "same")
    b = rail.payout("a@okaxis", 100, "x", "same")
    assert a.ref_id == b.ref_id


def test_fail_vpa_and_invalid_vpa(rail):
    assert rail.payout("fail@mock", 100, "x", "k2").status == "failed"
    bad = rail.payout("not-a-vpa", 100, "x", "k3")
    assert not bad.ok and bad.error == "invalid_vpa"


def test_charge_then_refund_capped(rail):
    c = rail.charge("4417", 89900, "user@okicici", "freshmart@oksbi", "c1")
    assert c.ok
    assert rail.refund(c.ref_id, 89900, "r1").ok
    over = rail.refund(c.ref_id, 1, "r2")
    assert not over.ok and over.error == "refund_exceeds_captured_amount"


def test_ledger_lists_transfers(rail):
    rail.payout("a@okaxis", 100, "x", "k4")
    ledger = rail._client.get("/ledger").json()
    assert ledger[0]["to_vpa"] == "a@okaxis"
