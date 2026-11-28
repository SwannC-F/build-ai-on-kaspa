"""Signal server: x402-style HTTP 402 on Kaspa + on-chain payment verification.
Accept iff: (1) challenge exists, unexpired, unused (atomic consume, txid unique); (2) tx visible on TN10 (mempool or
accepted when MIN_CONF=0); (3) outputs to payTo >= price; (4) tx payload == request_id; (5) kaspatest: addresses only."""
import asyncio
import base64
import hashlib
import json
import secrets
import time

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from .chain import valid_txid
from .config import SOMPI
from . import x402_compat as xc
from .market import build_signal

router = APIRouter()
PAID = ("orderbook", "volatility")
V1 = ("sentiment", "brief")                # M9: exactly two new paid endpoints, GET /v1/<name>
PAID_ALL = PAID + V1


def route(name):
    return f"/v1/{name}" if name in V1 else f"/signal/{name}"


def price_sompi(s, name):
    return int(round((s.v1_prices if name in V1 else s.prices)[name] * SOMPI))


def client_key(request):
    return request.client.host if request is not None and request.client else "?"


def make_challenge(sk, name, error=None, client=None):
    s = sk.s
    if error == "payment_pending":      # same X-PAYMENT, same request_id: no new challenge (would burn the rate budget)
        return JSONResponse({"error": "payment_pending", "retry_after_s": 3,
                             "hint": "tx not indexed yet; retry the SAME X-PAYMENT header"},
                            status_code=402, headers={"retry-after": "3"})
    if not sk.limiter.allow("challenge", client or "?", s.rl_challenge_per_min):
        return JSONResponse({"error": "rate_limited"}, status_code=429, headers={"retry-after": "60"})
    rid = "sk_" + secrets.token_hex(8)
    sompi = price_sompi(s, name)
    if not sk.store.new_challenge(rid, name, sompi, s.challenge_ttl):
        return JSONResponse({"error": "too_many_open_challenges"}, status_code=429, headers={"retry-after": "30"})
    body = {"x402Version": 1, "error": error or "payment_required",
            "accepts": [{"scheme": "exact", "network": "kaspa-testnet-10", "asset": "KAS",
                         "maxAmountRequired": str(sompi), "amountKAS": f"{sompi / SOMPI:g}", "payTo": s.server_addr,
                         "resource": route(name), "description": f"SESAME-K {name} " + ("intel" if name in V1 else "signal"),
                         "mimeType": "application/json",
                         "extra": {"request_id": rid, "payload_hex": rid.encode().hex(),
                                   "expires_at": int(time.time()) + s.challenge_ttl, "min_confirmations": s.min_conf}}]}
    hdr = {"payment-required": base64.b64encode(json.dumps(body).encode()).decode()}
    try:   # same challenge in the upstream kaspa-x402 v2 shape (informational: native settlement not implemented)
        hdr["payment-required-v2"] = xc.b64_json_encode(xc.render_payment_required(body))
    except xc.CompatError:
        pass
    return JSONResponse(body, status_code=402, headers=hdr)


def parse_payment(header: str):
    """X-PAYMENT = raw txid, or base64 JSON {"txid","request_id"}."""
    h = header.strip()
    try:
        j = json.loads(base64.b64decode(h, validate=True))
        if isinstance(j, dict) and j.get("txid"):
            return str(j["txid"]), j.get("request_id")
    except Exception:
        pass
    return h, None


def resolve_payment(x_payment, payment_signature):
    """(legacy_header | None, error_code | None). X-PAYMENT (ours) wins. PAYMENT-SIGNATURE is accepted in the legacy
    shape (txid / {"txid"}); a native upstream PaymentPayload is parsed and refused honestly: the server-side
    broadcast + Schnorr authorization path is NOT implemented (research/X402_ALIGNMENT.md)."""
    if x_payment:
        return x_payment, None
    if not payment_signature:
        return None, None
    try:
        p = xc.parse_payment_header(payment_signature)
    except xc.CompatError:
        return None, "payment_invalid"
    if p.native:
        return None, "payment_native_unsupported"
    return p.legacy_header(), None


