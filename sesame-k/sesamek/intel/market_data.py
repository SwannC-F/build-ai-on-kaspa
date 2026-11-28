"""M3 market data: KAS/USDT spot OHLCV + ticker/spread from public no-key REST.

KAS spot is NOT on Binance spot. Fallback order (all verified live 2026-11-28 from this host):
mexc -> gate -> kucoin -> bybit -> kraken (kraken quotes KASUSD, not USDT; flagged in snapshot).
Public endpoints only, no keys, <=1 req/s per host, 10 s timeout, disk cache, offline MOCK mode.
Paper trading only. Adapter over sesamek/market.py (Market-compatible async class below).
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import httpx

from sesamek.market import synthetic_candles

from . import netutil

ROOT = Path(__file__).resolve().parent.parent.parent
CACHE_DIR = ROOT / "data" / "cache" / "market"
FIXTURE_DIR = ROOT / "tests" / "fixtures"
TIMEOUT = 10.0
MIN_INTERVAL = 1.0  # seconds between requests to the same host
ORDER = ["mexc", "gate", "kucoin", "bybit", "kraken"]
STEP = {"1m": 60, "5m": 300, "1h": 3600, "1d": 86400}
TTL = {"1m": 30, "5m": 60, "1h": 300, "1d": 900}  # live snapshot cache seconds
HISTORY_TTL = 3600
UA = {"User-Agent": "sesamek-paper/0.1 (public REST, no keys)"}

_last_req: dict[str, float] = {}


_mock_on = netutil.is_mock
_throttle_lock = threading.Lock()


def _get(http: httpx.Client, url: str, params: dict):
    host = httpx.URL(url).host
    with _throttle_lock:                      # held across the wait: concurrent threads queue
        wait = MIN_INTERVAL - (time.monotonic() - _last_req.get(host, -1e9))
        if wait > 0:
            time.sleep(wait)
        _last_req[host] = time.monotonic()
    r = http.get(url, params=params, headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def _c(t, o, h, l, c, v) -> dict:
    return {"t": int(t), "o": float(o), "h": float(h), "l": float(l), "c": float(c), "v": float(v)}


def _pair(symbol: str, sep: str = "", quote: Optional[str] = None) -> str:
    base = symbol[:-4] if symbol.endswith("USDT") else symbol[:-3]
    q = quote or ("USDT" if symbol.endswith("USDT") else symbol[-3:])
    return f"{base}{sep}{q}"


def _spread(bid: float, ask: float) -> float:
    mid = (bid + ask) / 2
    return round((ask - bid) / mid * 1e4, 3) if mid > 0 else 0.0


# ---- per-exchange parsers (pure, testable with fixtures) -------------------
def parse_mexc(rows) -> list:
    return [_c(r[0] // 1000, r[1], r[2], r[3], r[4], r[5]) for r in rows]


def parse_gate(rows) -> list:  # [t, quote_vol, close, high, low, open, base_vol, closed]
    return [_c(r[0], r[5], r[3], r[4], r[2], r[6]) for r in rows]


def parse_kucoin(data) -> list:  # [t, open, close, high, low, vol, turnover], newest first
    return sorted((_c(r[0], r[1], r[3], r[4], r[2], r[5]) for r in data["data"]), key=lambda x: x["t"])


def parse_bybit(data) -> list:  # newest first
    return sorted((_c(int(r[0]) // 1000, r[1], r[2], r[3], r[4], r[5]) for r in data["result"]["list"]),
                  key=lambda x: x["t"])


def parse_kraken(data) -> list:
    res = data["result"]
    key = next(k for k in res if k != "last")
    return [_c(r[0], r[1], r[2], r[3], r[4], r[6]) for r in res[key]]


def _tk(bid, ask, last) -> dict:
    bid, ask, last = float(bid), float(ask), float(last)
    return {"bid": bid, "ask": ask, "last": last, "spread_bps": _spread(bid, ask)}


# ---- exchange fetchers: (http, symbol, interval, limit, end_ts|None) -> ascending candles
def _mexc_candles(http, symbol, interval, limit, end_ts=None):
    iv = {"1m": "1m", "5m": "5m", "1h": "60m", "1d": "1d"}[interval]
    limit = min(limit, 500 if interval == "1h" else 1000)  # mexc caps 60m at 500 rows
    p = {"symbol": _pair(symbol), "interval": iv, "limit": limit}
    if end_ts:  # endTime alone is ignored by mexc: needs startTime too
        p["startTime"] = (end_ts - limit * STEP[interval]) * 1000
        p["endTime"] = end_ts * 1000
    return parse_mexc(_get(http, "https://api.mexc.com/api/v3/klines", p))


def _mexc_ticker(http, symbol, last):
    d = _get(http, "https://api.mexc.com/api/v3/ticker/bookTicker", {"symbol": _pair(symbol)})
    return _tk(d["bidPrice"], d["askPrice"], last)


def _gate_candles(http, symbol, interval, limit, end_ts=None):
    p = {"currency_pair": _pair(symbol, "_"), "interval": interval, "limit": min(limit, 1000)}
    if end_ts:
        p["to"] = end_ts
    return parse_gate(_get(http, "https://api.gateio.ws/api/v4/spot/candlesticks", p))


def _gate_ticker(http, symbol, last):
    d = _get(http, "https://api.gateio.ws/api/v4/spot/tickers", {"currency_pair": _pair(symbol, "_")})[0]
    return _tk(d["highest_bid"], d["lowest_ask"], d["last"])


def _kucoin_candles(http, symbol, interval, limit, end_ts=None):
    iv = {"1m": "1min", "5m": "5min", "1h": "1hour", "1d": "1day"}[interval]
    end = end_ts or int(time.time())
    p = {"symbol": _pair(symbol, "-"), "type": iv, "startAt": end - min(limit, 1500) * STEP[interval], "endAt": end}
    return parse_kucoin(_get(http, "https://api.kucoin.com/api/v1/market/candles", p))


def _kucoin_ticker(http, symbol, last):
    d = _get(http, "https://api.kucoin.com/api/v1/market/orderbook/level1", {"symbol": _pair(symbol, "-")})["data"]
    return _tk(d["bestBid"], d["bestAsk"], d["price"])


def _bybit_candles(http, symbol, interval, limit, end_ts=None):
    iv = {"1m": "1", "5m": "5", "1h": "60", "1d": "D"}[interval]
    p = {"category": "spot", "symbol": _pair(symbol), "interval": iv, "limit": min(limit, 1000)}
    if end_ts:
        p["end"] = end_ts * 1000
    return parse_bybit(_get(http, "https://api.bybit.com/v5/market/kline", p))


def _bybit_ticker(http, symbol, last):
    d = _get(http, "https://api.bybit.com/v5/market/tickers", {"category": "spot", "symbol": _pair(symbol)})
    t = d["result"]["list"][0]
    return _tk(t["bid1Price"], t["ask1Price"], t["lastPrice"])


def _kraken_candles(http, symbol, interval, limit, end_ts=None):
    if end_ts:  # kraken OHLC cannot page backwards (max 720 newest)
        return []
    iv = {"1m": 1, "5m": 5, "1h": 60, "1d": 1440}[interval]
    return parse_kraken(_get(http, "https://api.kraken.com/0/public/OHLC",
                             {"pair": _pair(symbol, quote="USD"), "interval": iv}))[-limit:]


def _kraken_ticker(http, symbol, last):
    d = _get(http, "https://api.kraken.com/0/public/Ticker", {"pair": _pair(symbol, quote="USD")})
    t = next(iter(d["result"].values()))
    return _tk(t["b"][0], t["a"][0], t["c"][0])


EXCHANGES: dict[str, tuple[Callable, Callable, int]] = {
    "mexc": (_mexc_candles, _mexc_ticker, 500),
    "gate": (_gate_candles, _gate_ticker, 1000),
    "kucoin": (_kucoin_candles, _kucoin_ticker, 1500),
    "bybit": (_bybit_candles, _bybit_ticker, 1000),
    "kraken": (_kraken_candles, _kraken_ticker, 720),
}


# ---- cache -----------------------------------------------------------------
def _cache_dir(d) -> Path:
    return Path(d) if d else CACHE_DIR


def _cache_read(path: Path, ttl: float):
    try:
        obj = json.loads(path.read_text())
        if time.time() - obj["ts"] <= ttl:
            return obj
    except Exception:
        pass
    return None


def _cache_write(path: Path, obj: dict):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj))
        tmp.replace(path)
    except Exception:
        pass


def record_health(exchange: str, ok: bool, cache_dir=None, err: str = ""):
    """Record which exchanges respond from this host (data/cache/market/health.json)."""
    path = _cache_dir(cache_dir) / "health.json"
    try:
        h = json.loads(path.read_text())
    except Exception:
        h = {}
    h[exchange] = {"ok": ok, "ts": int(time.time()), "err": err[:120]}
    _cache_write(path, h)


def working_exchanges(cache_dir=None) -> list:
    try:
        h = json.loads((_cache_dir(cache_dir) / "health.json").read_text())
    except Exception:
        return []
    return [e for e in ORDER if h.get(e, {}).get("ok")]


# ---- mock / fixtures -------------------------------------------------------
def _fixture_snapshot(symbol: str, interval: str, limit: int, now: int) -> dict:
    path = FIXTURE_DIR / f"market_snapshot_{interval}.json"
    try:
        fx = json.loads(path.read_text())
        candles, ticker, src, ex = fx["candles"][-limit:], fx["ticker"], "fixture", fx.get("exchange", "mexc")
    except Exception:
        n = max(2, min(limit, 5000))
        step = STEP[interval]
        base = synthetic_candles(symbol, n, now)
        candles = [{**c, "t": (now // step) * step - (n - i) * step} for i, c in enumerate(base)]
        last = candles[-1]["c"]
        ticker = _tk(last * 0.9995, last * 1.0005, last)
        src, ex = "synthetic", "synthetic"
    return {"exchange": ex, "symbol": symbol, "interval": interval, "candles": candles,
            "ticker": ticker, "ts": now, "source": src}


def _paged(cl, ex, symbol, interval, need) -> list:
    """Ascending candles, paged backwards until `need` rows (or the exchange runs out)."""
    fn, _, page = EXCHANGES[ex]
    got: dict[int, dict] = {}
    end = None
    for _ in range(need // page + 3):
        rows = fn(cl, symbol, interval, min(page, need - len(got) + 2), end)
        if not rows:
            break
        new = [r for r in rows if r["t"] not in got]
        for r in rows:
            got[r["t"]] = r
        if not new or len(got) >= need:
            break
        end = min(got) - 1
    return sorted(got.values(), key=lambda x: x["t"])[-need:]


# ---- public API ------------------------------------------------------------
def fetch_market(symbol: str = "KASUSDT", interval: str = "1h", limit: int = 720,
                 exchange: Optional[str] = None, mock: Optional[bool] = None, http=None,
                 cache_dir: Optional[str] = None, use_cache: bool = True) -> dict:
    """MarketSnapshot (contracts.py). Live: first working exchange in ORDER (or `exchange` first)."""
    if interval not in STEP:
        raise ValueError(f"interval must be one of {list(STEP)}")
    now = int(time.time())
    if _mock_on(mock):
        return _fixture_snapshot(symbol, interval, limit, now)
    order = ([exchange] if exchange else []) + [e for e in ORDER if e != exchange]
    cd = _cache_dir(cache_dir)
    own = http is None
    cl = http or httpx.Client(timeout=TIMEOUT)
    errs = []
    try:
        for ex in order:
            if ex not in EXCHANGES:
                continue
            path = cd / f"{ex}_{symbol}_{interval}_{limit}.json"
            if use_cache:
                hit = _cache_read(path, TTL[interval])
                if hit:
                    return {**hit["snap"], "source": "live"}
            try:
                candles_fn, ticker_fn, _ = EXCHANGES[ex]
                candles = _paged(cl, ex, symbol, interval, limit)
                if not candles:
                    raise ValueError("empty candles")
                tick = ticker_fn(cl, symbol, candles[-1]["c"])
                snap = {"exchange": ex, "symbol": symbol, "interval": interval, "candles": candles[-limit:],
                        "ticker": tick, "ts": now, "source": "live"}
                _cache_write(path, {"ts": now, "snap": snap})
                record_health(ex, True, cache_dir)
                return snap
            except Exception as e:  # try next exchange
                errs.append(f"{ex}: {type(e).__name__}")
                record_health(ex, False, cache_dir, f"{type(e).__name__} {e}")
    finally:
        if own:
            cl.close()
    snap = _fixture_snapshot(symbol, interval, limit, now)
    snap["source"] = "synthetic" if snap["source"] == "synthetic" else "fixture"
    snap["errors"] = errs  # extra diagnostic key (schema allows extras)
    return snap


def fetch_history(symbol: str = "KASUSDT", interval: str = "1h", days: int = 30,
                  exchange: Optional[str] = None, mock: Optional[bool] = None, http=None,
                  cache_dir: Optional[str] = None, use_cache: bool = True) -> list:
    """Ascending, de-duplicated candles covering `days` days (paged backwards). Kraken is capped at
    720 candles (no paging), so 30d hourly fits (720) but 30d at 1m/5m will be partial there."""
    step, need = STEP[interval], days * 86400 // STEP[interval]
    now = int(time.time())
    if _mock_on(mock):
        return _fixture_snapshot(symbol, interval, need, now)["candles"]
    cd = _cache_dir(cache_dir)
    order = ([exchange] if exchange else []) + [e for e in ORDER if e != exchange]
    own = http is None
    cl = http or httpx.Client(timeout=TIMEOUT)
    try:
        for ex in order:
            if ex not in EXCHANGES:
                continue
            path = cd / f"hist_{ex}_{symbol}_{interval}_{days}d.json"
            if use_cache:
                hit = _cache_read(path, HISTORY_TTL)
                if hit:
                    return hit["candles"]
            try:
                out = _paged(cl, ex, symbol, interval, need)
                if not out:
                    raise ValueError("empty history")
            except Exception as e:
                record_health(ex, False, cache_dir, f"{type(e).__name__} {e}")
                continue
            record_health(ex, True, cache_dir)
            _cache_write(path, {"ts": now, "candles": out})
            return out
    finally:
        if own:
            cl.close()
    return _fixture_snapshot(symbol, interval, need, now)["candles"]


class MarketDataAdapter:
    """Drop-in for sesamek.market.Market (async candles() -> (list, source)) backed by fetch_market.
    Existing Market is untouched; wire this in via settings if desired (see integration notes)."""

    def __init__(self, symbol="KASUSDT", interval="1m", limit=120, mode="auto", http=None):
        self.symbol, self.interval, self.limit, self.mode, self.http = symbol, interval, limit, mode, http
        self.last_snapshot: Optional[dict] = None

    async def candles(self):
        if self.mode == "synthetic":
            return synthetic_candles(self.symbol, self.limit), "synthetic"
        snap = await asyncio.to_thread(fetch_market, self.symbol, self.interval, self.limit,
                                       None, self.mode == "mock", self.http)
        self.last_snapshot = snap
        return snap["candles"], f"{snap['exchange']}-{snap['source']}-{self.interval}"
