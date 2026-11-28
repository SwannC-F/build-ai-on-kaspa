import json
from pathlib import Path

import httpx
import pytest

from sesamek.intel import sentiment as S
from sesamek.intel.contracts import validate

ITEMS = json.loads((Path(__file__).parent / "fixtures" / "sentiment_items.json").read_text())
NOW = 1795860100


def _http(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _gem_resp(rows):
    return {"candidates": [{"content": {"parts": [{"text": json.dumps({"items": rows})}]}}]}


@pytest.fixture(autouse=True)
def _reset_llm_backoff():
    S._llm_state.update(fails=0, until=0.0)
    yield
    S._llm_state.update(fails=0, until=0.0)


ROWS = [{"id": i["id"], "score": 0.8, "catalyst": "upgrade", "confidence": 0.9} for i in ITEMS]


def test_rules_valid_and_deterministic():
    a = S.score_items(ITEMS, now=NOW)
    assert validate("SentimentScore", a) == []
    assert a == S.score_items(ITEMS, now=NOW)
    assert len(a["source_ids"]) == 3


def test_rules_item_polarity():
    assert S.rules_score_item(ITEMS[0])["score"] > 0.3
    assert S.rules_score_item(ITEMS[1])["score"] < -0.3
    assert S.rules_score_item(ITEMS[1])["catalyst"] == "hack"
    assert S.rules_score_item(ITEMS[2])["score"] == 0


def test_empty():
    r = S.score_items([])
    assert r["label"] == "NEUTRAL" and r["source_ids"] == [] and validate("SentimentScore", r) == []


def test_time_decay_favors_recent():
    old = dict(ITEMS[1], published_ts=NOW - 72 * 3600)
    r = S.score_items([ITEMS[0], old], now=NOW)
    assert r["score"] > 0 and r["label"] == "BULLISH"
    assert S.decay_weight(S.HALF_LIFE_S) == pytest.approx(0.5)


def test_mock_forces_rules_even_with_llm():
    def boom(request):
        raise AssertionError("network")
    r = S.score_items(ITEMS, llm="auto", mock=True, http=_http(boom), now=NOW)
    assert validate("SentimentScore", r) == []


def test_gemini_path_and_key_not_leaked(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRETKEY123")
    seen = {}

    def h(request):
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_gem_resp(ROWS))
    r = S.score_items(ITEMS, llm="auto", mock=False, http=_http(h), now=NOW, cache_dir=tmp_path)
    assert "gemini-2.5-flash" in seen["url"] and "SECRETKEY123" not in seen["url"]
    assert seen["key"] == "SECRETKEY123"
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert r["label"] == "BULLISH" and r["catalyst"] == "upgrade" and validate("SentimentScore", r) == []


def test_gemini_error_does_not_leak_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRETKEY123")
    h = lambda req: httpx.Response(500)
    with pytest.raises(RuntimeError) as e:
        S.gemini_score(ITEMS, http=_http(h))
    assert "SECRETKEY123" not in str(e.value)


def test_fallback_gemini_to_ollama(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    calls = []

    def h(request):
        calls.append(request.url.host)
        if request.url.host == "generativelanguage.googleapis.com":
            return httpx.Response(429)
        assert request.url.port == 11434
        rows = [dict(r, score=-0.7, catalyst="hack") for r in ROWS]
        return httpx.Response(200, json={"message": {"content": json.dumps({"items": rows})}})
    r = S.score_items(ITEMS, llm="auto", mock=False, http=_http(h), now=NOW, cache_dir=tmp_path)
    assert calls == ["generativelanguage.googleapis.com", "127.0.0.1"]
    assert r["label"] == "BEARISH" and r["catalyst"] == "hack"


def test_fallback_to_rules_when_all_fail(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def h(request):
        raise httpx.ConnectError("down")
    r = S.score_items(ITEMS, llm="auto", mock=False, http=_http(h), now=NOW, cache_dir=tmp_path)
    assert r == S.score_items(ITEMS, now=NOW)


def test_malformed_llm_json_falls_back(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    bad = {"candidates": [{"content": {"parts": [{"text": "not json"}]}}]}
    h = lambda req: httpx.Response(200, json=bad) if req.url.host != "127.0.0.1" else httpx.Response(500)
    r = S.score_items(ITEMS, llm="auto", mock=False, http=_http(h), now=NOW, cache_dir=tmp_path)
    assert r == S.score_items(ITEMS, now=NOW)


def test_out_of_range_clamped(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    rows = [{"id": i["id"], "score": 9, "catalyst": "bogus", "confidence": 5} for i in ITEMS]
    h = lambda req: httpx.Response(200, json=_gem_resp(rows))
    r = S.score_items(ITEMS, llm="auto", mock=False, http=_http(h), now=NOW, cache_dir=tmp_path)
    assert r["score"] == 1.0 and r["confidence"] <= 1 and r["catalyst"] == "other"
    assert validate("SentimentScore", r) == []


def test_cache_prevents_second_call(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    n = {"c": 0}

    def h(request):
        n["c"] += 1
        return httpx.Response(200, json=_gem_resp(ROWS))
    S.score_items(ITEMS, llm="auto", mock=False, http=_http(h), now=NOW, cache_dir=tmp_path)
    S.score_items(ITEMS, llm="auto", mock=False, http=_http(h), now=NOW, cache_dir=tmp_path)
    assert n["c"] == 1


def test_callable_llm(tmp_path):
    r = S.score_items(ITEMS, llm=lambda items: [{"id": i["id"], "score": -0.5, "catalyst": "macro", "confidence": 0.8}
                                                 for i in items], mock=False, cache_dir=tmp_path, now=NOW)
    assert r["label"] == "BEARISH" and r["catalyst"] == "macro"
