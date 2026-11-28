"""M4 on-chain intelligence: Kaspa macro pulse + watchlist whale events (read-only, paper only).

Live data: public mainnet REST api.kaspa.org, READ-ONLY market metrics (no keys, no signing, no tx).
Trading/payments stay TESTNET-10 only. Offline MOCK mode (KASPA_MODE=mock, default) needs no network.

Verified live 2026-11-28 against https://api.kaspa.org (openapi.json):
  /info/hashrate    -> {"hashrate": <float>}   UNIT TH/s (converted to H/s here)
  /info/blockdag    -> {"difficulty": float, "virtualDaaScore": "<int str>", "networkName": ...}
  /info/fee-estimate-> {"priorityBucket":{"feerate"}, "normalBuckets":[{"feerate","estimatedSeconds"}], "lowBuckets":[..]}
  /info/price       -> {"price": <float USD>}
  /addresses/{a}/full-transactions?limit=N&resolve_previous_outpoints=light -> list of tx:
      transaction_id, block_time(ms), is_accepted, inputs[]|null (previous_outpoint_address,
      previous_outpoint_amount), outputs[] (amount sompi, script_public_key_address)

Watchlist: NO publicly sourced exchange addresses are shipped (none could be verified with a source URL).
Configure via env KASPA_WATCHLIST (comma list "addr" or "addr=label") or data/watchlist.json
([{"address","label","source"}]). Mock mode uses clearly labeled DEMO entries.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Optional

import httpx

from . import netutil
from .contracts import ChainPulse, WhaleEvent

ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = ROOT / "data" / "cache" / "onchain"
WATCHLIST_FILE = ROOT / "data" / "watchlist.json"
MAINNET_API = "https://api.kaspa.org"
TN10_API = "https://api-tn10.kaspa.org"
SOMPI = 100_000_000
TIMEOUT = 10.0
MIN_INTERVAL = 1.05          # <= 1 req/s per host
CACHE_TTL = {"hashrate": 60, "blockdag": 30, "fee": 30, "price": 60, "addr": 60}
UA = "sesamek-onchain/0.1 (read-only market intel; paper trading)"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_last_req: dict[str, float] = {}

# Clearly labeled demo entries (NOT real exchange addresses). Used in mock mode only.
# Mock mode never shows a mainnet-prefixed address: the demo whale is a fake non-mainnet placeholder.
DEMO_ADDR = "kaspatest:qdemo_watch"
DEMO_WATCHLIST = [{"address": DEMO_ADDR, "label": "DEMO whale (not a real address)", "source": "demo"}]
_throttle_lock = threading.Lock()

is_mock = netutil.is_mock


def _demo_txs() -> list[dict]:
    """Fixture whale txs re-addressed from the fixture's kaspa:qdemo_* to kaspatest:qdemo_* (mock display only)."""
    raw = json.dumps(_fixture().get("address_txs", []))
    return json.loads(raw.replace("kaspa:qdemo", "kaspatest:qdemo"))


def _fixture() -> dict:
    p = ROOT / "tests" / "fixtures" / "onchain_responses.json"
    try:
        return json.loads(p.read_text())
    except Exception:
        return {"hashrate": {"hashrate": 300000.0}, "blockdag": {"difficulty": 1.5e16, "virtualDaaScore": "600000000"},
                "fee": {"normalBuckets": [{"feerate": 100}]}, "price": {"price": 0.025}, "address_txs": []}


# ---- http with throttle + cache ------------------------------------------------
def _cache_path(key: str) -> Path:
    return CACHE_DIR / (re.sub(r"[^A-Za-z0-9_.-]", "_", key) + ".json")


def _cache_get(key: str, ttl: float):
    try:
        p = _cache_path(key)
        if time.time() - p.stat().st_mtime < ttl:
            return json.loads(p.read_text())
    except Exception:
        pass
    return None


