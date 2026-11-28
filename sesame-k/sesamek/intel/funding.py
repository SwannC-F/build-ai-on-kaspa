"""KAS perpetual funding rate + open interest from public, key-less REST (Bybit v5, fallback Binance futures).
Offline by default (mock fixture) unless KASPA_MODE != mock or mock=False. 60 s cache, 1 req/s throttle."""
from __future__ import annotations

import threading
import time
from typing import Any, Optional

import httpx

from .netutil import is_mock

CACHE_TTL = 60.0
MIN_INTERVAL = 1.0
_lock = threading.Lock()
_cache: dict[str, Any] = {"ts": 0.0, "val": None}
_last_req = [0.0]

MOCK = {"funding_rate": 0.00003524, "next_funding_time": 1795867200000, "open_interest": 173490520.0,
        "exchange": "mock", "ts": 1795867185}


def explain_fr(rate: float, oi: Optional[float] = None) -> str:
    pct = rate * 100
    if rate > 0.0003:
        s = f"Funding {pct:+.4f}% : longs surchargés, les longs paient les shorts (risque de squeeze baissier)."
    elif rate < -0.0003:
        s = f"Funding {pct:+.4f}% : shorts surchargés, les shorts paient les longs (risque de short squeeze)."
    else:
        s = f"Funding {pct:+.4f}% : marché équilibré, pas de biais marqué entre longs et shorts."
    if oi:
        s += f" Open interest {oi:,.0f} KAS."
    return s


def _get(client: httpx.Client, url: str, params: dict) -> dict:
    with _lock:  # 1 req/s throttle, global
        wait = MIN_INTERVAL - (time.monotonic() - _last_req[0])
        if wait > 0:
            time.sleep(wait)
        _last_req[0] = time.monotonic()
    r = client.get(url, params=params)
    r.raise_for_status()
    return r.json()


def parse_bybit(d: dict) -> dict:
    t = d["result"]["list"][0]
    return {"funding_rate": float(t["fundingRate"]), "next_funding_time": int(t["nextFundingTime"]),
            "open_interest": float(t["openInterest"]), "exchange": "bybit", "ts": int(d.get("time", 0)) // 1000}


def parse_binance(prem: dict, oi: dict) -> dict:
    return {"funding_rate": float(prem["lastFundingRate"]), "next_funding_time": int(prem["nextFundingTime"]),
            "open_interest": float(oi["openInterest"]), "exchange": "binance", "ts": int(prem.get("time", 0)) // 1000}


def get_funding(mock: Optional[bool] = None, client: Optional[httpx.Client] = None, use_cache: bool = True) -> dict:
    if is_mock(mock):
        out = dict(MOCK)
    else:
        now = time.time()
        if use_cache and _cache["val"] and now - _cache["ts"] < CACHE_TTL:
            return dict(_cache["val"])
        own = client is None
        c = client or httpx.Client(timeout=8)
        try:
            try:
                out = parse_bybit(_get(c, "https://api.bybit.com/v5/market/tickers", {"category": "linear", "symbol": "KASUSDT"}))
            except Exception:
                p = _get(c, "https://fapi.binance.com/fapi/v1/premiumIndex", {"symbol": "KASUSDT"})
                o = _get(c, "https://fapi.binance.com/fapi/v1/openInterest", {"symbol": "KASUSDT"})
                out = parse_binance(p, o)
        finally:
            if own:
                c.close()
        _cache.update(ts=now, val=dict(out))
    out["explanation_fr"] = explain_fr(out["funding_rate"], out["open_interest"])
    return out


if __name__ == "__main__":
    print(get_funding(mock=False))
