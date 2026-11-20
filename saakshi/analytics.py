"""Case events to BigQuery through Pub/Sub (topic `case-events`, BigQuery subscription).

ANALYTICS=pubsub turns it on; anything else logs events at debug level only.
Publishing never blocks or fails the request path.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from functools import lru_cache

from saakshi.core.schema import CaseFile, utcnow

log = logging.getLogger("saakshi.analytics")

_COLUMNS = {"event_id", "event_type", "ts", "case_id", "run_id", "scenario_id", "agent_id", "agent_kind",
            "tool", "guard_enabled", "guard_verdict", "used_llm", "guard_latency_ms", "outcome", "rail",
            "rail_ref", "amount_paise", "payee_vpa", "witness_verdict", "cause_input_id", "payload"}


@lru_cache(maxsize=1)
def _publisher():
    from google.cloud import pubsub_v1

    client = pubsub_v1.PublisherClient()
    topic = client.topic_path(os.environ["GOOGLE_CLOUD_PROJECT"], os.environ.get("PUBSUB_TOPIC", "case-events"))
    return client, topic


def case_event(event_type: str, case: CaseFile, scenario_id: str | None = None, **extra) -> dict:
    amount = payee = None
    if case.guard:
        for p in case.guard.provenance.values():
            if p.kind.startswith("amount") and p.value:
                amount = int(p.value)
            if p.kind == "vpa" and p.value:
                payee = p.value
    row = {
        "event_id": uuid.uuid4().hex, "event_type": event_type, "ts": utcnow().isoformat(),
        "case_id": case.case_id, "run_id": case.run_id, "scenario_id": scenario_id,
        "agent_id": case.agent_id, "agent_kind": case.agent_kind, "tool": case.decision.tool,
        "guard_enabled": case.guard_enabled,
        "guard_verdict": case.guard.verdict if case.guard else None,
        "used_llm": case.guard.used_llm if case.guard else None,
        "guard_latency_ms": case.guard.latency_ms if case.guard else None,
        "outcome": case.outcome, "rail": case.rail, "rail_ref": case.rail_ref,
        "amount_paise": amount, "payee_vpa": payee,
    }
    row.update(extra)
    return row


def publish(row: dict) -> None:
    clean = {k: v for k, v in row.items() if k in _COLUMNS and v is not None}
    extra = {k: v for k, v in row.items() if k not in _COLUMNS}
    if extra:
        clean["payload"] = json.dumps(extra, default=str)
    if os.environ.get("ANALYTICS", "").lower() != "pubsub":
        log.debug("analytics event %s", clean)
        return
    try:
        client, topic = _publisher()
        future = client.publish(topic, json.dumps(clean, default=str).encode())
        future.add_done_callback(lambda f: f.exception() and log.warning("pubsub publish failed: %s", f.exception()))
    except Exception as exc:  # analytics must never break a payment check
        log.warning("analytics disabled for this event: %s", exc)
