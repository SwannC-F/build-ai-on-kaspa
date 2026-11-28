from sesamek.intel import contracts as c


def test_contracts_import_and_validate():
    assert set(c.SCHEMAS) >= {"NewsItem", "SentimentScore", "MarketSnapshot", "ChainPulse",
                              "WhaleEvent", "BacktestReport", "FusedSignal", "Brief"}
    ok = {"score": 0.5, "label": "BULLISH", "catalyst": "upgrade", "confidence": 0.8, "summary": "x", "source_ids": ["a"]}
    assert c.validate("SentimentScore", ok) == []
    assert c.validate("SentimentScore", {**ok, "score": 2, "label": "UP"})
    assert c.validate("FusedSignal", {})
