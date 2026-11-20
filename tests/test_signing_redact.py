from saakshi.core.redact import redact
from saakshi.core.schema import CaseFile, Decision, InputRecord
from saakshi.core.signing import GENESIS, LocalSigner, seal, verify_chain


def _case(i):
    return CaseFile(case_id=f"c{i}", agent_id="a", agent_kind="hosted_adk", principal="user",
                    inputs=[InputRecord(input_id="in_01", step=1, source="mandate", trust="principal", content=f"x{i}")],
                    decision=Decision(tool="pay_upi", args={"vpa": "a@ok", "amount": i},
                                      critical_fields={"vpa": "vpa"}, step=1))


def test_chain_seals_and_verifies(tmp_path):
    signer = LocalSigner(tmp_path / "k.pem")
    prev, chain = GENESIS, []
    for i in range(3):
        c = seal(_case(i), prev, signer)
        chain.append(c)
        prev = c.hash
    assert verify_chain(chain, signer)["ok"]


def test_tampering_breaks_the_chain(tmp_path):
    signer = LocalSigner(tmp_path / "k.pem")
    prev, chain = GENESIS, []
    for i in range(3):
        c = seal(_case(i), prev, signer)
        chain.append(c)
        prev = c.hash
    chain[1].decision.args["amount"] = 999
    report = verify_chain(chain, signer)
    assert not report["ok"] and report["first_bad_case"] == "c1"


def test_signer_persists_key(tmp_path):
    a = LocalSigner(tmp_path / "k.pem")
    b = LocalSigner(tmp_path / "k.pem")
    assert a.key_id == b.key_id
    assert b.verify(b"hello", a.sign(b"hello"))


def test_redact_keeps_vpas_and_amounts():
    text = "Call me on +91 98765 43210 or mail rahul@gmail.com. Pay ₹5,000 to 9876543210@ybl, card 4111 1111 1111 1111."
    out = redact(text)
    assert "[phone]" in out and "[email]" in out and "[card]" in out
    assert "9876543210@ybl" in out and "₹5,000" in out