async def fetch_tx(sk, txid, tries=6):
    """Poll for a tx. On testnet chain.get_tx itself enforces <= 1 REST request/s, so this is the whole budget."""
    for i in range(tries):
        tx = await sk.chain.get_tx(txid)
        if tx:
            return tx
        if i < tries - 1:
            await asyncio.sleep(0.05 if sk.s.mode == "mock" else 0.5)
    return None


async def verify_payment(sk, name, header, client=None):
    """Returns (ok, error_code, info)."""
    s = sk.s
    txid, claimed = parse_payment(header)
    if not valid_txid(txid, s.mode):                 # strict format BEFORE any lookup (no URL/path steering)
        return False, "payment_invalid", {}
    if claimed is not None and not isinstance(claimed, str):
        return False, "payment_invalid", {}
    if sk.store.txid_seen(txid):
        return False, "payment_replayed", {}
    if not sk.limiter.allow("verify", client or "?", s.rl_verify_per_min):
        return False, "rate_limited", {}
    tx = await fetch_tx(sk, txid, 1 if s.mode == "mock" else 30)
    if not tx:
        # testnet: a well-formed txid not indexed yet (REST lag 6-15 s) is pending, not invalid: the agent retries the SAME header
        return False, ("payment_invalid" if s.mode == "mock" else "payment_pending"), {}
    payload = tx["payload"].decode("utf-8", "ignore")
    rid = payload
    if claimed and claimed != payload:
        return False, "payment_wrong_payload", {}
    ch = sk.store.get_challenge(rid)
    if not ch or ch["resource"] != name:
        return False, "payment_wrong_payload", {}
    if ch["used"]:
        return False, "payment_replayed", {}
    if ch["expires"] < time.time():
        return False, "payment_expired", {}
    for o in tx["outputs"]:
        if o["addr"].startswith("kaspa:"):
            return False, "payment_invalid", {}          # mainnet address anywhere: hard refuse
    paid = sum(o["sompi"] for o in tx["outputs"] if o["addr"] == s.server_addr)
    if paid < ch["sompi"]:
        return False, "payment_underpaid", {}
    if s.min_conf > 0 and not tx["accepted"]:
        return False, "payment_invalid", {"pending": True}
    if not sk.store.consume(rid, txid):
        return False, "payment_replayed", {}
    return True, None, {"request_id": rid, "txid": txid, "sompi": paid, "accepted": tx["accepted"]}


async def serve_signal(sk, name, x_payment, symbol=None, client=None):
    t0 = time.time()
    if symbol is not None and symbol.upper() != sk.s.symbol.upper():
        return JSONResponse({"error": "unsupported_symbol", "supported": [sk.s.symbol]}, status_code=400)
    if name in PAID and not x_payment:
        return make_challenge(sk, name, client=client)
    if name in PAID:
        ok, err, info = await verify_payment(sk, name, x_payment, client)
        if not ok:
            return make_challenge(sk, name, err, client)
        ms = int((time.time() - t0) * 1000)
        sk.store.add_payment(info["txid"], info["request_id"], name, info["sompi"], ms, sk.s.mode, info["accepted"])
        sk.store.emit("payment", {"txid": info["txid"], "request_id": info["request_id"], "signal": name,
                                  "kas": info["sompi"] / SOMPI, "verify_ms": ms, "accepted": info["accepted"],
                                  "url": sk.s.explorer_tx(info["txid"]), "mode": sk.s.mode})
    candles, src = await sk.market.candles()
    sig = build_signal(name, candles)
    out = {"signal_name": name, "symbol": sk.s.symbol, "ts": int(time.time()), "data": sig, "source": src}
    if name in PAID:
        out["paid"] = {"txid": info["txid"], "request_id": info["request_id"], "mode": sk.s.mode,
                       "status": "confirmed" if info["accepted"] else "mempool"}
        out["signature"] = hashlib.sha256((info["request_id"] + json.dumps(sig, sort_keys=True)).encode()).hexdigest()
    sk.store.emit("signal", {"name": name, "data": sig, "source": src})
    return JSONResponse(out)


@router.get("/signal/quote")
async def quote(request: Request):
    sk = request.app.state.sk
    return {"network": "kaspa-testnet-10", "payTo": sk.s.server_addr,
            "signals": {"ticker": {"kas": 0}, **{n: {"kas": sk.s.prices[n]} for n in PAID}},
            "v1": {n: {"kas": sk.s.v1_prices[n], "path": route(n)} for n in V1}}


