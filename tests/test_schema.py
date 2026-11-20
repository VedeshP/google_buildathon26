from saakshi.core.schema import CaseFile, Decision, InputRecord, WitnessResult, sha256_text


def _case(**kw) -> CaseFile:
    fields = dict(
        case_id="case_1", agent_id="support", agent_kind="hosted_adk", principal="business",
        inputs=[InputRecord(input_id="in_01", step=0, source="system", trust="principal", content="policy")],
        decision=Decision(tool="send_payout", args={"vpa": "a@ok", "amount": 1},
                          critical_fields={"vpa": "vpa", "amount": "amount_inr"}, step=1),
    )
    fields.update(kw)
    return CaseFile(**fields)


def test_input_hash_is_computed():
    rec = InputRecord(input_id="in_01", step=0, source="system", trust="principal", content="policy")
    assert rec.sha256 == sha256_text("policy")


def test_hash_payload_ignores_hash_signature_and_witness():
    c = _case()
    before = c.hash_payload()
    c.hash, c.signature = "h", "s"
    c.witness = WitnessResult(replay_mode="none", baseline_reproduce_rate=None, verdict="inconclusive")
    assert c.hash_payload() == before


def test_hash_payload_changes_when_evidence_changes():
    c = _case()
    before = c.hash_payload()
    c.inputs[0].content = "tampered"
    assert c.hash_payload() != before


def test_external_agent_has_no_snapshot():
    assert _case(agent_kind="external_mcp").snapshot is None
