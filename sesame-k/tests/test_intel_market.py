import asyncio
import json
from pathlib import Path

import httpx
import pytest

from sesamek.intel import market_data as md
from sesamek.intel.contracts import validate

FX = Path(__file__).parent / "fixtures"


def raw(name):
    return json.loads((FX / f"market_raw_{name}.json").read_text())


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(md, "MIN_INTERVAL", 0)
    md._last_req.clear()


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_parsers_shape():
    for name, fn in [("mexc", md.parse_mexc), ("gate", md.parse_gate), ("kucoin", md.parse_kucoin),
                     ("bybit", md.parse_bybit), ("kraken", md.parse_kraken)]:
        cs = fn(raw(name))
        assert len(cs) == 2 and cs[0]["t"] < cs[1]["t"], name
        for c in cs:
            assert set(c) == {"t", "o", "h", "l", "c", "v"}
            assert c["l"] <= min(c["o"], c["c"]) and c["h"] >= max(c["o"], c["c"]), name


def test_gate_column_order():
    c = md.parse_gate(raw("gate"))[0]
    assert (c["o"], c["h"], c["l"], c["c"]) == (0.02643, 0.02646, 0.02626, 0.0264)


def test_spread():
    assert md._spread(0.99, 1.01) == pytest.approx(200.0)
    assert md._spread(0, 0) == 0.0


@pytest.mark.parametrize("interval", ["1m", "5m", "1h", "1d"])
def test_mock_snapshot_valid(interval):
    s = md.fetch_market(interval=interval, limit=50, mock=True)
    assert validate("MarketSnapshot", s) == []
    assert len(s["candles"]) == 50 and s["source"] == "fixture"
    assert s["ticker"]["ask"] >= s["ticker"]["bid"]


def test_mock_env(monkeypatch):
    monkeypatch.setenv("KASPA_MODE", "mock")
    boom = client(lambda r: (_ for _ in ()).throw(AssertionError("network")))
    assert md.fetch_market(http=boom)["source"] in ("fixture", "synthetic")


def test_mock_synthetic_without_fixture(monkeypatch):
    monkeypatch.setattr(md, "FIXTURE_DIR", Path("/nonexistent"))
    s = md.fetch_market(interval="1h", limit=30, mock=True)
    assert s["source"] == "synthetic" and len(s["candles"]) == 30
    assert s["candles"][1]["t"] - s["candles"][0]["t"] == 3600
    assert validate("MarketSnapshot", s) == []


def _router(fail=()):
    calls = []

    def h(req):
        calls.append(req.url.host)
        host = req.url.host
        if host in fail:
            return httpx.Response(503)
        p = req.url.path
        if host == "api.mexc.com":
            return httpx.Response(200, json=raw("mexc") if "klines" in p else
                                  {"bidPrice": "0.0263", "askPrice": "0.0264"})
        if host == "api.gateio.ws":
            return httpx.Response(200, json=raw("gate") if "candle" in p else
                                  [{"highest_bid": "0.0263", "lowest_ask": "0.0264", "last": "0.02635"}])
        if host == "api.kucoin.com":
            return httpx.Response(200, json=raw("kucoin") if "candles" in p else
                                  {"data": {"bestBid": "0.0263", "bestAsk": "0.0264", "price": "0.02635"}})
        if host == "api.bybit.com":
            return httpx.Response(200, json=raw("bybit") if "kline" in p else
                                  {"result": {"list": [{"bid1Price": "0.0263", "ask1Price": "0.0264", "lastPrice": "0.02635"}]}})
        if host == "api.kraken.com":
            return httpx.Response(200, json=raw("kraken") if "OHLC" in p else
                                  {"result": {"KASUSD": {"b": ["0.0263"], "a": ["0.0264"], "c": ["0.02635"]}}})
        return httpx.Response(404)
    return h, calls


def test_live_first_exchange(tmp_path):
    h, calls = _router()
    s = md.fetch_market(mock=False, http=client(h), cache_dir=str(tmp_path), limit=2)
    assert s["exchange"] == "mexc" and s["source"] == "live"
    assert validate("MarketSnapshot", s) == []
    assert set(calls) == {"api.mexc.com"}


