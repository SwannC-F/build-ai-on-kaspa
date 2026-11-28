"""M7-lite: simple price backtest + explainable signal fusion. Paper only, offline, deterministic.

Honesty notes (AGY review of Phase 2):
- No parameter tuning / walk-forward: fixed 5/20 MA windows, fixed thresholds.
- No historical sentiment exists, so the "fused" strategy is backtested with sentiment=0
  and onchain=0 (price-momentum component only). Real sentiment is live only.
- Signals are computed on the close of candle i and executed at the OPEN of candle i+1
  (no lookahead). Fees and slippage are charged on every fill (both sides).
- The last window (default 30 days) is the only data used; open positions are closed at
  the final close so total_return is realised, and buy-and-hold pays the same entry/exit costs.
"""
from __future__ import annotations

import math
import statistics
from typing import Optional

from .contracts import BacktestReport, Candle, ChainPulse, EquityPoint, FusedSignal, SentimentScore, Trade

FAST, SLOW = 5, 20
W_MOM, W_SENT, W_CHAIN = 0.5, 0.35, 0.15
THRESH = 0.3
MOM_SCALE = 0.01          # 1% SMA gap -> tanh(1)=0.76
STRATEGIES = ("ma_cross", "fused")
DEFAULT_DAYS = 30


def _sma(xs: list[float], n: int) -> float:
    w = xs[-n:]
    return sum(w) / len(w)


