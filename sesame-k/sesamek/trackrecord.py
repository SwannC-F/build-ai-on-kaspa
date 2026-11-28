"""Track-record verifier: Kaspa is the only proof the agent did not rewrite its history.

For every local batch: recompute the Merkle root from the decision log (canonical JSON -> sha256 -> merkle),
fetch the anchor tx payload (b"SK1" + 32-byte root, see anchor.anchor_payload) and compare.
Status per batch: VALID | TAMPERED | MISSING_ON_CHAIN | PENDING (anchor tx not indexed yet, "en attente d'indexation").
Never mutates the real log (tamper_demo works on an in-memory copy).
Real-chain paths (address scan via REST) are UNTESTED until the agent address is funded."""
import asyncio
import copy
import hashlib
import json
import time

from . import anchor as A

VALID, TAMPERED, MISSING, PENDING = "VALID", "TAMPERED", "MISSING_ON_CHAIN", "PENDING"
PENDING_WINDOW_S = 600   # testnet: an anchor tx younger than this and not indexed yet is PENDING, not MISSING
EXPLORER_TX = "https://explorer-tn10.kaspa.org/txs/{txid}"   # URL pattern TO CONFIRM (not verified live)


def explorer_url(txid):
    if not isinstance(txid, str) or not txid or txid.startswith("mock_"):
        return None
    return EXPLORER_TX.format(txid=txid)


def parse_sk1(payload):
    """bytes | hex str (optional 0x) -> 64-hex root, or None. Strict: exactly 3-byte magic + 32 bytes."""
    if payload is None:
        return None
    if isinstance(payload, str):
        s = payload.strip()
        if s[:2].lower() == "0x":
            s = s[2:]
        try:
            payload = bytes.fromhex(s)
        except ValueError:
            return None
    if not isinstance(payload, (bytes, bytearray)):
        return None
    payload = bytes(payload)
    if len(payload) != len(A.MAGIC) + 32 or not payload.startswith(A.MAGIC):
        return None
    return payload[len(A.MAGIC):].hex()


def _leaf(json_text):
    """Recompute a leaf from the stored decision JSON text exactly as agent.verify_decision does."""
    return hashlib.sha256(json_text.encode()).hexdigest()


def verify_batch(batch, decisions, onchain_payload, tx_found, pending_window=0, now=None):
    """Pure. batch: {id,root,leaves(list),txid}; decisions: ordered [{id,json}] of that batch.
    onchain_payload: raw payload (bytes/hex) of the anchor tx or None; tx_found: bool."""
    leaves = [_leaf(d["json"]) for d in decisions]
    out = {"batch_id": batch["id"], "txid": batch.get("txid"), "url": explorer_url(batch.get("txid")),
           "url_status": "to-confirm", "n_decisions": len(decisions), "stored_root": batch.get("root"),
           "recomputed_root": None, "onchain_root": None, "bad_decisions": []}
    stored = batch.get("leaves") or []
    if len(stored) == len(leaves):
        out["bad_decisions"] = [d["id"] for d, lf, sl in zip(decisions, leaves, stored) if lf != sl]
    else:
        out["bad_decisions"] = ["count_mismatch"]
    out["recomputed_root"] = A.merkle_root(leaves) if leaves else None
    young = bool(pending_window) and bool(batch.get("ts")) and ((now or time.time()) - batch["ts"]) < pending_window
    if not tx_found:
        if young:
            return {**out, "status": PENDING, "reason": "anchor_pending_indexation"}
        return {**out, "status": MISSING, "reason": "anchor_tx_not_found"}
    root = parse_sk1(onchain_payload)
    out["onchain_root"] = root
    if root is None and young and not onchain_payload:
        return {**out, "status": PENDING, "reason": "anchor_pending_indexation"}
    if root is None:
        return {**out, "status": MISSING, "reason": "no_sk1_payload_in_tx"}
    if out["recomputed_root"] == root:
        return {**out, "status": VALID, "reason": None}
    reason = "decision_log_differs_from_onchain_root" if leaves else "decisions_missing_locally"
    return {**out, "status": TAMPERED, "reason": reason}


def _batch_rows(store):
    """All batches (ascending) with parsed leaves and their decisions in anchoring order (ts, rowid)."""
    with store.lock:
        brs = store.db.execute("SELECT id,ts,root,leaves,txid FROM batches ORDER BY id").fetchall()
        drs = store.db.execute("SELECT id,ts,json,hash,batch_id FROM decisions WHERE batch_id IS NOT NULL "
                               "ORDER BY ts, rowid").fetchall()
        total = store.db.execute("SELECT COUNT(*) n FROM decisions").fetchone()["n"]
    by = {}
    for d in drs:
        by.setdefault(d["batch_id"], []).append(dict(d))
    batches = []
    for b in brs:
        b = dict(b)
        try:
            b["leaves"] = json.loads(b["leaves"])
        except (TypeError, ValueError):
            b["leaves"] = []
        batches.append(b)
    return batches, by, total