def test_fallback_chain_and_health(tmp_path):
    h, calls = _router(fail=("api.mexc.com", "api.gateio.ws", "api.kucoin.com"))
    s = md.fetch_market(mock=False, http=client(h), cache_dir=str(tmp_path), limit=2)
    assert s["exchange"] == "bybit"
    assert md.working_exchanges(str(tmp_path)) == ["bybit"]
    health = json.loads((tmp_path / "health.json").read_text())
    assert health["mexc"]["ok"] is False


def test_all_fail_falls_back_to_fixture(tmp_path):
    h, _ = _router(fail=("api.mexc.com", "api.gateio.ws", "api.kucoin.com", "api.bybit.com", "api.kraken.com"))
    s = md.fetch_market(mock=False, http=client(h), cache_dir=str(tmp_path), limit=20)
    assert s["source"] in ("fixture", "synthetic") and len(s["errors"]) == 5
    assert validate("MarketSnapshot", s) == []


def test_preferred_exchange_first(tmp_path):
    h, calls = _router()
    s = md.fetch_market(mock=False, http=client(h), cache_dir=str(tmp_path), exchange="kraken", limit=2)
    assert s["exchange"] == "kraken" and calls[0] == "api.kraken.com"


def test_cache_hit_no_network(tmp_path):
    h, calls = _router()
    md.fetch_market(mock=False, http=client(h), cache_dir=str(tmp_path), limit=2)
    n = len(calls)
    s = md.fetch_market(mock=False, http=client(h), cache_dir=str(tmp_path), limit=2)
    assert len(calls) == n and s["source"] == "live"


def test_cache_expiry(tmp_path, monkeypatch):
    h, calls = _router()
    md.fetch_market(mock=False, http=client(h), cache_dir=str(tmp_path), limit=2)
    n = len(calls)
    monkeypatch.setitem(md.TTL, "1h", -1)
    md.fetch_market(mock=False, http=client(h), cache_dir=str(tmp_path), limit=2)
    assert len(calls) > n


def test_bad_interval():
    with pytest.raises(ValueError):
        md.fetch_market(interval="3m", mock=True)


def test_history_paging(tmp_path):
    """Fake mexc serving 3000 hourly candles with 500-row pages; expect 720 contiguous rows."""
    now = 1_800_000_000 // 3600 * 3600
    allc = [[(now - (3000 - i) * 3600) * 1000, "1", "2", "0.5", "1.5", "10", 0, "0"] for i in range(3000)]

    def h(req):
        q = req.url.params
        if "bookTicker" in req.url.path:
            return httpx.Response(200, json={"bidPrice": "1", "askPrice": "1.001"})
        lim = min(int(q["limit"]), 500)
        end = int(q["endTime"]) if "endTime" in q else now * 1000 + 1
        rows = [r for r in allc if r[0] <= end][-lim:]
        return httpx.Response(200, json=rows)
    out = md.fetch_history(interval="1h", days=30, exchange="mexc", mock=False, http=client(h), cache_dir=str(tmp_path))
    assert len(out) == 720
    ts = [c["t"] for c in out]
    assert ts == sorted(set(ts)) and all(b - a == 3600 for a, b in zip(ts, ts[1:]))
    # cached second call: no network
    def boom(req):
        raise AssertionError("net")
    assert md.fetch_history(interval="1h", days=30, exchange="mexc", mock=False, http=client(boom), cache_dir=str(tmp_path)) == out


def test_history_mock():
    h = md.fetch_history(interval="1d", days=30, mock=True)
    assert 0 < len(h) <= 30 and h == sorted(h, key=lambda c: c["t"])


def test_history_fallback_next_exchange(tmp_path):
    hh, _ = _router(fail=("api.mexc.com",))
    out = md.fetch_history(interval="1h", days=1, mock=False, http=client(hh), cache_dir=str(tmp_path))
    assert len(out) == 2
    assert md.working_exchanges(str(tmp_path)) == ["gate"]


def test_adapter_async_mock():
    a = md.MarketDataAdapter(mode="mock", limit=40)
    data, src = asyncio.run(a.candles())
    assert len(data) == 40 and "fixture" in src


def test_adapter_synthetic_matches_market_module():
    from sesamek.market import Market
    a = md.MarketDataAdapter(mode="synthetic", limit=30)
    data, src = asyncio.run(a.candles())
    d2, s2 = asyncio.run(Market(mode="synthetic").candles())
    assert src == s2 == "synthetic" and set(data[0]) == set(d2[0])