def _clamp(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _momentum(closes: list[float]) -> float:
    if len(closes) < SLOW:
        return 0.0
    f, s = _sma(closes, FAST), _sma(closes, SLOW)
    return math.tanh((f - s) / s / MOM_SCALE) if s else 0.0


def _onchain(chain: Optional[ChainPulse]) -> float:
    """Crude activity proxy: fee estimate above 1 sompi/gram = congestion/demand. 0 if unknown."""
    if not chain:
        return 0.0
    return _clamp((float(chain.get("fee_estimate", 1.0)) - 1.0) / 5.0)


def fuse_signal(candles: list[Candle], sentiment: Optional[SentimentScore],
                chain: Optional[ChainPulse]) -> FusedSignal:
    mom = _momentum([c["c"] for c in candles])
    sent = _clamp(float(sentiment["score"]) * float(sentiment.get("confidence", 1.0))) if sentiment else 0.0
    onc = _onchain(chain)
    score = W_MOM * mom + W_SENT * sent + W_CHAIN * onc
    action = "BUY" if score > THRESH else "SELL" if score < -THRESH else "HOLD"
    expl = (f"{W_MOM}*mom({mom:.2f})+{W_SENT}*sent({sent:.2f})+{W_CHAIN}*chain({onc:.2f})"
            f"={score:.2f} (BUY>{THRESH}, SELL<-{THRESH}) -> {action}")
    return {"action": action, "confidence": round(min(1.0, abs(score)), 4),
            "components": {"momentum": round(mom, 4), "sentiment": round(sent, 4), "onchain": round(onc, 4)},
            "explanation": expl}


def _target(strategy: str, window: list[Candle], held: bool) -> bool:
    """Desired long/flat state after seeing `window` (closes up to and including candle i)."""
    closes = [c["c"] for c in window]
    if strategy == "ma_cross":
        if len(closes) < SLOW:
            return held
        return _sma(closes, FAST) > _sma(closes, SLOW)
    sig = fuse_signal(window, None, None)     # sentiment=0, onchain=0 historically
    if sig["action"] == "BUY":
        return True
    if sig["action"] == "SELL":
        return False
    return held


def _sharpe(curve: list[EquityPoint]) -> float:
    if len(curve) < 3:
        return 0.0
    rets = [b["equity"] / a["equity"] - 1 for a, b in zip(curve, curve[1:]) if a["equity"] > 0]
    if len(rets) < 2:
        return 0.0
    sd = statistics.pstdev(rets)
    if sd == 0:
        return 0.0
    dts = [b["t"] - a["t"] for a, b in zip(curve, curve[1:])]
    dt = statistics.median(dts) or 3600
    ann = math.sqrt(365 * 86400 / dt)
    return round(statistics.fmean(rets) / sd * ann, 4)


def _max_dd(curve: list[EquityPoint]) -> float:
    peak, dd = 0.0, 0.0
    for p in curve:
        peak = max(peak, p["equity"])
        if peak > 0:
            dd = max(dd, (peak - p["equity"]) / peak)
    return round(dd, 6)


def _window(candles: list[Candle], days: int) -> list[Candle]:
    cs = sorted(candles, key=lambda c: c["t"])
    if len(cs) < 2:
        return cs
    end = cs[-1]["t"]
    return [c for c in cs if c["t"] >= end - days * 86400]


def run_backtest(candles: list[Candle], fees_bps: float = 10, slippage_bps: float = 20,
                 strategy: str = "ma_cross", start_cash: float = 10000.0,
                 days: int = DEFAULT_DAYS) -> BacktestReport:
    if strategy not in STRATEGIES:
        raise ValueError(f"unknown strategy {strategy!r}; use one of {STRATEGIES}")
    if fees_bps < 0 or slippage_bps < 0 or start_cash <= 0:
        raise ValueError("fees, slippage must be >= 0 and start_cash > 0")
    cs = _window(candles, days)
    if len(cs) < 2:
        raise ValueError("need at least 2 candles")
    fee, slip = fees_bps / 1e4, slippage_bps / 1e4

    cash, qty, held = start_cash, 0.0, False
    trades: list[Trade] = []
    curve: list[EquityPoint] = []

    def buy(t: int, px: float) -> None:
        nonlocal cash, qty
        fill = px * (1 + slip)
        q = cash / (fill * (1 + fee))
        f = q * fill * fee
        trades.append({"t": t, "side": "BUY", "price": fill, "qty": q, "fee": f})
        qty, cash = q, 0.0

    def sell(t: int, px: float) -> None:
        nonlocal cash, qty
        fill = px * (1 - slip)
        f = qty * fill * fee
        trades.append({"t": t, "side": "SELL", "price": fill, "qty": qty, "fee": f})
        cash, qty = qty * fill - f, 0.0

    for i, c in enumerate(cs):
        # execute the order decided at the previous close, at this candle's open
        if i > 0:
            want = _target(strategy, cs[:i], held)
            if want and not held:
                buy(c["t"], c["o"])
            elif not want and held:
                sell(c["t"], c["o"])
            held = want
        eq = cash + qty * c["c"]
        if i == len(cs) - 1 and held:
            sell(c["t"], c["c"])
            held = False
            eq = cash
        curve.append({"t": c["t"], "equity": round(eq, 6)})

    # buy and hold: same entry (first open after the first candle... use first open) and exit costs
    bh_q = start_cash / (cs[0]["o"] * (1 + slip) * (1 + fee))
    bh: list[EquityPoint] = []
    for i, c in enumerate(cs):
        px = c["c"]
        eq = bh_q * px
        if i == len(cs) - 1:
            eq = bh_q * px * (1 - slip) * (1 - fee)
        bh.append({"t": c["t"], "equity": round(eq, 6)})

    return {
        "equity_curve": curve, "buy_hold_curve": bh, "trades": trades,
        "fees_bps": float(fees_bps), "slippage_bps": float(slippage_bps),
        "sharpe": _sharpe(curve), "max_dd": _max_dd(curve),
        "total_return": round(curve[-1]["equity"] / start_cash - 1, 6),
        "period": {"start": cs[0]["t"], "end": cs[-1]["t"],
                   "days": max(1, round((cs[-1]["t"] - cs[0]["t"]) / 86400))},
    }


def compare(candles: list[Candle], **kw) -> dict:
    """Dashboard helper: both strategies + buy-and-hold, with the honesty note."""
    out = {s: run_backtest(candles, strategy=s, **kw) for s in STRATEGIES}
    bh = out["ma_cross"]["buy_hold_curve"]
    return {"strategies": out, "buy_hold_return": round(bh[-1]["equity"] / bh[0]["equity"] - 1, 6),
            "note": "Fused strategy backtested with sentiment=0 and onchain=0 (no historical sentiment); "
                    "fixed params, no tuning; fills at next open with fees+slippage; paper only."}
