from sesamek.market import build_signal, synthetic_candles
from sesamek.paper import PaperBroker
from sesamek.strategy import MACross


def candles(closes):
    return [{"t": i, "o": c, "h": c, "l": c, "c": c, "v": 1} for i, c in enumerate(closes)]


FLAT = {"qty": 0}


def test_warmup():
    assert MACross().decide(candles([1] * 5), FLAT)["reason_code"] == "WARMUP"


def test_golden_and_death_cross():
    up = [10] * 25 + [11]
    d = MACross().decide(candles(up), FLAT)
    assert d["action"] == "BUY" and d["size_frac"] == 0.25
    down = [10] * 25 + [9]
    d = MACross().decide(candles(down), {"qty": 5})
    assert d["action"] == "SELL" and d["size_frac"] == 1.0


def test_no_double_buy_and_flat_sell_guard():
    up = [10] * 25 + [11]
    assert MACross().decide(candles(up), {"qty": 1})["action"] == "HOLD"
    assert MACross().decide(candles([10] * 25 + [9]), FLAT)["action"] == "HOLD"


def test_orderbook_veto_and_vol_halving():
    up = candles([10] * 25 + [11])
    d = MACross().decide(up, FLAT, {"orderbook": {"imbalance": -0.5}})
    assert d["action"] == "HOLD" and d["reason_code"] == "ORDERBOOK_VETO"
    d = MACross().decide(up, FLAT, {"volatility": {"vol": 0.01}})
    assert d["action"] == "BUY" and d["size_frac"] == 0.125


def test_deterministic():
    c = synthetic_candles("KASUSDT", 120, now=1_700_000_000)
    a = MACross().decide(c, FLAT, {})
    assert a == MACross().decide(synthetic_candles("KASUSDT", 120, now=1_700_000_000), FLAT, {})


def test_paper_broker_pnl_net_of_cost():
    b = PaperBroker()
    b.execute("BUY", 0.5, 1.0)
    b.execute("SELL", 1.0, 1.1)
    b.kas_spent = 2.0
    snap = b.snapshot(1.1, 0.12)
    assert b.qty == 0 and snap["pnl_gross"] > 0
    assert abs(snap["pnl_net"] - (snap["pnl_gross"] - 0.24)) < 1e-9
    assert snap["win_rate"] == 1.0


def test_signals_shape():
    c = synthetic_candles()
    assert set(build_signal("volatility", c)) == {"vol", "z_60", "mom_20"}
    assert -1 <= build_signal("orderbook", c)["imbalance"] <= 1
