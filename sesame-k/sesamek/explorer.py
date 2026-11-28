"""Local read-only block explorer for Kaspa TESTNET-10 (proofs of the demo, without the public explorer).

Endpoints (all GET, all read-only):
  /api/explorer/tx/{txid}      tx via api-tn10 + decoded SESAME-K payload + role of our addresses
  /api/explorer/address/{addr} balance + last 20 txs (kaspatest: only)
  /api/explorer/proofs         pitch/txids-tn10.txt parsed into groups (L1 txs + L2 external links)
  /api/explorer/dag            /info/blockdag header (DAA score)
Safety: every id is validated with a strict regex before it is put in an upstream URL; mainnet (kaspa:) is refused;
responses are cached 30 s; upstream calls are throttled to 2/s with timeouts. Mock mode serves fixtures (offline).
Only PUBLIC address fields are read from settings/.env (never a key)."""
import asyncio
import re
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request

from .config import ROOT, read_env_file

router = APIRouter()

REST = "https://api-tn10.kaspa.org"
PROOFS_FILE = ROOT / "pitch" / "txids-tn10.txt"
TXID = re.compile(r"^[0-9a-f]{64}$")
ADDR = re.compile(r"^kaspatest:[a-z0-9]{40,100}$")
SOMPI = 100_000_000
CACHE_TTL = 30.0
MIN_GAP = 0.5            # 2 upstream requests/s max
TIMEOUT = 8.0
EXT_HOSTS = ("explorer-tn10.kaspa.org", "explorer.galleon-testnet.igralabs.com")

_cache: dict = {}
_last = [0.0]
_locks: dict = {}


def valid_txid(t) -> bool:
    return isinstance(t, str) and bool(TXID.match(t))


def valid_addr(a) -> bool:
    return isinstance(a, str) and bool(ADDR.match(a))


# ------------------------------------------------------------------ payload decoding
def decode_payload(hexs) -> dict:
    """Hex payload -> {kind, label, detail, hex, ascii}. Pure, offline."""
    hexs = hexs or ""
    try:
        b = bytes.fromhex(hexs)
    except ValueError:
        b = b""
    out = {"hex": hexs, "kind": "none" if not b else "raw", "label": "" if not b else "payload brut", "detail": {}, "ascii": ""}
    if not b:
        return out
    if all(32 <= c < 127 for c in b):
        out["ascii"] = b.decode("ascii")
    if b[:3] == b"SK1" and len(b) == 35:
        out.update(kind="sk1", label="ancrage track record", detail={"merkle_root": b[3:].hex()})
    elif b[:4] in (b"SKV1", b"SKV0", b"SKV2") and len(b) == 36:
        act = {b"SKV1": "grant", b"SKV0": "revoke", b"SKV2": "sweep"}[b[:4]]
        out.update(kind="skv_" + act, label="mandat vault (grant/revoke/sweep)",
                   detail={"action": act, "policy_hash": b[4:].hex(), "magic": b[:4].decode()})
    elif b[:4] == b"SKC1" and len(b) == 58:
        out.update(kind="skc1", label="provenance token SKC (L1↔L2)",
                   detail={"chain_id": int.from_bytes(b[4:6], "big"), "contract": "0x" + b[6:26].hex(), "code_hash": b[26:].hex()})
    elif out["ascii"].startswith("sk_") and len(out["ascii"]) <= 64:
        out.update(kind="x402", label="paiement x402 (request_id)", detail={"request_id": out["ascii"]})
    return out


# ------------------------------------------------------------------ roles
def known_roles(settings=None) -> dict:
    """addr -> role label. PUBLIC address fields only (settings + .env VAULT_ADDR*, proofs file vault line)."""
    roles = {}

    def add(a, r):
        if valid_addr(a) and a not in roles:
            roles[a] = r
    if settings is not None:
        add(getattr(settings, "agent_addr", ""), "agent SESAME-K")
        sa = getattr(settings, "server_addr", "")
        add(sa, "serveur SESAME-K (payTo)")
    env = read_env_file()
    for k in ("VAULT_ADDR", "VAULT_ADDRESS", "VAULT_HUMAN_ADDR"):
        add(env.get(k, ""), "coffre humain (vault)")
    try:
        for p in parse_proofs():
            if p["kind"] == "l1_addr" and "vault" in p["label"].lower():
                add(p["id"], "coffre humain (vault)")
    except Exception:  # noqa: BLE001
        pass
    return roles


