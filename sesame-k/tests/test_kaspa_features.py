"""Offline tests for sesamek.intel.kaspa_features (httpx.MockTransport, fake clock; no network)."""
import httpx
import pytest

from sesamek.intel import kaspa_features as kf


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv("KASPA_FEATURES_TTL", raising=False)
    kf.reset()
    yield
    kf.reset()


class Clock:
    def __init__(self):
        self.t = 1000.0
    def __call__(self):
        return self.t
    def sleep(self, s):
        self.t += s


def live_client(daa_step=25, fee=None, hashrate=600000.0, hist=None, txday=864000, fail=()):
    state = {"daa": 604_000_000, "calls": 0}
    def h(req):
        p = req.url.path
        if any(p.startswith(f) for f in fail):
            return httpx.Response(500)
        if p == "/info/blockdag":
            state["daa"] += daa_step
            return httpx.Response(200, json={"virtualDaaScore": str(state["daa"]), "networkName": "kaspa-mainnet"})
        if p == "/info/fee-estimate":
            return httpx.Response(200, json=fee or kf.MOCK_FIXTURE["fee"])
        if p == "/info/hashrate":
            return httpx.Response(200, json={"hashrate": hashrate})
        if p == "/info/hashrate/history":
            return httpx.Response(200, json=hist if hist is not None else [])
        if p.startswith("/transactions/count/"):
            return httpx.Response(200, json={"count": txday})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(h))


def call(client, clk, **kw):
    return kf.kaspa_features(mock=False, client=client, sleep=clk.sleep, clock=clk, **kw)


# ---- pure functions ----
def test_realized_bps_math():
    r = kf.realized_bps([(0, 100), (10, 200)])
    assert r["bps"] == 10.0 and r["span_s"] == 10
    assert kf.realized_bps([(0, 100)]) is None
    assert kf.realized_bps([(0, 100), (1, 110)]) is None          # span too short
    assert kf.realized_bps([(0, 200), (10, 100)]) is None         # DAA went backwards
    assert kf.realized_bps([(0, 0), (500, 5000), (600, 6000)], now=600, window=50) is None  # old sample dropped, 1 left


def test_fee_pressure_levels():
    f = kf.fee_pressure(kf.MOCK_FIXTURE["fee"])
    assert f["ratio"] == 1.0 and f["level"] == "calme" and f["pressure"] == 0.0
    busy = {"priorityBucket": {"feerate": 30000}, "normalBuckets": [{"feerate": 800}], "lowBuckets": [{"feerate": 200}]}
    f = kf.fee_pressure(busy)
    assert f["level"] == "sature" and f["pressure"] == 1.0 and f["low"] == 200
    assert kf.fee_pressure({"priorityBucket": {"feerate": 400}})["level"] == "modere"
    assert kf.fee_pressure({}) is None and kf.fee_pressure(None) is None
    assert kf.fee_pressure({"priorityBucket": {"feerate": "x"}}) is None


def test_hashrate_trend():
    assert kf.hashrate_trend([100, 100, 100])["direction"] == "stable"
    assert kf.hashrate_trend([100, 100, 120])["direction"] == "hausse"
    assert kf.hashrate_trend([100, 100, 80])["pct"] == -20.0
    assert kf.hashrate_trend([100]) is None and kf.hashrate_trend([None, 0]) is None


def test_health_score_renormalizes():
    h = kf.health_score({"a": (1.0, 1), "b": (0.0, 1), "c": (None, 5)})
    assert h["score"] == 50.0 and h["missing"] == ["c"] and h["label"] == "degrade"
    assert kf.health_score({"a": (None, 1)})["score"] is None
    assert kf.health_score({"a": (1.0, 1)})["label"] == "excellent"


def test_history_parsers():
    assert kf._series_from_history([1, "2", None, {"hashrate": 3}, {"hashrate_kh": 4e9}]) == [1.0, 2.0, 3.0, 4.0]
    assert kf._series_from_history({"data": [5]}) == [5.0]
    assert kf._series_from_history("junk") == []
    assert kf._tx_per_day({"count": 10}) == 10 and kf._tx_per_day([{"count": 4}]) == 4 and kf._tx_per_day("x") is None


# ---- mock mode ----
def test_mock_deterministic_and_french():
    a = kf.kaspa_features(mock=True)
    assert a["mode"] == "mock" and a["values"]["bps"] == 10.0
    assert a["values"]["fee_level"] == "calme" and a["values"]["hashrate_trend"] == "stable"
    assert a["health"]["score"] is not None and a["health"]["score"] >= 85
    assert set(a["explanations"]) == {"bps", "fee", "hashrate", "tx_rate", "health"}
    assert "blocs/s" in a["explanations"]["bps"] and "Sante" in a["explanations"]["health"]
    assert a["values"]["tx_per_s"] == 10.0
    kf.reset()
    b = kf.kaspa_features(mock=True)
    assert {k: v for k, v in a.items() if k not in ("timestamp",)} == {k: v for k, v in b.items() if k not in ("timestamp",)}


