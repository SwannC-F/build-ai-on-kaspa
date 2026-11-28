"""Background collectors: keep the latest news / sentiment / market / chain pulse / whales in memory so the paid
endpoints and the dashboard never block on the network. Light: one asyncio task per feed, blocking fetchers run in a
worker thread, errors are recorded (never raised). Mock mode reads fixtures only (no network). Paper only."""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Optional

from . import backtest, fusion, market_data, news, onchain, sentiment
from .contracts import DISCLAIMER

INTERVALS = {"news": 300.0, "market": 60.0, "chain": 60.0, "whales": 60.0}
HEADLINES = 8


DEMO_SLOPE = 0.0006          # per-candle relative rise over the last SLOW candles of the demo scenario


def apply_demo_scenario(snap: dict) -> dict:
    """Mock-only, deterministic: replace the last 20 candles of the fixture by a gentle uptrend that ends at the
    fixture's last close (price level unchanged), so the demo headline + momentum fuse to a BUY (paper only).
    The returned snapshot is labelled `demo_scenario: true`; the input is not mutated."""
    cs = [dict(c) for c in snap["candles"]]
    n = min(20, len(cs))
    last = cs[-1]["c"]
    for k in range(n):
        f = (1 - DEMO_SLOPE * (n - 1 - k)) * last / cs[-n + k]["c"]       # new close / old close
        c = cs[-n + k]
        for key in ("o", "h", "l", "c"):
            c[key] = c[key] * f
    return {**snap, "candles": cs, "demo_scenario": True}


