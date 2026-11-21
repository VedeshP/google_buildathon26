"""Hash chain and signatures for case files.

hash = sha256(canonical_json(case without hash/signature/witness) + prev_hash)
The Signer signs the hex hash (UTF-8 bytes). Ed25519 locally, Cloud KMS
(EC_SIGN_ED25519, PureEdDSA over raw bytes) on Cloud Run.
"""

from __future__ import annotations

import base64
import hashlib
import os
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from saakshi.core.schema import LATER_FIELDS, CaseFile, canonical_json

GENESIS = "0" * 64


class Signer(Protocol):
    key_id: str

    def sign(self, data: bytes) -> str: ...          # base64 signature
    def verify(self, data: bytes, signature: str) -> bool: ...
    def public_key_pem(self) -> str: ...


class LocalSigner:
    """Ed25519 key kept in a local PEM file (created on first use)."""

    def __init__(self, key_path: str | Path | None = None):
        path = Path(key_path or os.environ.get("SIGNING_KEY_PATH", ".data/signing_key.pem"))
        if path.exists():
            key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        else:
            key = Ed25519PrivateKey.generate()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                               serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
        assert isinstance(key, Ed25519PrivateKey)
        self._key = key
        self._pub: Ed25519PublicKey = key.public_key()
        raw = self._pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.key_id = "local:" + hashlib.sha256(raw).hexdigest()[:16]

    def sign(self, data: bytes) -> str:
        return base64.b64encode(self._key.sign(data)).decode()

    def verify(self, data: bytes, signature: str) -> bool:
        try:
            self._pub.verify(base64.b64decode(signature), data)
            return True
        except (InvalidSignature, ValueError):
            return False

    def public_key_pem(self) -> str:
        return self._pub.public_bytes(serialization.Encoding.PEM,
                                      serialization.PublicFormat.SubjectPublicKeyInfo).decode()


class KmsSigner:
    """Cloud KMS asymmetric key, algorithm EC_SIGN_ED25519. Sends raw bytes, not a digest."""

    def __init__(self, key_version: str | None = None):
        from google.cloud import kms

        self.key_id = key_version or os.environ["KMS_KEY_VERSION"]
        self._client = kms.KeyManagementServiceClient()
        pem = self._client.get_public_key(request={"name": self.key_id}).pem
        self._pem = pem
        pub = serialization.load_pem_public_key(pem.encode())
        assert isinstance(pub, Ed25519PublicKey)
        self._pub = pub

    def sign(self, data: bytes) -> str:
        resp = self._client.asymmetric_sign(request={"name": self.key_id, "data": data})
        return base64.b64encode(resp.signature).decode()

    def verify(self, data: bytes, signature: str) -> bool:
        try:
            self._pub.verify(base64.b64decode(signature), data)
            return True
        except (InvalidSignature, ValueError):
            return False

    def public_key_pem(self) -> str:
        return self._pem


@lru_cache(maxsize=1)
def get_signer() -> Signer:
    if os.environ.get("SIGNER", "local").lower() == "kms":
        return KmsSigner()
    return LocalSigner()


def compute_hash(case: CaseFile, prev_hash: str) -> str:
    return hashlib.sha256((case.hash_payload() + prev_hash).encode("utf-8")).hexdigest()


def seal(case: CaseFile, prev_hash: str, signer: Signer) -> CaseFile:
    """Fill prev_hash, hash and signature. The case must not change afterwards."""
    case.prev_hash = prev_hash
    case.hash = compute_hash(case, prev_hash)
    case.signature = signer.sign(case.hash.encode())
    return case


def seal_record(data: dict, link_hash: str, signer: Signer) -> tuple[str, str]:
    """Hash + signature for a separate record (e.g. a Witness investigation) linked to a case."""
    h = hashlib.sha256((canonical_json(data) + link_hash).encode("utf-8")).hexdigest()
    return h, signer.sign(h.encode())


def verify_record(data: dict, link_hash: str, h: str, signature: str, signer: Signer) -> bool:
    expect = hashlib.sha256((canonical_json(data) + link_hash).encode("utf-8")).hexdigest()
    return expect == h and signer.verify(h.encode(), signature)


def _legacy_hashes(case: CaseFile):
    """Hashes of the same case as an older schema version would have sealed it."""
    dropped: tuple[str, ...] = ()
    for group in reversed(LATER_FIELDS):
        if any(getattr(case, f) is not None for f in group):
            break  # this field existed and was set, so the case is at least this new
        dropped += group
        yield hashlib.sha256((case.hash_payload(without=dropped) + case.prev_hash).encode("utf-8")).hexdigest()


def verify_case(case: CaseFile, signer: Signer) -> dict:
    hash_ok = compute_hash(case, case.prev_hash) == case.hash or case.hash in _legacy_hashes(case)
    sig_ok = bool(case.signature) and signer.verify(case.hash.encode(), case.signature)
    return {"case_id": case.case_id, "hash_ok": hash_ok, "signature_ok": sig_ok}


def verify_chain(cases: list[CaseFile], signer: Signer) -> dict:
    """Verify an agent's chain, oldest first. Reports the first broken link."""
    prev = GENESIS
    results = []
    for c in cases:
        r = verify_case(c, signer)
        r["link_ok"] = c.prev_hash == prev
        results.append(r)
        prev = c.hash
    ok = all(r["hash_ok"] and r["signature_ok"] and r["link_ok"] for r in results)
    first_bad = next((r["case_id"] for r in results
                      if not (r["hash_ok"] and r["signature_ok"] and r["link_ok"])), None)
    return {"ok": ok, "length": len(results), "first_bad_case": first_bad, "cases": results}
