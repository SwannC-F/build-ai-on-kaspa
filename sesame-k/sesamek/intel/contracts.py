"""FROZEN Phase 2 data contracts. Do not change shapes without telling the integrator.

All timestamps are UNIX seconds (int). All modules MUST work offline when
KASPA_MODE=mock or fixtures are used (no network in tests). Paper trading only.
Candle dicts match sesamek/market.py: {"t","o","h","l","c","v"}.
"""
from __future__ import annotations

from typing import Any, Literal, Optional, TypedDict

Action = Literal["BUY", "SELL", "HOLD"]
Label = Literal["BULLISH", "BEARISH", "NEUTRAL"]
Catalyst = Literal["listing", "hack", "upgrade", "macro", "partnership", "regulation", "other"]
Direction = Literal["in", "out"]


class NewsItem(TypedDict):
    id: str            # sha1(url)[:16]
    source: str        # feed name, e.g. "coindesk"
    title: str
    url: str
    published_ts: int
    summary: str       # <= 500 chars, plain text
    fetched_ts: int


class SentimentScore(TypedDict):
    score: float       # -1..1
    label: Label
    catalyst: Catalyst
    confidence: float  # 0..1
    summary: str       # <= 280 chars
    source_ids: list[str]   # NewsItem.id values used


class Candle(TypedDict):
    t: int
    o: float
    h: float
    l: float
    c: float
    v: float


class Ticker(TypedDict):
    bid: float
    ask: float
    last: float
    spread_bps: float


class MarketSnapshot(TypedDict):
    exchange: str      # "mexc"|"kucoin"|"gate"|"bybit"|"kraken"|"synthetic"
    symbol: str        # "KASUSDT"
    interval: str      # "1m"|"1h"|"1d"
    candles: list[Candle]
    ticker: Ticker
    ts: int
    source: str        # "live"|"fixture"|"synthetic"


class ChainPulse(TypedDict):
    hashrate: float          # H/s
    daa_score: int
    difficulty: float
    fee_estimate: float      # sompi/gram, normal bucket
    price: float             # USD
    ts: int
    network: str             # "mock-fixture" (offline), or "mainnet-readonly-metrics" (live, read-only)


class WhaleEvent(TypedDict):
    address: str
    label: str         # known label or ""
    direction: Direction
    amount_kas: float
    txid: str
    ts: int


class Trade(TypedDict):
    t: int
    side: Literal["BUY", "SELL"]
    price: float
    qty: float
    fee: float


class EquityPoint(TypedDict):
    t: int
    equity: float


class BacktestReport(TypedDict):
    equity_curve: list[EquityPoint]
    buy_hold_curve: list[EquityPoint]
    trades: list[Trade]
    fees_bps: float        # default 10
    slippage_bps: float    # default 15..30
    sharpe: float
    max_dd: float          # fraction 0..1
    total_return: float    # fraction
    period: dict           # {"start": ts, "end": ts, "days": int}


class FusedComponents(TypedDict):
    momentum: float    # -1..1
    sentiment: float   # -1..1
    onchain: float     # -1..1


class FusedSignal(TypedDict):
    action: Action
    confidence: float
    components: FusedComponents
    explanation: str


class Brief(TypedDict):
    ts: int
    symbol: str
    mode: str                      # "mock"|"live"
    market: MarketSnapshot
    chain: ChainPulse
    whales: list[WhaleEvent]
    news: list[NewsItem]           # top <= 10
    sentiment: SentimentScore
    signal: FusedSignal
    backtest: Optional[BacktestReport]
    disclaimer: str                # "Paper trading, TN10, not financial advice"


DISCLAIMER = "Paper trading on Kaspa TESTNET-10. Not financial advice."

_NUM = {"type": "number"}
_INT = {"type": "integer"}
_STR = {"type": "string"}

