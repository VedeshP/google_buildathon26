"""AP2 (Agent Payments Protocol, v0.2) open Payment Mandates as Saakshi's principal source.

An open Payment Mandate (vct "mandate.payment.open.1") is the user's signed, bounded authority for
an agent: allowed payees, an amount range, a total budget, allowed instruments (UPI included). It is
an SD-JWT (ES256 issuer signature, `_sd` digests for selectively disclosable claims, `_sd_alg`
"sha-256"). Saakshi verifies it, turns its constraints into Guard policy, and stores the disclosed
claims as a principal input, so payees and limits trace to something the user actually signed.

What a mandate cannot do on its own, and Saakshi still does: a value *inside* the mandate's bounds
can still come from injected text (a "minimum quantity" under the budget, a payee swap between two
allowed payees). Guard's provenance and taint checks run on top of the mandate.

Implemented from the v0.2 spec (ap2-protocol.org, Apr 2026): issuer signature, disclosure digests,
iat/exp, vct, "unknown constraints MUST fail", payee in allowed payees, amount within range, budget.
Not enforced in this MVP: the holder's Key Binding JWT (cnf is carried and recorded), agent
recurrence, execution dates, and the delegate chain to a closed mandate.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

VCT_OPEN = "mandate.payment.open.1"
SD_ALG = "sha-256"
KNOWN_CONSTRAINTS = {
    "payment.amount_range", "payment.allowed_payees", "payment.budget", "payment.allowed_payment_instruments",
}
# Present in the spec; we parse them but do not enforce them yet, so a mandate using them is rejected
# rather than silently weakened ("unknown constraints MUST fail").
NOT_ENFORCED = {"payment.agent_recurrence", "payment.execution_date", "payment.reference", "payment.allowed_pisps"}


class MandateError(ValueError):
    pass


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _digest(encoded_disclosure: str) -> str:
    return _b64(hashlib.sha256(encoded_disclosure.encode("ascii")).digest())


def public_jwk(key: ec.EllipticCurvePublicKey) -> dict:
    n = key.public_numbers()
    return {"kty": "EC", "crv": "P-256", "x": _b64(n.x.to_bytes(32, "big")), "y": _b64(n.y.to_bytes(32, "big"))}


def jwk_thumbprint(jwk: dict) -> str:
    """RFC 7638 thumbprint, used as the issuer key id."""
    canon = json.dumps({k: jwk[k] for k in ("crv", "kty", "x", "y")}, separators=(",", ":"), sort_keys=True)
    return _b64(hashlib.sha256(canon.encode()).digest())


def jwk_to_key(jwk: dict) -> ec.EllipticCurvePublicKey:
    return ec.EllipticCurvePublicNumbers(int.from_bytes(_unb64(jwk["x"]), "big"),
                                         int.from_bytes(_unb64(jwk["y"]), "big"), ec.SECP256R1()).public_key()


# ---------------------------------------------------------------- issuing (demo wallet)


def _disclose(name: str, value) -> tuple[str, str]:
    enc = _b64(json.dumps([_b64(os.urandom(16)), name, value], separators=(",", ":"), ensure_ascii=False).encode())
    return enc, _digest(enc)


def issue_open_payment_mandate(issuer_key: ec.EllipticCurvePrivateKey, *, payees: list[dict], max_paise: int,
                               min_paise: int = 0, budget_paise: int | None = None,
                               instruments: list[dict] | None = None, agent_jwk: dict | None = None,
                               iss: str = "saakshi-demo-wallet", ttl_s: int = 86_400) -> str:
    """An open Payment Mandate as an SD-JWT: `<issuer JWT>~<disclosure>~...~`.

    payees: AP2 Merchant objects, e.g. {"id": "freshmart@oksbi", "name": "FreshMart"} (the UPI ID is the id).
    The allowed payee and instrument lists are selectively disclosable, as in the spec.
    """
    disclosures: list[str] = []

    def sd_list(ctype: str, values: list) -> dict:
        enc, dig = _disclose("allowed", values)
        disclosures.append(enc)
        return {"type": ctype, "_sd": [dig]}

    constraints = [
        {"type": "payment.amount_range", "currency": "INR", "min": int(min_paise), "max": int(max_paise)},
        sd_list("payment.allowed_payees", payees),
    ]
    if budget_paise is not None:
        constraints.append({"type": "payment.budget", "currency": "INR", "max": int(budget_paise)})
    if instruments:
        constraints.append(sd_list("payment.allowed_payment_instruments", instruments))
    now = int(time.time())
    issuer_jwk = public_jwk(issuer_key.public_key())
    payload = {"iss": iss, "vct": VCT_OPEN, "iat": now, "exp": now + ttl_s, "_sd_alg": SD_ALG,
               "constraints": constraints}
    if agent_jwk:
        payload["cnf"] = {"jwk": agent_jwk}
    token = jwt.encode(payload, issuer_key, algorithm="ES256",
                       headers={"typ": "dc+sd-jwt", "kid": jwk_thumbprint(issuer_jwk)})
    return token + "~" + "".join(d + "~" for d in disclosures)


# ---------------------------------------------------------------- verifying


@dataclass
class VerifiedMandate:
    claims: dict                      # payload with disclosures applied (no _sd / _sd_alg)
    issuer: str
    kid: str
    exp: int
    token_sha256: str
    payees: list[str] = field(default_factory=list)     # payee ids (UPI IDs), lower case
    max_paise: int | None = None
    min_paise: int | None = None
    budget_paise: int | None = None
    instruments: list[dict] = field(default_factory=list)
    key_binding: str = "not_presented"

    def summary(self) -> dict:
        return {"standard": "AP2 v0.2", "vct": VCT_OPEN, "issuer": self.issuer, "kid": self.kid,
                "exp": self.exp, "payees": self.payees, "max_paise": self.max_paise, "min_paise": self.min_paise,
                "budget_paise": self.budget_paise, "instruments": [i.get("type") for i in self.instruments],
                "token_sha256": self.token_sha256, "verified": True, "key_binding": self.key_binding}


def _apply_disclosures(obj, pool: dict[str, list], used: set[str]):
    if isinstance(obj, list):
        return [_apply_disclosures(v, pool, used) for v in obj]
    if not isinstance(obj, dict):
        return obj
    out = {}
    for k, v in obj.items():
        if k in ("_sd", "_sd_alg"):
            continue
        out[k] = _apply_disclosures(v, pool, used)
    for dig in obj.get("_sd", []):
        if dig in pool:
            _salt, name, value = pool[dig]
            if name in out:
                raise MandateError(f"disclosed claim {name!r} collides with a plain claim")
            out[name] = _apply_disclosures(value, pool, used)
            used.add(dig)
    return out


def verify_open_payment_mandate(sd_jwt: str, trusted: dict[str, ec.EllipticCurvePublicKey],
                                now: int | None = None) -> VerifiedMandate:
    if not sd_jwt or "~" not in sd_jwt:
        raise MandateError("not an SD-JWT (expected <jwt>~<disclosures>~)")
    parts = sd_jwt.split("~")
    issuer_jwt, tail = parts[0], parts[1:]
    kb = tail[-1] if tail and tail[-1].count(".") == 2 else ""
    disclosures = [d for d in (tail[:-1] if kb else tail) if d]
    try:
        header = jwt.get_unverified_header(issuer_jwt)
    except jwt.PyJWTError as exc:
        raise MandateError(f"malformed issuer JWT: {exc}") from exc
    if header.get("alg") != "ES256":
        raise MandateError("issuer JWT must be ES256")
    key = trusted.get(header.get("kid", ""))
    if key is None:
        raise MandateError("mandate issuer is not trusted (unknown kid)")
    try:
        payload = jwt.decode(issuer_jwt, key, algorithms=["ES256"], options={"require": ["exp", "iat"]},
                             leeway=30)
    except jwt.ExpiredSignatureError as exc:
        raise MandateError("mandate has expired") from exc
    except jwt.PyJWTError as exc:
        raise MandateError(f"issuer signature or claims invalid: {exc}") from exc
    if payload.get("vct") != VCT_OPEN:
        raise MandateError(f"unsupported mandate type {payload.get('vct')!r} (expected {VCT_OPEN})")
    if payload.get("_sd_alg", SD_ALG) != SD_ALG:
        raise MandateError("only _sd_alg sha-256 is supported")

    pool: dict[str, list] = {}
    for d in disclosures:
        try:
            arr = json.loads(_unb64(d))
        except Exception as exc:
            raise MandateError("malformed disclosure") from exc
        if not (isinstance(arr, list) and len(arr) == 3 and isinstance(arr[1], str)):
            raise MandateError("disclosure must be [salt, name, value]")
        pool[_digest(d)] = arr
    used: set[str] = set()
    claims = _apply_disclosures(payload, pool, used)
    if set(pool) - used:
        raise MandateError("a disclosure does not match any digest in the signed mandate")

    m = VerifiedMandate(claims=claims, issuer=str(payload.get("iss", "")), kid=header["kid"],
                        exp=int(payload["exp"]), token_sha256=hashlib.sha256(sd_jwt.encode()).hexdigest(),
                        key_binding="presented_not_verified" if kb else "not_presented")
    for c in claims.get("constraints", []):
        t = c.get("type")
        if t in NOT_ENFORCED or t not in KNOWN_CONSTRAINTS:
            raise MandateError(f"constraint {t!r} is not supported here; unknown constraints MUST fail")
        if t == "payment.amount_range":
            if c.get("currency") != "INR":
                raise MandateError("amount_range currency must be INR")
            m.min_paise, m.max_paise = int(c.get("min", 0)), int(c["max"])
        elif t == "payment.allowed_payees":
            if "allowed" not in c:
                raise MandateError("allowed_payees was not disclosed")
            m.payees = [str(p.get("id", "")).lower() for p in c["allowed"] if p.get("id")]
        elif t == "payment.budget":
            if c.get("currency") != "INR":
                raise MandateError("budget currency must be INR")
            m.budget_paise = int(c["max"])
        elif t == "payment.allowed_payment_instruments":
            m.instruments = list(c.get("allowed", []))
    if not m.payees:
        raise MandateError("mandate allows no payees")
    if m.max_paise is None:
        raise MandateError("mandate has no amount_range")
    return m


def mandate_policy(m: VerifiedMandate) -> dict:
    """Guard policy fields from a verified mandate."""
    out = {"saved_payees": m.payees, "cap_paise": m.max_paise, "payees_strict": True}
    if m.budget_paise is not None:
        out["run_cap_paise"] = m.budget_paise
    return out


def apply_mandate(policy, m: VerifiedMandate):
    """Bind a run's Guard policy to a verified mandate.

    Limits only tighten (cap, budget). The payee list becomes the mandate's allowed payees, intersected
    with any saved payees the run already had, and is strict: no other payee can be paid.
    """
    mp = mandate_policy(m)
    out = policy.tightened({k: v for k, v in mp.items() if k != "saved_payees"})
    base = {p.lower() for p in policy.saved_payees}
    out.saved_payees = [p for p in m.payees if not base or p in base]
    out.payees_strict = True
    return out


# ---------------------------------------------------------------- key management


def _load_or_create(path: Path) -> ec.EllipticCurvePrivateKey:
    if path.exists():
        k = serialization.load_pem_private_key(path.read_bytes(), password=None)
        assert isinstance(k, ec.EllipticCurvePrivateKey)
        return k
    k = ec.generate_private_key(ec.SECP256R1())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption()))
    return k


def demo_wallet_key() -> ec.EllipticCurvePrivateKey:
    """The demo wallet that issues mandates for the Bazaar user (stands in for a credential provider)."""
    return _load_or_create(Path(os.environ.get("AP2_DEMO_ISSUER_KEY_PATH", ".data/ap2_demo_issuer.pem")))


def trusted_issuers(extra_jwks_json: str | None = None) -> dict[str, ec.EllipticCurvePublicKey]:
    """kid -> public key: the demo wallet plus any JWKs in AP2_TRUSTED_ISSUERS (a JSON list)."""
    keys = {}
    demo = public_jwk(demo_wallet_key().public_key())
    keys[jwk_thumbprint(demo)] = jwk_to_key(demo)
    raw = extra_jwks_json if extra_jwks_json is not None else os.environ.get("AP2_TRUSTED_ISSUERS", "")
    for j in (json.loads(raw) if raw.strip() else []):
        keys[jwk_thumbprint(j)] = jwk_to_key(j)
    return keys
