"""Review fixes: killer demo reaches BUY, single price feed, strict X-PAYMENT, challenge bounds, admin token,
symbol validation, mock defaults, throttle locks, redirect/robots handling, cache pruning, no mainnet addr in mock."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

from conftest import make
from sesamek import chain as chainmod
from sesamek.intel import market_data, news, onchain, sentiment

ROOT = Path(__file__).resolve().parent.parent


def test_killer_demo_buys_and_single_price_feed(run):
    async def go():
        sk, c = make()
        j = (await c.post("/api/demo/killer")).json()
        assert j["decision"]["action"] == "BUY" and sk.broker.qty > 0
        assert j["brief_summary"]["signal"] == "BUY"
        assert j["brief_summary"]["effective_sentiment"] == pytest.approx(0.596, abs=0.01)
        st = (await c.get("/api/state")).json()
        intel = (await c.get("/api/intel")).json()
        cand = sk.collectors.candles()[-1]["c"]
        assert st["price"] == cand == intel["price"] == j["decision"]["price"]
    run(go())


def test_killer_cooldown(run):
    async def go():
        sk, c = make(DEMO_COOLDOWN_S=60)
        assert (await c.post("/api/demo/killer")).status_code == 200
        r = await c.post("/api/demo/killer")
        assert r.status_code == 429 and r.json()["error"] == "cooldown"
    run(go())


@pytest.mark.parametrize("hdr", ["x" * 64, "../addresses/a/balance", "x?y=1", "A" * 64, "ab" * 33, "mock_zz",
                                 "mock_" + "0" * 31])
def test_bad_x_payment_rejected_before_lookup(run, hdr):
    async def go():
        sk, c = make()
        calls = []
        orig = sk.chain.get_tx

        async def spy(t):
            calls.append(t)
            return await orig(t)
        sk.chain.get_tx = spy
        r = await c.get("/signal/orderbook", headers={"X-PAYMENT": hdr})
        assert r.status_code == 402 and r.json()["error"] == "payment_invalid" and calls == []
    run(go())


def test_valid_txid_rules():
    assert chainmod.valid_txid("a" * 64, "testnet") and not chainmod.valid_txid("A" * 64, "testnet")
    assert not chainmod.valid_txid("mock_" + "a" * 32, "testnet") and chainmod.valid_txid("mock_" + "a" * 32, "mock")
    assert not chainmod.valid_txid("../x", "mock") and not chainmod.valid_txid(None, "mock")


def test_testnet_get_tx_refuses_path_steering(run):
    from sesamek.config import load_settings
    s = load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "mock"})
    ch = chainmod.KaspaTN10.__new__(chainmod.KaspaTN10)
    ch.s = s
    ch._rest_lock = None
    ch.http = None                       # would crash if reached
    assert run(ch.get_tx("../addresses/x/balance")) is None


def test_challenge_table_bounded_and_purged(run):
    async def go():
        sk, c = make(RL_CHALLENGE_PER_MIN=100000)
        sk.store.MAX_LIVE_CHALLENGES = 50
        codes = [(await c.get("/v1/brief")).status_code for _ in range(60)]
        assert codes.count(402) == 50 and codes.count(429) == 10
        n = sk.store.db.execute("SELECT COUNT(*) FROM challenges").fetchone()[0]
        assert n == 50
        sk.store.db.execute("UPDATE challenges SET expires=0")
        assert (await c.get("/v1/brief")).status_code == 402          # expired unused rows purged on insert
        assert sk.store.db.execute("SELECT COUNT(*) FROM challenges").fetchone()[0] == 1
    run(go())


def test_challenge_rate_limit_per_client(run):
    async def go():
        sk, c = make(RL_CHALLENGE_PER_MIN=5)
        codes = [(await c.get("/signal/orderbook")).status_code for _ in range(8)]
        assert codes == [402] * 5 + [429] * 3
    run(go())


def test_admin_token_enforced_when_set(run):
    async def go():
        sk, c = make(ADMIN_TOKEN="s3cret")
        for path in ("/api/agent/step", "/api/anchor", "/api/demo/killer", "/api/agent/burst"):
            assert (await c.post(path)).status_code == 401
        assert (await c.post("/api/agent/auto", json={"on": False})).status_code == 401
        h = {"X-Admin-Token": "wrong"}
        assert (await c.post("/api/demo/killer", headers=h)).status_code == 401
        assert (await c.post("/api/demo/killer", headers={"X-Admin-Token": "s3cret"})).status_code == 200
        assert (await c.get("/api/state")).status_code == 200            # read-only stays open
    run(go())


def test_testnet_without_admin_token_refuses(run):
    async def go():
        sk, c = make()
        sk.s.mode, sk.s.admin_token = "testnet", ""
        r = await c.post("/api/agent/burst")
        assert r.status_code == 403 and r.json()["error"] == "admin_token_not_configured"
    run(go())


def test_symbol_validation(run):
    async def go():
        sk, c = make()
        assert (await c.get("/signal/ticker?symbol=FOO")).status_code == 400
        r = await c.get("/signal/ticker?symbol=kasusdt")
        assert r.status_code == 200 and r.json()["symbol"] == "KASUSDT"
        assert (await c.get("/signal?name=ticker&symbol=BTCUSDT")).status_code == 400
        assert (await c.get("/signal?name=ticker")).status_code == 200
    run(go())


def test_mock_default_is_offline_in_every_module():
    code = ("import os;os.environ.pop('KASPA_MODE',None);"
            "from sesamek.intel import news,market_data,onchain,sentiment as s;"
            "print(news._is_mock(None),market_data._mock_on(None),onchain.is_mock(None),s._is_mock(None))")
    env = {k: v for k, v in os.environ.items() if k != "KASPA_MODE"}
    out = subprocess.run([sys.executable, "-I", "-c", f"import sys;sys.path.insert(0,{str(ROOT)!r});" + code],
                         capture_output=True, text=True, env=env, cwd=str(ROOT)).stdout.split()
    assert out == ["True"] * 4
    os.environ["KASPA_MODE"] = "testnet"
    try:
        assert not news._is_mock(None) and not market_data._mock_on(None)
    finally:
        os.environ.pop("KASPA_MODE")


def test_mock_has_no_mainnet_address(run):
    async def go():
        sk, c = make()
        i = (await c.get("/api/intel")).json()
        assert i["whales"] and all(w["address"].startswith("kaspatest:") for w in i["whales"])
        assert i["chain"]["network"] == "mock-fixture"
        assert "kaspa:" not in str([w["address"] for w in i["whales"]])
    run(go())


def _hammer(fn, hosts_hits, n=4):
    ts = []
    th = [threading.Thread(target=lambda: ts.append((fn(), time.monotonic()))) for _ in range(n)]
    [t.start() for t in th]
    [t.join() for t in th]


def test_news_throttle_is_thread_safe(monkeypatch):
    news._last_hit.clear()
    monkeypatch.setattr(news, "MIN_INTERVAL", 0.15)
    stamps = []
    lock = threading.Lock()

    def hit():
        news._throttle("h")
        with lock:
            stamps.append(time.monotonic())
    th = [threading.Thread(target=hit) for _ in range(4)]
    [t.start() for t in th]
    [t.join() for t in th]
    stamps.sort()
    assert all(b - a >= 0.14 for a, b in zip(stamps, stamps[1:]))


def test_market_throttle_is_thread_safe(monkeypatch):
    market_data._last_req.clear()
    monkeypatch.setattr(market_data, "MIN_INTERVAL", 0.15)
    stamps = []
    lock = threading.Lock()

    def handler(req):
        with lock:
            stamps.append(time.monotonic())
        return httpx.Response(200, json={})
    cl = httpx.Client(transport=httpx.MockTransport(handler))
    th = [threading.Thread(target=lambda: market_data._get(cl, "https://x.test/a", {})) for _ in range(4)]
    [t.start() for t in th]
    [t.join() for t in th]
    stamps.sort()
    assert len(stamps) == 4 and all(b - a >= 0.14 for a, b in zip(stamps, stamps[1:]))


def test_news_redirect_rechecks_robots_on_new_host(tmp_path, monkeypatch):
    monkeypatch.setattr(news, "MIN_INTERVAL", 0.0)
    news._last_hit.clear()
    seen = []

    def handler(req: httpx.Request):
        seen.append(str(req.url))
        if req.url.host == "a.test" and req.url.path == "/feed":
            return httpx.Response(302, headers={"location": "https://b.test/feed"})
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /feed\n" if req.url.host == "b.test" else "")
        return httpx.Response(200, content=b"<rss/>")
    cl = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(RuntimeError):
        news._get(cl, "https://a.test/feed", tmp_path)
    assert "https://b.test/robots.txt" in seen and "https://b.test/feed" not in seen


def test_news_redirect_limit_and_non_https(tmp_path, monkeypatch):
    monkeypatch.setattr(news, "MIN_INTERVAL", 0.0)
    cl = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": "/again"})))
    with pytest.raises(RuntimeError):
        news._get(cl, "https://a.test/x")
    cl2 = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": "http://a.test/x"})))
    with pytest.raises(RuntimeError):
        news._get(cl2, "https://a.test/x")


def test_news_body_capped_while_streaming(monkeypatch):
    monkeypatch.setattr(news, "MIN_INTERVAL", 0.0)
    monkeypatch.setattr(news, "MAX_BYTES", 1000)
    def gen():
        for _ in range(500):
            yield b"x" * 100
    cl = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=gen())))
    r = news._get(cl, "https://a.test/x")
    assert r.status_code == 200 and 1000 < len(r.content) < 50_000      # stopped early, oversize detectable


def test_sentiment_cache_pruned(tmp_path):
    for i in range(30):
        (tmp_path / f"{i}.json").write_text("{}")
        os.utime(tmp_path / f"{i}.json", (1000 + i, 1000 + i))
    old = tmp_path / "old.json"
    old.write_text("{}")
    os.utime(old, (1, 1))
    removed = sentiment.prune_cache(tmp_path, max_files=10, max_age_s=10**9 if False else 3600 * 24 * 365 * 100)
    assert len(list(tmp_path.glob("*.json"))) == 10 and removed == 21
    (tmp_path / "x.json").write_text("{}")
    os.utime(tmp_path / "x.json", (1, 1))
    assert sentiment.prune_cache(tmp_path, max_files=100, max_age_s=60) >= 1


def test_llm_backoff_after_repeated_failures(tmp_path):
    sentiment._llm_state.update(fails=0, until=0.0)
    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        raise RuntimeError("down")
    items = [{"id": "i1", "source": "s", "title": "Kaspa upgrade", "url": "https://x.test/1",
              "published_ts": 1, "summary": "", "fetched_ts": 1}]
    cl = httpx.Client(transport=httpx.MockTransport(boom))
    for _ in range(4):
        sentiment.score_items(items, llm="auto", mock=False, http=cl, cache_dir=tmp_path)
    first = calls["n"]
    assert first == sentiment.LLM_BACKOFF_AFTER             # then backed off: no more calls
    sentiment.score_items(items, llm="auto", mock=False, http=cl, cache_dir=tmp_path)
    assert calls["n"] == first
    sentiment._llm_state.update(fails=0, until=0.0)