class Collectors:
    def __init__(self, symbol: str = "KASUSDT", mock: bool = True, scale: float = 1.0, interval: str = "1h"):
        self.symbol, self.mock, self.scale, self.interval = symbol, mock, scale, interval
        self.news: list[dict] = []
        self.sentiment: Optional[dict] = None
        self.market: Optional[dict] = None
        self.chain: Optional[dict] = None
        self.whales: list[dict] = []
        self.net: Optional[dict] = None         # kaspa_features(): BPS / fees / health, refreshed with the chain pulse
        self.backtest: Optional[dict] = None
        self.injected: list[dict] = []          # demo headlines (mock only), always shown first
        self.status: dict[str, dict] = {k: {"ts": 0, "ok": None, "error": "", "runs": 0} for k in INTERVALS}
        self._tasks: list[asyncio.Task] = []
        self._bt_ts = 0.0
        self.demo_scenario = False              # mock only: killer-demo uptrend scenario applied to the market feed

    # -- one refresh per source (sync, run in a thread by `run_once`) ---------------------------
    def _news(self):
        items = news.fetch_news(mock=self.mock, limit=30)
        self.news = items
        self._rescore()

    def _rescore(self):
        items = (self.injected or self.news)[:10]      # demo: a fresh injected headline is scored alone
        self.sentiment = sentiment.score_items(items, llm=None if self.mock else "auto", mock=self.mock)

    def _market(self):
        m = market_data.fetch_market(self.symbol, self.interval, 200, mock=self.mock)
        self.market = apply_demo_scenario(m) if (self.mock and self.demo_scenario) else m

    def _chain(self):
        self.chain = onchain.fetch_chain_pulse(mock=self.mock)
        try:
            from .kaspa_features import kaspa_features
            self.net = kaspa_features(mock=self.mock)
        except Exception:  # noqa: BLE001 - features are an add-on, never fatal
            self.net = None

    def _whales(self):
        self.whales = onchain.watch_whales(mock=self.mock)

    async def run_once(self, name: str) -> bool:
        fn: Callable[[], Any] = getattr(self, "_" + name)
        st = self.status[name]
        try:
            await asyncio.to_thread(fn)
            st.update(ts=int(time.time()), ok=True, error="")
        except Exception as e:  # noqa: BLE001 - collectors must never kill the server
            st.update(ts=int(time.time()), ok=False, error=f"{type(e).__name__}: {e}"[:160])
        st["runs"] += 1
        return bool(st["ok"])

    async def refresh_all(self):
        for n in INTERVALS:
            await self.run_once(n)

    async def ensure(self):
        """Fill anything still empty (first request before a loop tick)."""
        for n, have in (("news", self.sentiment), ("market", self.market), ("chain", self.chain)):
            if have is None:
                await self.run_once(n)
        if not self.status["whales"]["runs"]:
            await self.run_once("whales")

    # -- background loops ---------------------------------------------------------------------
    async def _loop(self, name: str):
        await asyncio.sleep(0)
        while True:
            await self.run_once(name)
            await asyncio.sleep(max(0.05, INTERVALS[name] * self.scale))

    def start(self):
        if not self._tasks:
            self._tasks = [asyncio.create_task(self._loop(n)) for n in INTERVALS]

    async def stop(self):
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []

    # -- derived views -------------------------------------------------------------------------
    def inject_headline(self, title: str, summary: str = "") -> dict:
        """Mock-only demo helper: a clearly labelled fresh headline that the next sentiment run sees first."""
        now = int(time.time())
        it = {"id": f"demo{now % 10**8:08d}", "source": "demo-mock", "title": title, "url": None,
              "published_ts": now, "summary": summary[:500], "fetched_ts": now}
        self.injected = [it]
        if self.mock:
            self.demo_scenario = True
            if self.market is not None:
                self.market = apply_demo_scenario(self.market)
        self._rescore()
        return it

    def headlines(self, n: int = HEADLINES) -> list[dict]:
        return (self.injected + sorted(self.news, key=lambda i: i["published_ts"], reverse=True))[:n]

    def candles(self) -> list[dict]:
        return (self.market or {}).get("candles", [])

    def signal(self) -> dict:
        return fusion.fuse(self.candles(), self.sentiment, self.chain, self.whales, self.net)

    def signals_for_strategy(self) -> dict:
        return {"sentiment": self.sentiment, "chain": self.chain, "whales": self.whales, "net": self.net}

    def timeline(self) -> list[dict]:
        """News + per-item rule score for the dashboard timeline."""
        out = []
        for it in self.headlines(12):
            try:
                sc = sentiment.rules_score_item(it)
                score = float(sc.get("score", 0.0))
            except Exception:  # noqa: BLE001
                score = 0.0
            out.append({"id": it["id"], "ts": it["published_ts"], "source": it["source"], "title": it["title"],
                        "url": it.get("url"), "score": round(score, 3)})
        return out

    def get_backtest(self) -> Optional[dict]:
        """Honest 30-day backtest (fees+slippage, sentiment=0/onchain=0 historically) vs buy-and-hold. Cached 1 h."""
        if self.backtest and time.time() - self._bt_ts < 3600:
            return self.backtest
        try:
            c = market_data.fetch_history(self.symbol, "1h", 30, mock=self.mock)
            cmp = backtest.compare(c)
            fused = cmp["strategies"].get("fused") or next(iter(cmp["strategies"].values()))
            self.backtest = {"report": fused, "strategies": {k: {x: v[x] for x in ("total_return", "sharpe", "max_dd")}
                                                             for k, v in cmp["strategies"].items()},
                             "buy_hold_return": cmp["buy_hold_return"], "note": cmp["note"], "candles": len(c)}
            self._bt_ts = time.time()
        except Exception as e:  # noqa: BLE001
            self.backtest = {"error": f"{type(e).__name__}: {e}"[:160]}
        return self.backtest

    def intel(self) -> dict:
        return {"mode": "mock" if self.mock else "live", "timeline": self.timeline(), "sentiment": self.sentiment,
                "whales": self.whales[:10], "chain": self.chain, "status": self.status,
                "price": (self.market or {}).get("ticker", {}).get("last")}

    def brief(self, explanation: Optional[dict] = None) -> dict:
        """Brief (contracts.Brief) from the latest collected state, plus an extra 'explanation' key."""
        ts = int(time.time())
        b = {"ts": ts, "symbol": self.symbol, "mode": "mock" if self.mock else "live", "market": self.market,
             "chain": self.chain, "whales": self.whales, "news": self.headlines(10), "sentiment": self.sentiment,
             "signal": self.signal(), "backtest": None, "disclaimer": DISCLAIMER}
        if explanation:
            b["explanation"] = explanation
        return b