SCHEMAS: dict[str, dict[str, Any]] = {
    "NewsItem": {"type": "object", "required": ["id", "source", "title", "url", "published_ts", "summary", "fetched_ts"],
                 "properties": {"id": _STR, "source": _STR, "title": _STR, "url": _STR, "published_ts": _INT,
                                "summary": _STR, "fetched_ts": _INT}},
    "SentimentScore": {"type": "object", "required": ["score", "label", "catalyst", "confidence", "summary", "source_ids"],
                       "properties": {"score": {"type": "number", "minimum": -1, "maximum": 1},
                                      "label": {"enum": ["BULLISH", "BEARISH", "NEUTRAL"]},
                                      "catalyst": {"enum": ["listing", "hack", "upgrade", "macro", "partnership", "regulation", "other"]},
                                      "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                                      "summary": _STR, "source_ids": {"type": "array", "items": _STR}}},
    "MarketSnapshot": {"type": "object", "required": ["exchange", "symbol", "interval", "candles", "ticker", "ts", "source"],
                       "properties": {"exchange": _STR, "symbol": _STR, "interval": _STR, "candles": {"type": "array"},
                                      "ticker": {"type": "object", "required": ["bid", "ask", "last", "spread_bps"]},
                                      "ts": _INT, "source": _STR}},
    "ChainPulse": {"type": "object", "required": ["hashrate", "daa_score", "difficulty", "fee_estimate", "price", "ts", "network"],
                   "properties": {"hashrate": _NUM, "daa_score": _INT, "difficulty": _NUM, "fee_estimate": _NUM,
                                  "price": _NUM, "ts": _INT, "network": _STR}},
    "WhaleEvent": {"type": "object", "required": ["address", "label", "direction", "amount_kas", "txid", "ts"],
                   "properties": {"address": _STR, "label": _STR, "direction": {"enum": ["in", "out"]},
                                  "amount_kas": _NUM, "txid": _STR, "ts": _INT}},
    "BacktestReport": {"type": "object", "required": ["equity_curve", "buy_hold_curve", "trades", "fees_bps", "slippage_bps",
                                                      "sharpe", "max_dd", "total_return", "period"],
                       "properties": {"equity_curve": {"type": "array"}, "buy_hold_curve": {"type": "array"},
                                      "trades": {"type": "array"}, "fees_bps": _NUM, "slippage_bps": _NUM,
                                      "sharpe": _NUM, "max_dd": _NUM, "total_return": _NUM, "period": {"type": "object"}}},
    "FusedSignal": {"type": "object", "required": ["action", "confidence", "components", "explanation"],
                    "properties": {"action": {"enum": ["BUY", "SELL", "HOLD"]},
                                   "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                                   "components": {"type": "object", "required": ["momentum", "sentiment", "onchain"]},
                                   "explanation": _STR}},
    "Brief": {"type": "object", "required": ["ts", "symbol", "mode", "market", "chain", "whales", "news", "sentiment",
                                            "signal", "backtest", "disclaimer"],
              "properties": {"ts": _INT, "symbol": _STR, "mode": _STR, "whales": {"type": "array"},
                             "news": {"type": "array"}, "disclaimer": _STR}},
}

_TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float)}


def validate(name: str, obj: Any) -> list[str]:
    """Minimal dependency-free validator for SCHEMAS. Returns list of errors (empty = ok)."""
    return _check(SCHEMAS[name], obj, name)


def _check(sch: dict, v: Any, path: str) -> list[str]:
    errs: list[str] = []
    if "enum" in sch:
        return [] if v in sch["enum"] else [f"{path}: {v!r} not in {sch['enum']}"]
    t = sch.get("type")
    if t:
        if isinstance(v, bool) or not isinstance(v, _TYPES[t]):
            return [f"{path}: expected {t}"]
    if t == "number":
        if "minimum" in sch and v < sch["minimum"]:
            errs.append(f"{path}: < {sch['minimum']}")
        if "maximum" in sch and v > sch["maximum"]:
            errs.append(f"{path}: > {sch['maximum']}")
    if t == "object":
        for k in sch.get("required", []):
            if k not in v:
                errs.append(f"{path}.{k}: missing")
        for k, sub in sch.get("properties", {}).items():
            if k in v:
                errs += _check(sub, v[k], f"{path}.{k}")
    if t == "array" and "items" in sch:
        for i, x in enumerate(v):
            errs += _check(sch["items"], x, f"{path}[{i}]")
    return errs


# ---------------------------------------------------------------------------
# Module function signatures each builder MUST implement (sync unless noted;
# network functions take an optional `http` (httpx.Client) for test injection and
# MUST return fixture data when mock=True or env KASPA_MODE=mock).
# ---------------------------------------------------------------------------
# news.py
#   def fetch_news(feeds: list[str] | None = None, limit: int = 30, mock: bool | None = None,
#                  http=None, cache_dir: str | None = None) -> list[NewsItem]
# sentiment.py
#   def score_items(items: list[NewsItem], llm=None, mock: bool | None = None) -> SentimentScore
#       (llm=None or mock -> deterministic keyword rules; Gemini only when configured)
# market_data.py
#   def fetch_market(symbol: str = "KASUSDT", interval: str = "1h", limit: int = 720,
#                    exchange: str | None = None, mock: bool | None = None, http=None) -> MarketSnapshot
# onchain.py
#   def fetch_chain_pulse(mock: bool | None = None, http=None) -> ChainPulse
#   def watch_whales(addresses: list[str] | None = None, min_kas: float = 100000,
#                    mock: bool | None = None, http=None) -> list[WhaleEvent]
# backtest.py
#   def run_backtest(candles: list[Candle], fees_bps: float = 10, slippage_bps: float = 20,
#                    strategy: str = "ma_cross", start_cash: float = 10000.0) -> BacktestReport
#   def fuse_signal(candles, sentiment: SentimentScore | None, chain: ChainPulse | None) -> FusedSignal
#       (weighted explainable rule; weights in explanation)
# sesame_bridge.py
#   class SesameBridge(Protocol):
#       name: str
#       def decide(self, candles: list[Candle], context: dict) -> dict   # {"action": Action, "confidence": float, "reason": str}
#   def load_sesame(path: str | None = None) -> SesameBridge   # falls back to built-in MA-cross adapter; paper only
#   def build_brief(mock: bool | None = None) -> Brief         # integrator-owned glue (sesame_bridge.py)
