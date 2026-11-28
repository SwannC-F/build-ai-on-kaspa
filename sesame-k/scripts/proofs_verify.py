"""Verify every txid of pitch/txids-tn10.txt on api-tn10.kaspa.org (<= 1 req/s) and write pitch/PROOFS.md.
Usage: python scripts/proofs_verify.py   (read-only public REST, testnet-10)."""
from __future__ import annotations

import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
API = "https://api-tn10.kaspa.org/transactions/"
EXPLORER = "https://explorer-tn10.kaspa.org/txs/"
TX_RE = re.compile(r"explorer-tn10\.kaspa\.org/txs/([0-9a-f]{64})")


def role_of(line: str) -> str:
    low = line.lower()
    for k, v in (("faucet", "faucet"), ("anchor", "anchor"), ("x402", "x402 pay"), ("split", "split"), ("l2", "L2")):
        if k in low:
            return v
    return "autre"


def parse_txids(text: str) -> list[tuple[str, str, str]]:
    """-> [(txid, role, note)] ; comment lines and non-Kaspa-L1 links (L2) are skipped, duplicates dropped."""
    out, seen = [], set()
    for ln in text.splitlines():
        if ln.startswith("#"):
            continue
        m = TX_RE.search(ln)
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        out.append((m.group(1), role_of(ln), ln.split(m.group(1))[0].strip()))
    return out


def decode_payload(hexs: str | None) -> str:
    if not hexs:
        return "-"
    try:
        b = bytes.fromhex(hexs)
    except ValueError:
        return "(illisible)"
    if b.startswith(b"SK1"):
        return f"SK1 + root {b[3:].hex()}"
    try:
        t = b.decode("ascii")
        if t.isprintable():
            return t
    except UnicodeDecodeError:
        pass
    return "0x" + hexs[:32]


def summarize(tx: dict | None) -> dict:
    if not tx:
        return {"accepted": "non trouvé", "time": "-", "outs": "-", "payload": "-"}
    ms = tx.get("accepting_block_time") or tx.get("block_time")
    t = datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") if ms else "-"
    outs = "<br>".join(f"`{(o.get('script_public_key_address') or '?')[:18]}…{(o.get('script_public_key_address') or '')[-6:]}` {o['amount'] / 1e8:,.8g} KAS" for o in tx.get("outputs", []))
    return {"accepted": "oui" if tx.get("is_accepted") else "non", "time": t, "outs": outs, "payload": decode_payload(tx.get("payload"))}


def render(rows: list[dict], now: str) -> str:
    ok = sum(1 for r in rows if r["accepted"] == "oui")
    L = ["# PROOFS : transactions réelles Kaspa testnet-10", "",
         f"Généré le {now} par `scripts/proofs_verify.py` depuis `pitch/txids-tn10.txt` via api-tn10.kaspa.org.", "",
         f"**Résumé : {ok}/{len(rows)} transactions acceptées on-chain (testnet-10).**", "",
         "| txid | accepté | heure du bloc | sorties | payload décodé | rôle |", "|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| [`{r['txid'][:10]}…{r['txid'][-6:]}`]({EXPLORER}{r['txid']}) | {r['accepted']} | {r['time']} | {r['outs']} | {r['payload']} | {r['role']} |")
    L += ["", "## Comment vérifier soi-même", "",
          "1. Ouvrir le lien explorer d'un txid (colonne 1), ou interroger l'API publique :",
          "   `curl -s https://api-tn10.kaspa.org/transactions/<txid>` (sans clé).",
          "2. Vérifier `is_accepted: true` et `accepting_block_time`.",
          "3. Payload : `payload` est de l'hex ASCII. `736b5f…` = `sk_…` (identifiant de requête x402). `534b31…` = `SK1` + racine Merkle de 32 octets.",
          "4. Ancrage : recalculer la racine Merkle du journal de décisions (`GET /api/trackrecord/verify` ou `./run.sh trackrecord`) et comparer à la racine du payload SK1.",
          "5. Le script se relance : `./run.sh proofs` (1 requête/s, lecture seule).", "",
          "Réseau : testnet-10 uniquement, aucun fonds réel. Les transactions L2 (Igra) ne sont pas incluses ici."]
    return "\n".join(L) + "\n"


def main() -> int:
    items = parse_txids((ROOT / "pitch/txids-tn10.txt").read_text())
    rows = []
    with httpx.Client(timeout=15) as c:
        for i, (txid, role, _) in enumerate(items):
            if i:
                time.sleep(1.1)
            try:
                r = c.get(API + txid)
                tx = r.json() if r.status_code == 200 else None
            except Exception as e:
                print("erreur", txid[:10], e, file=sys.stderr)
                tx = None
            rows.append({"txid": txid, "role": role, **summarize(tx)})
            print(txid[:12], rows[-1]["accepted"], role)
    (ROOT / "pitch/PROOFS.md").write_text(render(rows, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
