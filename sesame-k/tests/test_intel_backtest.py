import math
import random

import pytest

from sesamek.intel import backtest as bt
from sesamek.intel.contracts import validate

H = 3600


def mk(closes, t0=1_700_000_000, step=H):
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        out.append({"t": t0 + i * step, "o": prev, "h": max(prev, c), "l": min(prev, c), "c": c, "v": 1000.0})
        prev = c
    return out


def synth(n=720, seed=7):
    r = random.Random(seed)
    p, cl = 0.12, []
    for i in range(n):
        p *= 1 + r.gauss(0, 0.004) + 0.001 * math.sin(i / 40)
        cl.append(p)
    return mk(cl)


def test_schema_and_determinism():
    cs = synth()
    for s in bt.STRATEGIES:
        a, b = bt.run_backtest(cs, strategy=s), bt.run_backtest(cs, strategy=s)
        assert a == b
        assert validate("BacktestReport", a) == []
        assert a["fees_bps"] == 10 and a["slippage_bps"] == 20
        assert a["period"]["days"] == 30
        assert 0 <= a["max_dd"] <= 1


def test_flat_prices_zero_return_without_costs():
    r = bt.run_backtest(mk([1.0] * 100), fees_bps=0, slippage_bps=0)
    assert r["total_return"] == 0 and r["trades"] == [] and r["sharpe"] == 0.0
    assert r["buy_hold_curve"][-1]["equity"] == pytest.approx(10000)


def test_uptrend_beats_costs_and_close_out():
    cs = mk([1 + 0.01 * i for i in range(100)])
    r = bt.run_backtest(cs)
    assert r["total_return"] > 0.2
    assert [t["side"] for t in r["trades"]] == ["BUY", "SELL"]   # closed at the end
    b, s = r["trades"]
    assert b["price"] > cs[0]["o"] and s["price"] < cs[-1]["c"]   # slippage hurts both sides
    assert b["fee"] > 0


def test_no_lookahead_executes_next_open():
    cs = mk([1.0] * 30 + [2.0] * 30)
    r = bt.run_backtest(cs, fees_bps=0, slippage_bps=0)
    buy = r["trades"][0]
    # first cross detected at the close of the first 2.0 candle (index 30), filled at open of index 31
    assert buy["t"] == cs[31]["t"]
    assert buy["price"] == cs[31]["o"]


def test_costs_reduce_return_monotonic():
    cs = synth()
    r0 = bt.run_backtest(cs, fees_bps=0, slippage_bps=0)["total_return"]
    r1 = bt.run_backtest(cs)["total_return"]
    r2 = bt.run_backtest(cs, fees_bps=50, slippage_bps=100)["total_return"]
    assert r0 > r1 > r2


def test_window_limits_to_30_days_and_dd():
    cs = synth(n=2000)
    r = bt.run_backtest(cs)
    assert len(r["equity_curve"]) == len(r["buy_hold_curve"]) <= 30 * 24 + 1
    down = bt.run_backtest(mk([2.0 - 0.01 * i for i in range(100)]))
    assert down["buy_hold_curve"][-1]["equity"] < 10000


def test_bad_input():
    with pytest.raises(ValueError):
        bt.run_backtest(synth(), strategy="nope")
    with pytest.raises(ValueError):
        bt.run_backtest([])
    with pytest.raises(ValueError):
        bt.run_backtest(synth(), fees_bps=-1)


def test_fuse_signal():
    up = mk([1 + 0.01 * i for i in range(40)])
    bull = {"score": 0.9, "label": "BULLISH", "catalyst": "upgrade", "confidence": 1.0, "summary": "", "source_ids": []}
    s = bt.fuse_signal(up, bull, None)
    assert s["action"] == "BUY" and validate("FusedSignal", s) == []
    assert "0.5*mom" in s["explanation"]
    down = mk([2 - 0.01 * i for i in range(40)])
    assert bt.fuse_signal(down, None, None)["action"] == "SELL"
    flat = bt.fuse_signal(mk([1.0] * 40), None, None)
    assert flat["action"] == "HOLD" and flat["components"]["sentiment"] == 0
    assert bt.fuse_signal([], None, None)["action"] == "HOLD"


def test_compare_note():
    c = bt.compare(synth())
    assert set(c["strategies"]) == {"ma_cross", "fused"} and "sentiment=0" in c["note"]