@router.get("/signal/{name}")
async def signal_named(name: str, request: Request, x_payment: str | None = Header(default=None),
                       symbol: str | None = None, payment_signature: str | None = Header(default=None)):
    if name not in PAID and name != "ticker":
        return JSONResponse({"error": "unknown_signal"}, status_code=404)
    x_payment, perr = resolve_payment(x_payment, payment_signature)
    if perr and name in PAID:
        return make_challenge(request.app.state.sk, name, perr, client_key(request))
    return await serve_signal(request.app.state.sk, name, x_payment, symbol, client_key(request))


@router.get("/signal")
async def signal_default(request: Request, x_payment: str | None = Header(default=None),
                         symbol: str | None = None, name: str = "orderbook",
                         payment_signature: str | None = Header(default=None)):
    if name not in PAID and name != "ticker":
        return JSONResponse({"error": "unknown_signal"}, status_code=404)
    x_payment, perr = resolve_payment(x_payment, payment_signature)
    if perr and name in PAID:
        return make_challenge(request.app.state.sk, name, perr, client_key(request))
    return await serve_signal(request.app.state.sk, name, x_payment, symbol, client_key(request))


async def serve_v1(sk, name, x_payment, client=None):
    """Paid intel endpoints. Same 402 machinery as /signal/*: challenge -> pay on TN10 -> X-PAYMENT: txid -> 200."""
    t0 = time.time()
    if not x_payment:
        return make_challenge(sk, name, client=client)
    ok, err, info = await verify_payment(sk, name, x_payment, client)
    if not ok:
        return make_challenge(sk, name, err, client)
    ms = int((time.time() - t0) * 1000)
    sk.store.add_payment(info["txid"], info["request_id"], name, info["sompi"], ms, sk.s.mode, info["accepted"])
    sk.store.emit("payment", {"txid": info["txid"], "request_id": info["request_id"], "signal": name,
                              "kas": info["sompi"] / SOMPI, "verify_ms": ms, "accepted": info["accepted"],
                              "url": sk.s.explorer_tx(info["txid"]), "mode": sk.s.mode})
    unlock_ms = int((time.time() - t0) * 1000)      # payment -> access verdict, measured before any LLM explanation
    await sk.collectors.ensure()
    col = sk.collectors
    if name == "sentiment":
        data = {"sentiment": col.sentiment, "headlines": [{k: h[k] for k in ("id", "source", "title", "url", "published_ts")}
                                                          for h in col.headlines()]}
    else:
        expl = await sk.llm.explain_brief(col.signal(), col.sentiment)
        data = col.brief(expl)
    out = {"signal_name": name, "symbol": sk.s.symbol, "ts": int(time.time()), "data": data,
           "source": "mock" if col.mock else "live",
           "paid": {"txid": info["txid"], "request_id": info["request_id"], "mode": sk.s.mode,
                    "status": "confirmed" if info["accepted"] else "mempool"}}
    out["signature"] = hashlib.sha256((info["request_id"] + json.dumps(data, sort_keys=True, default=str)).encode()).hexdigest()
    sk.store.emit("signal", {"name": name, "source": out["source"]})
    return JSONResponse(out, headers={"x-sk-unlock-ms": str(unlock_ms)})


@router.get("/v1/sentiment")
async def v1_sentiment(request: Request, x_payment: str | None = Header(default=None),
                 payment_signature: str | None = Header(default=None)):
    x_payment, perr = resolve_payment(x_payment, payment_signature)
    if perr:
        return make_challenge(request.app.state.sk, "sentiment", perr, client_key(request))
    return await serve_v1(request.app.state.sk, "sentiment", x_payment, client_key(request))


@router.get("/v1/brief")
async def v1_brief(request: Request, x_payment: str | None = Header(default=None),
                 payment_signature: str | None = Header(default=None)):
    x_payment, perr = resolve_payment(x_payment, payment_signature)
    if perr:
        return make_challenge(request.app.state.sk, "brief", perr, client_key(request))
    return await serve_v1(request.app.state.sk, "brief", x_payment, client_key(request))
