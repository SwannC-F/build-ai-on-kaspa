import httpx
from sesamek.intel import funding

BYBIT = {"time": 1795867185013, "result": {"list": [{"fundingRate": "0.00003524", "nextFundingTime": "1795867200000", "openInterest": "173490520"}]}}


def test_mock_default():
    r = funding.get_funding(mock=True)
    assert r["exchange"] == "mock" and "explanation_fr" in r and r["open_interest"] > 0


def test_parse_bybit():
    r = funding.parse_bybit(BYBIT)
    assert r["funding_rate"] == 0.00003524 and r["ts"] == 1795867185 and r["exchange"] == "bybit"


def test_parse_binance():
    r = funding.parse_binance({"lastFundingRate": "0.00005", "nextFundingTime": 1, "time": 5000}, {"openInterest": "12.5"})
    assert r["open_interest"] == 12.5 and r["exchange"] == "binance" and r["ts"] == 5


def test_explain_signs():
    assert "longs surchargés" in funding.explain_fr(0.001)
    assert "shorts surchargés" in funding.explain_fr(-0.001)
    assert "équilibré" in funding.explain_fr(0.0)


def test_cache_and_fallback(monkeypatch):
    monkeypatch.setattr(funding, "MIN_INTERVAL", 0)
    funding._cache.update(ts=0.0, val=None)
    calls = []

    def h(req):
        calls.append(req.url.host)
        if "bybit" in req.url.host:
            return httpx.Response(500)
        if req.url.path.endswith("premiumIndex"):
            return httpx.Response(200, json={"lastFundingRate": "0.0004", "nextFundingTime": 9, "time": 1000})
        return httpx.Response(200, json={"openInterest": "7"})
    c = httpx.Client(transport=httpx.MockTransport(h))
    r = funding.get_funding(mock=False, client=c)
    assert r["exchange"] == "binance" and "longs surchargés" in r["explanation_fr"]
    n = len(calls)
    funding.get_funding(mock=False, client=c)
    assert len(calls) == n  # cached
    funding._cache.update(ts=0.0, val=None)