async def scan_address(http, rest, addr, cache=None, max_pages=10, limit=50, sleep=1.0):
    """UNTESTED on the real chain. GET {rest}/addresses/{addr}/full-transactions?limit&before (paged, <=1 req/s),
    returns {txid: payload_hex} for txs carrying an SK1 payload. `cache` (dict) is filled and reused."""
    cache = cache if cache is not None else {}
    before = None
    for _ in range(max_pages):
        params = {"limit": limit, "resolve_previous_outpoints": "no"}
        if before is not None:
            params["before"] = before
        r = await http.get(f"{rest}/addresses/{addr}/full-transactions", params=params)
        if r.status_code != 200:
            break
        rows = r.json()
        if not isinstance(rows, list) or not rows:
            break
        for t in rows:
            txid, pl = t.get("transaction_id"), t.get("payload")
            if txid and parse_sk1(pl):
                cache[txid] = pl
        nxt = r.headers.get("X-Next-Page-Time")       # VERIFY header name on first live scan
        if not nxt or int(nxt) == before:
            break
        before = int(nxt)
        await asyncio.sleep(sleep)
    return cache


async def _onchain(chain, batches, scanned, tx_cache=None):
    """tx_cache (optional dict txid -> payload): confirmed (accepted) anchor txs are immutable, so their payload is
    fetched once; only unconfirmed or missing txs are re-queried on later calls. The local root is always recomputed."""
    res = {}
    for b in batches:
        txid = b.get("txid")
        if scanned and txid in scanned:
            res[b["id"]] = (scanned[txid], True)
            continue
        if tx_cache is not None and txid in tx_cache:
            res[b["id"]] = (tx_cache[txid], True)
            continue
        tx = await chain.get_tx(txid) if txid else None
        if tx and tx_cache is not None and tx.get("accepted"):
            tx_cache[txid] = tx["payload"]
        res[b["id"]] = (tx["payload"], True) if tx else (None, False)
    return res


def _summarize(results, total_decisions, pnl, batches):
    anchored = sum(r["n_decisions"] for r in results)
    verified = sum(r["n_decisions"] for r in results if r["status"] == VALID)
    ts = [b["ts"] for b in batches if b.get("ts")]
    return {"decisions_total": total_decisions, "decisions_anchored": anchored, "decisions_verified": verified,
            "pct_verified": round(100.0 * verified / anchored, 2) if anchored else None,
            "batches": len(results), "batches_valid": sum(r["status"] == VALID for r in results),
            "batches_tampered": sum(r["status"] == TAMPERED for r in results),
            "batches_missing": sum(r["status"] == MISSING for r in results),
            "batches_pending": sum(r["status"] == PENDING for r in results),
            "first_anchor_ts": min(ts) if ts else None, "last_anchor_ts": max(ts) if ts else None,
            "pnl_paper": pnl}


def _pnl_from_events(store):
    for e in reversed(store.events):
        if e["kind"] == "equity":
            d = e["data"]
            return {k: d.get(k) for k in ("equity", "pnl_gross", "pnl_net", "trades", "win_rate")}
    return None


async def verify_track_record(store, chain, scanned=None, pnl=None, tx_cache=None):
    """Verify every local batch against the chain. `scanned`: optional {txid: payload} from scan_address().
    `tx_cache`: optional dict of confirmed anchor payloads (see _onchain)."""
    batches, by, total = _batch_rows(store)
    oc = await _onchain(chain, batches, scanned, tx_cache)
    pw = PENDING_WINDOW_S if getattr(chain, "mode", "") == "testnet" else 0
    results = [verify_batch(b, by.get(b["id"], []), *oc[b["id"]], pending_window=pw) for b in batches]
    extra = []
    if scanned:
        known = {b["txid"] for b in batches}
        extra = [{"txid": t, "root": parse_sk1(p), "url": explorer_url(t)} for t, p in scanned.items() if t not in known]
    return {"mode": getattr(chain, "mode", "?"), "batches": results, "unknown_onchain_anchors": extra,
            "summary": _summarize(results, total, pnl if pnl is not None else _pnl_from_events(store), batches),
            "generated_at": int(time.time())}


async def tamper_demo(store, chain, scanned=None):
    """Mutate one trade in an in-memory COPY of the first anchored batch's decisions and show TAMPERED.
    The real store is only read."""
    batches, by, _ = _batch_rows(store)
    pick = next((b for b in batches if by.get(b["id"])), None)
    if pick is None:
        return {"error": "no_anchored_batch", "hint": "run a few cycles and anchor first",
                "message_fr": "Aucun lot ancré : lancez une étape puis « Ancrer la racine »."}
    decs = copy.deepcopy(by[pick["id"]])
    victim = decs[0]
    d = json.loads(victim["json"])
    d["action"] = "SELL" if d.get("action") != "SELL" else "BUY"
    d["price"] = round(float(d.get("price") or 0) * 1.5 + 0.01, 6)
    victim["json"] = A.canonical(d)
    oc = await _onchain(chain, [pick], scanned)
    pw = PENDING_WINDOW_S if getattr(chain, "mode", "") == "testnet" else 0
    honest = verify_batch(pick, by[pick["id"]], *oc[pick["id"]], pending_window=pw)
    if honest["status"] == PENDING:
        return {"error": "anchor_pending_indexation", "pending": True, "real_log_modified": False,
                "message_fr": "Ancrage en attente d'indexation : réessayez dans quelques secondes."}
    forged = verify_batch(pick, decs, *oc[pick["id"]], pending_window=pw)
    return {"mutated_decision": victim["id"], "mutation": {"action": d["action"], "price": d["price"]},
            "before": honest["status"], "after": forged["status"], "result": forged, "real_log_modified": False}
