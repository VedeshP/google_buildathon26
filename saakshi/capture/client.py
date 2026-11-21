"""Async HTTP client for the Saakshi API, used by every capture layer."""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

from saakshi.core.schema import Decision

log = logging.getLogger("saakshi.capture")


class SaakshiUnavailable(RuntimeError):
    pass


class SaakshiClient:
    def __init__(self, base_url: str | None = None, token: str | None = None,
                 http: httpx.AsyncClient | None = None, timeout: float = 15.0):
        self.base_url = (base_url or os.environ.get("SAAKSHI_API_URL", "http://localhost:8000")).rstrip("/")
        token = token if token is not None else os.environ.get("SAAKSHI_API_TOKEN")
        headers = {"X-Saakshi-Token": token} if token else {}
        self._http = http or httpx.AsyncClient(base_url=self.base_url, timeout=timeout)
        self._http.headers.update(headers)

    async def _call(self, method: str, path: str, **kw) -> Any:
        try:
            resp = await self._http.request(method, path, **kw)
        except httpx.HTTPError as exc:
            raise SaakshiUnavailable(f"Saakshi API unreachable: {exc}") from exc
        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise SaakshiUnavailable(f"Saakshi API {method} {path} -> {resp.status_code}: {resp.text[:300]}")
        return resp.json()

    # runs
    async def create_run(self, **fields) -> dict:
        return await self._call("POST", "/runs", json=fields)

    async def issue_demo_mandate(self, **fields) -> str:
        """AP2 demo wallet: an open Payment Mandate (SD-JWT) for the demo user."""
        return (await self._call("POST", "/ap2/demo-wallet/mandates", json=fields))["sd_jwt"]

    async def patch_run(self, run_id: str, **fields) -> dict:
        return await self._call("PATCH", f"/runs/{run_id}", json=fields)

    async def get_run(self, run_id: str) -> dict | None:
        data = await self._call("GET", f"/runs/{run_id}")
        return data["run"] if data else None

    async def run_by_code(self, code: str) -> dict | None:
        return await self._call("GET", f"/runs/by-code/{code}")

    # capture
    async def add_input(self, run_id: str, **fields) -> dict | None:
        try:
            return await self._call("POST", f"/runs/{run_id}/inputs", json=fields)
        except SaakshiUnavailable as exc:  # losing evidence is bad, but must not break the agent
            log.warning("input not captured: %s", exc)
            return None

    async def snapshot(self, run_id: str, snapshot: dict) -> None:
        try:
            await self._call("POST", f"/runs/{run_id}/snapshot", json=snapshot)
        except SaakshiUnavailable as exc:
            log.warning("snapshot not captured: %s", exc)

    async def event(self, run_id: str, type_: str, data: dict) -> None:
        try:
            await self._call("POST", f"/runs/{run_id}/events", json={"type": type_, "data": data})
        except SaakshiUnavailable as exc:
            log.debug("event not sent: %s", exc)

    # guard (fails closed: if Saakshi cannot be reached, the money action is blocked)
    async def guard_check(self, run_id: str, decision: Decision, policy: dict | None = None) -> dict:
        body: dict = {"run_id": run_id, "decision": decision.model_dump(mode="json")}
        if policy:
            body["policy"] = policy
        try:
            return await self._call("POST", "/guard/check", json=body)
        except SaakshiUnavailable as exc:
            if os.environ.get("SAAKSHI_FAIL_OPEN", "").lower() in ("1", "true"):
                log.error("Saakshi unavailable, failing OPEN: %s", exc)
                return {"verdict": "allow", "case_id": None, "reasons": ["saakshi unavailable (fail-open)"]}
            return {"verdict": "block", "case_id": None, "guard_verdict": "block",
                    "reasons": [f"Saakshi Guard unavailable, payment held: {exc}"]}

    async def outcome(self, case_id: str | None, status: str, rail: str | None = None,
                      rail_ref: str | None = None, detail: dict | None = None) -> dict | None:
        if not case_id:
            return None
        try:
            return await self._call("POST", f"/cases/{case_id}/outcome",
                                    json={"status": status, "rail": rail, "rail_ref": rail_ref, "detail": detail})
        except SaakshiUnavailable as exc:
            log.error("outcome not recorded for %s: %s", case_id, exc)
            return None

    # disputes
    async def open_dispute(self, case_id: str, reason: str | None = None, opened_by: str = "user") -> dict | None:
        return await self._call("POST", f"/cases/{case_id}/disputes",
                                json={"reason": reason, "opened_by": opened_by, "investigate": True})

    async def patch_dispute(self, dispute_id: str, **fields) -> dict | None:
        return await self._call("PATCH", f"/disputes/{dispute_id}", json=fields)

    async def get_case(self, case_id: str) -> dict | None:
        return await self._call("GET", f"/cases/{case_id}")

    async def list_cases(self, run_id: str) -> list[dict]:
        return await self._call("GET", "/cases", params={"run_id": run_id}) or []

    async def aclose(self) -> None:
        await self._http.aclose()