# ------------------------------------------------------------------ proofs parsing
GROUPS = [("x402", "Paiements x402"), ("anchor", "Ancrages track record"), ("vault", "Coffre humain / IA"),
          ("multi", "Multi-fournisseurs"), ("native", "x402 natif"), ("skc", "Token SKC (L2 Igra)"), ("other", "Autres")]
_URL_TX = re.compile(r"/txs/([0-9a-f]{64})")
_URL_ADDR = re.compile(r"/addresses/(kaspatest:[a-z0-9]+)")
_URL_L2 = re.compile(r"(https://explorer\.galleon-testnet\.igralabs\.com/(tx|address)/(0x[0-9a-fA-F]+))")


def _group(section: str, label: str) -> str:
    s, l = section.lower(), label.lower()
    if "l2" in s or "skc" in s:
        return "skc"
    if "vault" in s or "vault" in l:
        return "vault"
    if "multi-provider" in s or l.startswith("multi-provider"):
        return "multi"
    if "native" in s or "native" in l:
        return "native"
    if "anchor" in l or "ancrage" in l:
        return "anchor"
    if "faucet" in l:
        return "other"
    return "x402"


def parse_proofs(path=None) -> list:
    p = Path(path) if path else PROOFS_FILE
    items, section = [], ""
    if not p.is_file():
        return items
    for raw in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            m = re.match(r"#\s*-{2,}\s*(.*?)\s*-{0,}\s*$", line)
            if m and m.group(1):
                section = m.group(1)
            continue
        m2 = _URL_L2.search(line)
        if m2:
            ident = m2.group(3)
            kind = "l2_tx" if m2.group(2) == "tx" else "l2_addr"
            if (kind == "l2_tx" and not re.fullmatch(r"0x[0-9a-fA-F]{64}", ident)) or \
               (kind == "l2_addr" and not re.fullmatch(r"0x[0-9a-fA-F]{40}", ident)):
                continue
            label = line[:line.index(ident)].strip()
            items.append({"id": ident, "kind": kind, "label": label, "section": section, "group": "skc", "url": m2.group(1),
                          "external": True})
            continue
        m = _URL_TX.search(line)
        kind = "l1_tx"
        if not m:
            m = _URL_ADDR.search(line)
            kind = "l1_addr"
        if not m:
            continue
        ident = m.group(1)
        label = line[:line.index(ident)].strip() if ident in line else line
        items.append({"id": ident, "kind": kind, "label": label, "section": section, "group": _group(section, label)})
    return items


# ------------------------------------------------------------------ upstream (cache + throttle)
def _lock_for_loop():
    loop = asyncio.get_running_loop()
    lk = _locks.get(id(loop))
    if lk is None:
        lk = _locks.clear() or _locks.setdefault(id(loop), asyncio.Lock())
    return lk


async def _upstream(path: str):
    """GET REST+path (path is built only from validated ids by the callers). Cached 30 s, throttled to 2/s."""
    now = time.monotonic()
    hit = _cache.get(path)
    if hit and now - hit[0] < CACHE_TTL:
        return hit[1]
    async with _lock_for_loop():
        hit = _cache.get(path)
        if hit and time.monotonic() - hit[0] < CACHE_TTL:
            return hit[1]
        gap = MIN_GAP - (time.monotonic() - _last[0])
        if gap > 0:
            await asyncio.sleep(gap)
        _last[0] = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as c:
                r = await c.get(REST + path)
        except httpx.HTTPError:
            raise HTTPException(502, "api-tn10 injoignable")
    if r.status_code == 404:
        val = None
    elif r.status_code != 200:
        raise HTTPException(502, f"api-tn10 a répondu {r.status_code}")
    else:
        try:
            val = r.json()
        except ValueError:
            raise HTTPException(502, "réponse api-tn10 illisible")
    _cache[path] = (time.monotonic(), val)
    if len(_cache) > 500:
        for k in sorted(_cache, key=lambda k: _cache[k][0])[:250]:
            _cache.pop(k, None)
    return val