def test_default_is_mock(monkeypatch):
    monkeypatch.delenv("KASPA_MODE", raising=False)
    assert kf.kaspa_features()["mode"] == "mock"


def test_cache_ttl_and_force(monkeypatch):
    a = kf.kaspa_features(mock=True)
    assert a["cached"] is False
    assert kf.kaspa_features(mock=True)["cached"] is True
    assert kf.kaspa_features(mock=True, force=True)["cached"] is False
    # mode switch does not reuse the other mode's cache
    kf.reset()
    kf.kaspa_features(mock=True)
    clk = Clock()
    assert call(live_client(), clk)["mode"] == "live"


def test_ttl_clamped(monkeypatch):
    monkeypatch.setenv("KASPA_FEATURES_TTL", "1")
    assert kf._ttl() == 10.0
    monkeypatch.setenv("KASPA_FEATURES_TTL", "999")
    assert kf._ttl() == 30.0
    monkeypatch.setenv("KASPA_FEATURES_TTL", "abc")
    assert kf._ttl() == kf.TTL_DEFAULT


# ---- live path (mocked transport) ----
def test_live_bps_from_two_samples():
    clk = Clock()
    r = call(live_client(daa_step=25), clk)           # 25 DAA per 2.5 s sleep = 10 bps
    assert r["mode"] == "live" and r["network"].startswith("mainnet")
    assert r["values"]["bps"] == pytest.approx(10.0, abs=0.01)
    assert r["values"]["hashrate_hs"] == 600000.0 * 1e12
    assert r["values"]["tx_per_s"] == 10.0
    assert r["health"]["score"] >= 85 and r["errors"] == []


def test_live_slow_chain_lowers_health():
    clk = Clock()
    r = call(live_client(daa_step=10), clk)           # 4 bps
    assert r["values"]["bps"] == pytest.approx(4.0, abs=0.01)
    assert r["health"]["score"] < 60 and "cadence" in r["explanations"]["health"]


def test_live_second_call_uses_window_no_extra_sleep():
    clk = Clock()
    cl = live_client(daa_step=25)
    call(cl, clk)
    clk.t += 30
    slept = []
    r = kf.kaspa_features(mock=False, client=cl, sleep=lambda s: slept.append(s), clock=clk, force=True)
    assert slept == [] and r["values"]["bps"] is not None


def test_live_fee_pressure_and_hashrate_drop():
    clk = Clock()
    busy = {"priorityBucket": {"feerate": 2500}, "normalBuckets": [{"feerate": 900}], "lowBuckets": [{"feerate": 300}]}
    r = call(live_client(fee=busy, hashrate=500000.0, hist=[700000.0, 700000.0, 700000.0]), clk)
    assert r["values"]["fee_level"] == "sature"
    assert r["values"]["hashrate_trend"] == "baisse"
    assert r["values"]["hashrate_trend_pct"] < -20
    assert r["health"]["score"] < 85
    assert "Points faibles" in r["explanations"]["health"]


def test_live_partial_failures_degrade_not_raise():
    clk = Clock()
    r = call(live_client(fail=("/info/hashrate", "/transactions")), clk)
    assert r["values"]["hashrate_hs"] is None and r["values"]["tx_per_s"] is None
    assert r["values"]["bps"] is not None
    assert r["errors"] and "hashrate" in r["health"]["missing"]
    assert "indisponible" in r["explanations"]["hashrate"]


def test_live_total_failure_falls_back_to_fixture_flagged():
    clk = Clock()
    def boom(req):
        raise httpx.ConnectError("down")
    r = call(httpx.Client(transport=httpx.MockTransport(boom)), clk)
    assert r["mode"] == "fallback" and r["stale"] is True
    assert r["health"]["score"] is None and r["values"]["health_label"] == "inconnu"
    assert "injoignable" in r["explanations"]["health"]


def test_live_failure_after_success_returns_stale_last_good():
    clk = Clock()
    good = call(live_client(), clk)
    def boom(req):
        raise httpx.ConnectError("down")
    r = call(httpx.Client(transport=httpx.MockTransport(boom)), clk, force=True)
    assert r["stale"] is True and r["mode"] == "live" and r["values"]["bps"] == good["values"]["bps"]


def test_garbage_json_does_not_raise():
    clk = Clock()
    cl = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, text="<html>nope")))
    r = call(cl, clk)
    assert r["mode"] == "fallback"


def test_wrong_types_tolerated():
    clk = Clock()
    cl = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=[1, 2, 3])))
    r = call(cl, clk)
    assert r["mode"] == "fallback" and r["values"]["health_score"] is None   # no crash on non-dict payloads
