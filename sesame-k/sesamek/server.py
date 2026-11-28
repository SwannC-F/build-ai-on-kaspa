"""Signal server: x402-style HTTP 402 on Kaspa + on-chain payment verification.
Accept iff: (1) challenge exists, unexpired, unused (atomic consume, txid unique); (2) tx visible on TN10 (mempool or
accepted when MIN_CONF=0); (3) outputs to payTo >= price; (4) tx payload == request_id; (5) kaspatest: addresses only."""
import asyncio
import hashlib
import json
import time

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from .chain import valid_txid
from .config import DYN_FRESH_MULT, DYN_FRESH_S, MIN_TESTNET_PRICE_KAS, SOMPI
from kaspa402 import core
from .market import build_signal

router = APIRouter()
PAID = ("orderbook", "volatility")
V1 = ("sentiment", "brief", "funding")    # paid intel endpoints, GET /v1/<name>
PAID_ALL = PAID + V1


def route(name):
    return f"/v1/{name}" if name in V1 else f"/signal/{name}"


def freshest_age_s(col):
    """Age in seconds of the newest headline the collectors hold, None when there is none."""
    try:
        ts = max(int(h["published_ts"]) for h in col.headlines(5))
    except (ValueError, KeyError, TypeError):
        return None
    return max(0, time.time() - ts)


def price_kas(s, name, col=None):
    """Current price in KAS. PRICE_MODE=dynamic: the brief costs +20% while the freshest headline is < 10 min old;
    never below the KIP-9 floor (0.15 KAS). Everything else is the static config price."""
    base = (s.v1_prices if name in V1 else s.prices)[name]
    if name == "brief" and getattr(s, "price_mode", "static") == "dynamic":
        age = freshest_age_s(col) if col is not None else None
        if age is not None and age < DYN_FRESH_S:
            base = base * DYN_FRESH_MULT
        base = max(base, MIN_TESTNET_PRICE_KAS)
    return round(base, 8)


def price_info(s, name, col=None):
    """What the 402 / menu shows next to the price."""
    kas = price_kas(s, name, col)
    base = (s.v1_prices if name in V1 else s.prices)[name]
    dyn = name == "brief" and getattr(s, "price_mode", "static") == "dynamic"
    return {"kas": kas, "mode": "dynamic" if dyn else "static", "base_kas": base,
            "fresh": bool(dyn and kas > base + 1e-12)}


def price_sompi(s, name, col=None):
    return int(round(price_kas(s, name, col) * SOMPI))


def client_key(request):
    return request.client.host if request is not None and request.client else "?"


def make_challenge(sk, name, error=None, client=None):
    pi = price_info(sk.s, name, sk.collectors)
    r = core.build_challenge(sk, name, int(round(pi["kas"] * SOMPI)), resource=route(name), error=error, client=client,
                             description=f"SESAME-K {name} " + ("intel" if name in V1 else "signal"))
    if pi["mode"] == "dynamic":     # show the live price logic in the 402 (body amount is already the current price)
        r.headers["x-sk-price-mode"] = "dynamic"
        r.headers["x-sk-price-base-kas"] = f"{pi['base_kas']:g}"
        r.headers["x-sk-price-fresh"] = "1" if pi["fresh"] else "0"
    return r


parse_payment = core.parse_payment
NATIVE = "native:"      # marker: PAYMENT-SIGNATURE carrying a client-signed tx (kaspa-x402 native path, x402_native.py)


def resolve_payment(x_payment, payment_signature):
    """core.resolve_payment, except a native upstream payload is routed to x402_native instead of refused."""
    if not x_payment and payment_signature:
        try:
            if core.xc.parse_payment_header(payment_signature).native:
                return NATIVE + payment_signature.strip(), None
        except core.xc.CompatError:
            pass
    return core.resolve_payment(x_payment, payment_signature)


async def fetch_tx(sk, txid, tries=6):
    return await core.fetch_tx(sk, txid, tries)


async def verify_payment(sk, name, header, client=None):
    """Returns (ok, error_code, info). Logic lives in kaspa402.core; fetch_tx/valid_txid are resolved here at call time."""
    if header.startswith(NATIVE):
        from . import x402_native
        return await x402_native.settle(sk, name, header[len(NATIVE):], resource_path=route(name), client=client)
    return await core.verify_payment(sk, name, header, client, fetch=fetch_tx, valid=valid_txid)


def pay_headers(info):
    return {"payment-response": info["native_response"]} if info.get("native_response") else None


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
    return JSONResponse(out, headers=pay_headers(info) if name in PAID else None)


@router.get("/signal/quote")
async def quote(request: Request):
    sk = request.app.state.sk
    return {"network": "kaspa-testnet-10", "payTo": sk.s.server_addr,
            "signals": {"ticker": {"kas": 0}, **{n: {"kas": sk.s.prices[n]} for n in PAID}},
            "v1": {n: {"kas": price_kas(sk.s, n, sk.collectors), "path": route(n)} for n in V1},
            "price_mode": sk.s.price_mode}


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
    if name == "funding":
        from .intel import funding as fund
        data = await asyncio.to_thread(fund.get_funding, col.mock)
    elif name == "sentiment":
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
    return JSONResponse(out, headers={"x-sk-unlock-ms": str(unlock_ms), **(pay_headers(info) or {})})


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


@router.get("/v1/funding")
async def v1_funding(request: Request, x_payment: str | None = Header(default=None),
                     payment_signature: str | None = Header(default=None)):
    x_payment, perr = resolve_payment(x_payment, payment_signature)
    if perr:
        return make_challenge(request.app.state.sk, "funding", perr, client_key(request))
    return await serve_v1(request.app.state.sk, "funding", x_payment, client_key(request))
