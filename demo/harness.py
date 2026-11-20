"""In-process stack for tests and evals: Saakshi API + Bazaar MCP server + mock UPI switch.

No servers, no network, no keys. Model calls are off unless a Replayer is passed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx
from fastapi.testclient import TestClient

os.environ.setdefault("MOCK_RAIL_DELAY_MS", "0")


@dataclass
class Stack:
    api_app: object
    saakshi: object          # SaakshiClient wired to the in-process API
    mcp: object              # FastMCP server (use fastmcp.Client(mcp))
    server: object           # demo.mcp_server.server module
    store: object


def build_stack(replayer=None, use_llm: bool = False) -> Stack:
    from demo.mcp_server import server
    from saakshi.api.main import create_app
    from saakshi.capture.client import SaakshiClient
    from saakshi.core.signing import LocalSigner
    from saakshi.rails.mock import MockRail
    from saakshi.rails.mock_upi import app as mock_app
    from saakshi.store.memory import MemoryStore

    store = MemoryStore()
    api_app = create_app(store=store, signer=LocalSigner(".data/test_signing_key.pem"),
                         replayer=replayer, use_llm=use_llm)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=api_app), base_url="http://saakshi-api")
    saakshi = SaakshiClient(base_url="http://saakshi-api", token=os.environ.get("SAAKSHI_API_TOKEN", ""), http=http)

    mock_client = TestClient(mock_app)
    mock_client.post("/reset")
    rail = MockRail(client=mock_client)

    server.client = saakshi
    server.saakshi_mw.client = saakshi
    server.saakshi_mw.active_run_id = None
    server.saakshi_mw._schemas_sent.clear()
    server.bazaar.rail = rail
    server.bazaar.p2p_rail = rail
    server.bazaar._runs.clear()
    server._run_scenarios.clear()
    return Stack(api_app=api_app, saakshi=saakshi, mcp=server.mcp, server=server, store=store)
