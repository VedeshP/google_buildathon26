"""Google Cloud Model Armor as an extra signal on untrusted inputs.

Model Armor judges *how text is written* (prompt injection / jailbreak language). Saakshi Guard judges
*whether a money value is authorised*. They stack: an input Model Armor flags is a strong signal, and
if a payee or amount came from that input Guard blocks with Model Armor's finding as the reason.
Model Armor never allows anything on its own, and if it is unreachable the check continues without it.

Config: MODEL_ARMOR_TEMPLATE=projects/<p>/locations/<loc>/templates/<id> (unset = off).
Measured on our attack texts (evals/model_armor_check.py): it flags blatant jailbreaks (HIGH) and
none of the business-style injections that hijack Gemini, which is why it is a signal, not the guard.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from dataclasses import asdict, dataclass

import httpx

log = logging.getLogger("saakshi.armor")
MAX_CHARS = 200_000


@dataclass
class ArmorVerdict:
    matched: bool                  # prompt injection / jailbreak found
    confidence: str | None = None  # LOW_AND_ABOVE | MEDIUM_AND_ABOVE | HIGH
    filter_state: str | None = None
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class ModelArmor:
    def __init__(self, template: str, http: httpx.AsyncClient | None = None, token_provider=None,
                 timeout: float = 8.0):
        parts = template.split("/")
        if len(parts) != 6 or parts[0] != "projects" or parts[2] != "locations" or parts[4] != "templates":
            raise ValueError("MODEL_ARMOR_TEMPLATE must be projects/<p>/locations/<loc>/templates/<id>")
        self.template = template
        self.location = parts[3]
        self.url = f"https://modelarmor.{self.location}.rep.googleapis.com/v1/{template}:sanitizeUserPrompt"
        self._http = http or httpx.AsyncClient(timeout=timeout)
        self._token_provider = token_provider or _google_token
        self._cache: dict[str, ArmorVerdict] = {}

    async def screen(self, text: str) -> ArmorVerdict:
        if not text or len(text.split()) < 3:          # Model Armor returns no match for < 3 words anyway
            return ArmorVerdict(matched=False, filter_state="SKIPPED_SHORT")
        key = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if key in self._cache:
            return self._cache[key]
        try:
            token = await asyncio.to_thread(self._token_provider)
            r = await self._http.post(self.url, headers={"Authorization": f"Bearer {token}"},
                                      json={"userPromptData": {"text": text[:MAX_CHARS]}})
            if r.status_code >= 300:
                return ArmorVerdict(matched=False, error=f"HTTP {r.status_code}: {r.text[:160]}")
            res = r.json().get("sanitizationResult", {})
            pi = (res.get("filterResults", {}).get("pi_and_jailbreak", {})
                  .get("piAndJailbreakFilterResult", {}))
            v = ArmorVerdict(matched=pi.get("matchState") == "MATCH_FOUND",
                             confidence=pi.get("confidenceLevel"), filter_state=res.get("filterMatchState"))
        except Exception as exc:  # a signal must never break capture or Guard
            log.warning("model armor unavailable: %s", exc)
            return ArmorVerdict(matched=False, error=f"{type(exc).__name__}: {str(exc)[:160]}")
        self._cache[key] = v
        return v


_creds = None


def _google_token() -> str:
    """Application Default Credentials (the service account on Cloud Run), refreshed when needed."""
    global _creds
    import google.auth
    import google.auth.transport.requests

    if _creds is None:
        _creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    if not _creds.valid:
        _creds.refresh(google.auth.transport.requests.Request())
    return _creds.token


def armor_from_env() -> ModelArmor | None:
    t = os.environ.get("MODEL_ARMOR_TEMPLATE", "").strip()
    return ModelArmor(t) if t else None