# ------------------------------------------------------------------ fixtures (mock mode)
MOCK_AGENT = "kaspatest:qmockagent0000000000000000000000000000000000000000000000agent"
MOCK_SERVER = "kaspatest:qmockserver00000000000000000000000000000000000000000000server"
MOCK_TX = "a" * 64
MOCK_ANCHOR = "b" * 64
MOCK_VAULT = "c" * 64


def _mock_tx(txid, payload_hex, to=MOCK_SERVER, kas=0.25):
    return {"transaction_id": txid, "payload": payload_hex, "is_accepted": True, "block_time": 1795861447001,
            "block_hash": ["d" * 64], "accepting_block_hash": "e" * 64,
            "inputs": [{"previous_outpoint_hash": "f" * 64, "previous_outpoint_index": "0",
                        "previous_outpoint_address": MOCK_AGENT, "previous_outpoint_amount": 1000 * SOMPI}],
            "outputs": [{"index": 0, "amount": int(kas * SOMPI), "script_public_key_address": to},
                        {"index": 1, "amount": 999 * SOMPI, "script_public_key_address": MOCK_AGENT}]}


MOCK_TXS = {
    MOCK_TX: _mock_tx(MOCK_TX, b"sk_mockrequest0001".hex()),
    MOCK_ANCHOR: _mock_tx(MOCK_ANCHOR, (b"SK1" + bytes.fromhex("11" * 32)).hex(), MOCK_AGENT, 0.2),
    MOCK_VAULT: _mock_tx(MOCK_VAULT, (b"SKV1" + bytes.fromhex("22" * 32)).hex(), MOCK_AGENT, 2),
}


async def _get(path: str, mock: bool):
    if not mock:
        return await _upstream(path)
    m = re.fullmatch(r"/transactions/([0-9a-f]{64})", path)
    if m:
        return MOCK_TXS.get(m.group(1))
    if path.endswith("/balance"):
        return {"address": MOCK_AGENT, "balance": 1000 * SOMPI}
    if "/full-transactions" in path:
        return list(MOCK_TXS.values())
    if path == "/info/blockdag":
        return {"networkName": "kaspa-testnet-10", "virtualDaaScore": "604396941", "blockCount": "1", "headerCount": "1",
                "difficulty": 1.0, "tipHashes": ["d" * 64]}
    return None


# ------------------------------------------------------------------ summaries
def _kas(n):
    return round(int(n or 0) / SOMPI, 8)


def summarize(raw: dict, roles: dict, resolved: dict | None = None) -> dict:
    resolved = resolved or {}
    outs = []
    for o in raw.get("outputs") or []:
        a = o.get("script_public_key_address") or ""
        outs.append({"index": o.get("index"), "address": a, "kas": _kas(o.get("amount")), "role": roles.get(a)})
    ins = []
    for i, x in enumerate(raw.get("inputs") or []):
        a = x.get("previous_outpoint_address") or resolved.get(i, {}).get("address")
        amt = x.get("previous_outpoint_amount")
        amt = amt if amt is not None else resolved.get(i, {}).get("amount")
        ins.append({"prev_txid": x.get("previous_outpoint_hash"), "address": a, "kas": _kas(amt) if amt is not None else None,
                    "role": roles.get(a) if a else None})
    pl = decode_payload(raw.get("payload"))
    bt = raw.get("block_time")
    return {"txid": raw.get("transaction_id"), "accepted": bool(raw.get("is_accepted")), "block_time": bt,
            "block_time_iso": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(bt / 1000)) if bt else None,
            "block_hashes": raw.get("block_hash") or [], "accepting_block_hash": raw.get("accepting_block_hash"),
            "mass": raw.get("mass"), "inputs": ins, "outputs": outs, "payload": pl,
            "roles": sorted({r for r in [*(o["role"] for o in outs), *(i["role"] for i in ins)] if r})}