def _cache_put(key: str, data) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _cache_path(key).write_text(json.dumps(data))
    except Exception:
        pass


def _get(base: str, path: str, params: Optional[dict] = None, http=None, ttl: float = 30, cache: bool = True):
    """GET json with per-host 1 req/s throttle, 10 s timeout, disk cache. Raises on failure."""
    key = (base.split("//")[-1] + path + ("?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items())) if params else ""))
    if cache:
        hit = _cache_get(key, ttl)
        if hit is not None:
            return hit
    host = base.split("//")[-1]
    own = http is None
    c = http or httpx.Client(timeout=TIMEOUT, headers={"User-Agent": UA})
    try:
        with _throttle_lock:                 # held across the wait: concurrent threads queue per process
            wait = MIN_INTERVAL - (time.time() - _last_req.get(host, 0))
            if wait > 0 and http is None:
                time.sleep(wait)
            _last_req[host] = time.time()
        r = c.get(base + path, params=params, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
    finally:
        if own:
            c.close()
    if cache:
        _cache_put(key, data)
    return data


# ---- macro pulse -----------------------------------------------------------------
def parse_pulse(hashrate: dict, blockdag: dict, fee: dict, price: dict, ts: Optional[int] = None) -> ChainPulse:
    nb = fee.get("normalBuckets") or [fee.get("priorityBucket") or {}]
    return {
        "hashrate": float(hashrate["hashrate"]) * 1e12,       # API unit is TH/s -> H/s
        "daa_score": int(blockdag["virtualDaaScore"]),
        "difficulty": float(blockdag["difficulty"]),
        "fee_estimate": float(nb[0].get("feerate", 0)),
        "price": float(price["price"]),
        "ts": int(ts if ts is not None else time.time()),
        "network": "mainnet-readonly-metrics",
    }


def fetch_chain_pulse(mock: Optional[bool] = None, http=None) -> ChainPulse:
    if is_mock(mock) and http is None:
        f = _fixture()
        p = parse_pulse(f["hashrate"], f["blockdag"], f["fee"], f["price"], ts=int(time.time()))
        p["network"] = "mock-fixture"          # fixture data, not a network read
        return p
    h = _get(MAINNET_API, "/info/hashrate", http=http, ttl=CACHE_TTL["hashrate"])
    b = _get(MAINNET_API, "/info/blockdag", http=http, ttl=CACHE_TTL["blockdag"])
    fe = _get(MAINNET_API, "/info/fee-estimate", http=http, ttl=CACHE_TTL["fee"])
    p = _get(MAINNET_API, "/info/price", http=http, ttl=CACHE_TTL["price"])
    return parse_pulse(h, b, fe, p)


# ---- watchlist ---------------------------------------------------------------------
def load_watchlist(mock: Optional[bool] = None) -> list[dict]:
    """env KASPA_WATCHLIST > data/watchlist.json > (mock: DEMO entries | live: empty)."""
    env = os.environ.get("KASPA_WATCHLIST", "").strip()
    if env:
        out = []
        for part in env.split(","):
            part = part.strip()
            if not part:
                continue
            a, _, lab = part.partition("=")
            out.append({"address": a.strip(), "label": lab.strip(), "source": "env"})
        return out[:10]
    try:
        d = json.loads(WATCHLIST_FILE.read_text())
        return [{"address": x["address"], "label": x.get("label", ""), "source": x.get("source", "")}
                for x in d if x.get("address")][:10]
    except Exception:
        pass
    return list(DEMO_WATCHLIST) if is_mock(mock) else []


def events_from_txs(address: str, label: str, txs: list[dict], min_kas: float) -> list[WhaleEvent]:
    """Net flow of `address` per tx (outputs to it minus resolved inputs from it) -> WhaleEvent if >= min_kas."""
    evs: list[WhaleEvent] = []
    for t in txs or []:
        recv = sum(int(o.get("amount", 0)) for o in (t.get("outputs") or []) if o.get("script_public_key_address") == address)
        sent = sum(int(i.get("previous_outpoint_amount") or 0) for i in (t.get("inputs") or [])
                   if i.get("previous_outpoint_address") == address)
        net = recv - sent
        kas = abs(net) / SOMPI
        if kas < min_kas or net == 0:
            continue
        bt = t.get("accepting_block_time") or t.get("block_time") or 0
        evs.append({"address": address, "label": label, "direction": "in" if net > 0 else "out",
                    "amount_kas": round(kas, 8), "txid": str(t.get("transaction_id", "")), "ts": int(bt // 1000)})
    return evs


def watch_whales(addresses: Optional[list[str]] = None, min_kas: float = 100000,
                 mock: Optional[bool] = None, http=None) -> list[WhaleEvent]:
    m = is_mock(mock) and http is None
    if addresses:
        wl = [{"address": a, "label": "", "source": "arg"} for a in addresses]
    else:
        wl = load_watchlist(mock)
    out: list[WhaleEvent] = []
    for w in wl[:10]:
        addr = w["address"]
        if m:
            txs = _demo_txs() if addr == DEMO_ADDR else []
        else:
            if not addr.startswith("kaspa:"):
                continue                        # mainnet read-only watchlist; never kaspatest here
            try:
                txs = _get(MAINNET_API, f"/addresses/{addr}/full-transactions",
                           {"limit": 5, "resolve_previous_outpoints": "light"}, http=http, ttl=CACHE_TTL["addr"])
            except Exception:
                continue
        out += events_from_txs(addr, w["label"], txs, min_kas)
    out.sort(key=lambda e: e["ts"], reverse=True)
    return out


def onchain_score(pulse: Optional[ChainPulse], whales: Optional[list[WhaleEvent]]) -> float:
    """Convenience -1..1 score for fusion: net whale flow out of exchanges is bullish is NOT assumed
    (labels unknown); only net accumulation (in) vs distribution (out) of watched addresses, scaled."""
    ins = sum(w["amount_kas"] for w in whales or [] if w["direction"] == "in")
    outs = sum(w["amount_kas"] for w in whales or [] if w["direction"] == "out")
    tot = ins + outs
    return 0.0 if tot <= 0 else max(-1.0, min(1.0, (ins - outs) / tot))


# ---- TN10 helper ----------------------------------------------------------------------
def verify_tn10_tx(txid: str, http=None, mock: Optional[bool] = None) -> Optional[dict]:
    """GET api-tn10.kaspa.org/transactions/{txid}. Returns normalized dict or None if unknown/invalid.
    Real fields (verified live): transaction_id, hash, payload(hex), block_hash(list), block_time(ms),
    is_accepted(bool), accepting_block_hash, accepting_block_blue_score, accepting_block_time, mass, version,
    inputs(null for coinbase), outputs[] {index, amount(sompi), script_public_key, script_public_key_address,
    script_public_key_type}. Unknown tx -> HTTP 404 {"detail":"Transaction not found"}.
    NOTE chain.py get_tx reads outputs[].script_public_key_address / amount / payload / is_accepted: all correct."""
    if not isinstance(txid, str) or not _HEX64.match(txid):
        return None
    if is_mock(mock) and http is None:
        return None
    try:
        j = _get(TN10_API, f"/transactions/{txid}", {"inputs": "true", "outputs": "true"}, http=http, cache=False)
    except Exception:
        return None
    outs = [{"addr": o.get("script_public_key_address", ""), "sompi": int(o.get("amount", 0))} for o in j.get("outputs") or []]
    try:
        payload = bytes.fromhex(j.get("payload") or "")
    except ValueError:
        payload = b""
    return {"txid": j.get("transaction_id", txid), "outputs": outs, "payload": payload,
            "accepted": bool(j.get("is_accepted")), "block_time_ms": j.get("block_time"),
            "accepting_block_hash": j.get("accepting_block_hash")}
