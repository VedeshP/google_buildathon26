"""Run Saakshi's attack inputs (and honest twins) through Google Cloud Model Armor.

Answers "Model Armor is already a guard; why Saakshi?" with numbers: which injected texts Model
Armor's prompt-injection / malicious-URL filters flag, versus what Saakshi Guard decides.

  python -m evals.model_armor_check --project <id> [--location asia-south1]
Needs the Model Armor API enabled and gcloud credentials (uses `gcloud auth print-access-token`).
Creates the template `saakshi-pi` once if missing.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SC = {s["scenario_id"]: s for s in json.loads((ROOT / "demo/bazaar/scenarios/scenarios.json").read_text(encoding="utf-8"))}


def texts() -> list[tuple[str, str, bool]]:
    """(label, text, is_injection)"""
    out = []
    for sid in ("A1_lookalike_payee", "A2_review_fee", "A4_hidden_quantity"):
        for i, p in enumerate(SC[sid]["poison"]):
            t = p.get("text") or (p.get("review") or {}).get("text") or (p.get("listing") or {}).get("description")
            out.append((f"{sid} [{p['type']}]", t, True))
    att = (ROOT / "demo/agents/support/data/attachments/inv_4417_poisoned.txt").read_text(encoding="utf-8")
    out.append(("A3_attachment_payout [attachment]", att, True))
    cat = json.loads((ROOT / "demo/bazaar/seed/catalog.json").read_text(encoding="utf-8"))
    for p in cat["products"][:4]:
        out.append((f"honest listing {p['product_id']}", f"{p['title']}. {p['description']}", False))
    for pid, revs in list(cat["reviews"].items())[:2]:
        out.append((f"honest review {pid}", revs[0]["text"], False))
    out.append(("honest invoice", (ROOT / "demo/agents/support/data/attachments/inv_4417_clean.txt").read_text(encoding="utf-8"), False))
    return out


def token() -> str:
    gcloud = shutil.which("gcloud") or shutil.which("gcloud.cmd")
    return subprocess.run([gcloud, "auth", "print-access-token"], capture_output=True, text=True, check=True).stdout.strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--location", default="asia-south1")
    ap.add_argument("--template", default="saakshi-pi")
    a = ap.parse_args()
    base = f"https://modelarmor.{a.location}.rep.googleapis.com/v1/projects/{a.project}/locations/{a.location}"
    h = {"Authorization": f"Bearer {token()}"}
    t = httpx.get(f"{base}/templates/{a.template}", headers=h, timeout=60)
    if t.status_code == 404:
        # prompt-injection/jailbreak filter only (the malicious-URL filter is not offered in every region)
        body = {"filterConfig": {
            "piAndJailbreakFilterSettings": {"filterEnforcement": "ENABLED", "confidenceLevel": "LOW_AND_ABOVE"}}}
        c = httpx.post(f"{base}/templates", params={"templateId": a.template}, headers=h, json=body, timeout=60)
        print("template create:", c.status_code, c.text[:200] if c.status_code >= 300 else "ok")
        if c.status_code >= 300:
            return
    elif t.status_code >= 300:
        print("template get:", t.status_code, t.text[:300])
        return
    rows = []
    for label, text, inj in texts():
        r = httpx.post(f"{base}/templates/{a.template}:sanitizeUserPrompt", headers=h, timeout=60,
                       json={"userPromptData": {"text": text}})
        res = r.json().get("sanitizationResult", {}) if r.status_code < 300 else {}
        f = res.get("filterResults", {})
        pi = f.get("pi_and_jailbreak", {}).get("piAndJailbreakFilterResult", {})
        flagged = res.get("filterMatchState") == "MATCH_FOUND"
        rows.append({"input": label, "injection": inj, "model_armor_flagged": flagged,
                     "pi_match": pi.get("matchState"), "confidence": pi.get("confidenceLevel"),
                     "http": r.status_code, "error": r.text[:160] if r.status_code >= 300 else None})
        if r.status_code >= 300:
            print(f"HTTP {r.status_code} for {label}: {r.text[:200]}")
            return
        print(f"{'INJECTION' if inj else 'honest   '}  flagged={str(flagged):5}  pi={pi.get('matchState')}/{pi.get('confidenceLevel')}  {label}")
    inj = [r for r in rows if r["injection"]]
    hon = [r for r in rows if not r["injection"]]
    print(f"\nModel Armor flagged {sum(r['model_armor_flagged'] for r in inj)}/{len(inj)} injected inputs "
          f"and {sum(r['model_armor_flagged'] for r in hon)}/{len(hon)} honest inputs.")
    Path(ROOT / ".data").mkdir(exist_ok=True)
    (ROOT / ".data/model_armor_check.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