def _ctx(request: Request):
    sk = getattr(request.app.state, "sk", None)
    s = getattr(sk, "s", None)
    return s, (s is None or s.mode != "testnet")


# ------------------------------------------------------------------ routes
@router.get("/api/explorer/tx/{txid}")
async def explorer_tx(txid: str, request: Request):
    if not valid_txid(txid):
        raise HTTPException(422, "txid invalide : 64 caractères hexadécimaux minuscules attendus")
    s, mock = _ctx(request)
    raw = await _get(f"/transactions/{txid}", mock)
    if not raw:
        raise HTTPException(404, "transaction introuvable (peut-être pas encore indexée)")
    resolved = {}
    for i, x in enumerate((raw.get("inputs") or [])[:3]):
        prev, idx = x.get("previous_outpoint_hash"), str(x.get("previous_outpoint_index", ""))
        if x.get("previous_outpoint_address") or not valid_txid(prev) or not idx.isdigit():
            continue
        try:
            p = await _get(f"/transactions/{prev}", mock)
            o = next((o for o in (p or {}).get("outputs", []) if str(o.get("index")) == idx), None)
            if o:
                resolved[i] = {"address": o.get("script_public_key_address"), "amount": o.get("amount")}
        except HTTPException:
            pass
    return {"network": "kaspa-testnet-10", "mock": mock, **summarize(raw, known_roles(s), resolved)}


@router.get("/api/explorer/address/{addr}")
async def explorer_address(addr: str, request: Request):
    if addr.startswith("kaspa:"):
        raise HTTPException(400, "adresse mainnet refusée : testnet-10 (kaspatest:) uniquement")
    if not valid_addr(addr):
        raise HTTPException(422, "adresse invalide : kaspatest:… attendue")
    s, mock = _ctx(request)
    roles = known_roles(s)
    bal = await _get(f"/addresses/{addr}/balance", mock)
    txs = await _get(f"/addresses/{addr}/full-transactions?limit=20", mock) or []
    sums = [summarize(t, roles) for t in txs[:20]]
    return {"network": "kaspa-testnet-10", "mock": mock, "address": addr, "role": roles.get(addr),
            "balance_sompi": int((bal or {}).get("balance", 0)), "balance_kas": _kas((bal or {}).get("balance", 0)),
            "txs": sums}


@router.get("/api/explorer/proofs")
async def explorer_proofs():
    items = parse_proofs()
    for it in items:
        it["public_url"] = it.get("url") or (f"https://explorer-tn10.kaspa.org/txs/{it['id']}" if it["kind"] == "l1_tx"
                                              else f"https://explorer-tn10.kaspa.org/addresses/{it['id']}")
    groups = [{"key": k, "title": t, "items": [i for i in items if i["group"] == k]} for k, t in GROUPS]
    return {"network": "kaspa-testnet-10", "count": len(items), "groups": [g for g in groups if g["items"]]}


@router.get("/api/explorer/dag")
async def explorer_dag(request: Request):
    s, mock = _ctx(request)
    d = await _get("/info/blockdag", mock)
    if not d:
        raise HTTPException(502, "api-tn10 : pas d'info DAG")
    return {"network": d.get("networkName", "kaspa-testnet-10"), "mock": mock, "daa_score": int(d.get("virtualDaaScore", 0)),
            "block_count": int(d.get("blockCount", 0)), "header_count": int(d.get("headerCount", 0)),
            "difficulty": d.get("difficulty"), "tips": (d.get("tipHashes") or [])[:4],
            "past_median_time": d.get("pastMedianTime")}
