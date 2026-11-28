"""Market data: Binance klines -> CoinGecko -> synthetic. Plus the sold signals."""
import hashlib
import math
import random
import statistics
import time

import httpx


def synthetic_candles(symbol="KASUSDT", n=120, now=None):
    now = int(now or time.time()) // 60 * 60
    seed = int(hashlib.sha256(symbol.encode()).hexdigest()[:8], 16)
    base = 0.12
    out, p = [], base
    for i in range(n):
        t = now - (n - i) * 60
        r = random.Random(seed ^ (t // 60))
        p *= 1 + r.gauss(0, 0.0015) + 0.0004 * math.sin(t / 900)
        out.append({"t": t, "o": p, "h": p * 1.0005, "l": p * 0.9995, "c": p, "v": 1000 + r.random() * 500})
    return out


class Market:
    def __init__(self, symbol="KASUSDT", mode="auto", http=None):
        self.symbol, self.mode = symbol, mode
        self.http = http
        self._cache = (0.0, None, "")

    async def candles(self):
        ts, data, src = self._cache
        if data and time.time() - ts < 5:
            return data, src
        data, src = None, "synthetic"
        if self.mode != "synthetic":
            cl = self.http or httpx.AsyncClient(timeout=4)
            try:
                r = await cl.get("https://api.binance.com/api/v3/klines",
                                 params={"symbol": self.symbol, "interval": "1m", "limit": 120})
                if r.status_code == 200:
                    data = [{"t": k[0] // 1000, "o": float(k[1]), "h": float(k[2]), "l": float(k[3]),
                             "c": float(k[4]), "v": float(k[5])} for k in r.json()]
                    src = "binance-klines-1m"
            except Exception:
                data = None
            if self.http is None:
                await cl.aclose()
        if not data:
            data, src = synthetic_candles(self.symbol), "synthetic"
        self._cache = (time.time(), data, src)
        return data, src


def ticker(candles):
    c = [x["c"] for x in candles]
    return {"price": c[-1], "change_20": c[-1] / c[-21] - 1 if len(c) > 21 else 0.0}


def volatility(candles):
    c = [x["c"] for x in candles]
    rets = [c[i] / c[i - 1] - 1 for i in range(1, len(c))]
    vol = statistics.pstdev(rets[-60:]) if len(rets) > 2 else 0.0
    w = c[-60:]
    z = (c[-1] - statistics.mean(w)) / (statistics.pstdev(w) or 1e-12)
    return {"vol": vol, "z_60": z, "mom_20": c[-1] / c[-21] - 1 if len(c) > 21 else 0.0}


def orderbook_imbalance(candles):
    """Public depth would need another call; derived proxy from signed volume of the last 10 candles
    (documented as proxy; source field says so)."""
    last = candles[-10:]
    up = sum(x["v"] for x in last if x["c"] >= x["o"])
    dn = sum(x["v"] for x in last if x["c"] < x["o"])
    tot = up + dn or 1.0
    return {"imbalance": (up - dn) / tot, "basis": "signed-volume-proxy-10m"}


def build_signal(name, candles):
    if name == "ticker":
        return ticker(candles)
    if name == "orderbook":
        return orderbook_imbalance(candles)
    if name == "volatility":
        return volatility(candles)
    raise KeyError(name)
