"""Regression tests for the review defects: budget race, LLM breaker, SSE ids, validation, REST guard, caches."""
import asyncio
import time

import pytest
from conftest import make
from sesamek.config import NetworkGuardError, load_settings
from sesamek.llm import LLM
from sesamek.paper import PaperBroker
from sesamek.store import Store

H = {}


def test_concurrent_buys_respect_hourly_cap(run):
    async def go():
        sk, c = make(MAX_KAS_PER_HOUR=0.7)       # orderbook costs 0.2 KAS: at most 3 buys fit
        res = await asyncio.gather(*[sk.agent.buy("orderbook") for _ in range(12)], return_exceptions=True)
        ok = [r for r in res if not isinstance(r, Exception)]
        assert len(ok) == 3
        assert sk.store.spent_last_hour() <= 0.7 * 1e8
        assert all("budget" in str(r) for r in res if isinstance(r, Exception))
    run(go())


def test_x402_buy_returns_real_challenge(run):
    async def go():
        sk, c = make()
        r = (await c.post("/api/x402/buy", json={"name": "brief"})).json()
        assert r["challenge"]["status"] == 402 and r["challenge"]["request_id"] == r["request_id"]
        assert r["challenge"]["price_kas"] == 0.25 and r["challenge"]["payTo"]
        assert r["pay_ms"] is not None and r["unlock_ms"] <= r["total_ms"]
    run(go())


def test_llm_circuit_breaker_skips_failed_provider(run):
    async def go():
        s = load_settings(env_path="/nonexistent", environ={"LLM": "ollama", "OLLAMA_URL": "http://127.0.0.1:9"})
        llm = LLM(s)
        calls = []

        async def boom(prompt, as_json):
            calls.append(1)
            raise RuntimeError("down")
        llm._ollama = boom
        assert await llm._ask("x", False) is None
        assert await llm._ask("x", False) is None
        assert len(calls) == 1                    # second call skipped by the breaker
        llm._down["ollama"] = time.monotonic() - 1
        await llm._ask("x", False)
        assert len(calls) == 2
    run(go())


def test_event_ids_monotonic_after_trim_and_stream_since():
    st = Store()
    for _ in range(1999):
        st.emit("x", {})
    pos = st.seq
    for _ in range(3):
        st.emit("y", {})                           # triggers the trim at > 2000
    ids = [e["i"] for e in st.events]
    assert ids == sorted(set(ids)) and st.seq == 2002 and len(st.events) < 2000
    new = st.events_since(pos)
    assert [e["i"] for e in new] == [1999, 2000, 2001]


def test_burst_and_auto_validation(run):
    async def go():
        sk, c = make()
        assert (await c.post("/api/agent/burst", json={"n": "abc"})).status_code == 400
        for bad in ("x", "false", 1, None):
            r = await c.post("/api/agent/auto", json={"on": bad})
            assert r.status_code == 400
        assert sk.agent.auto is False
        assert (await c.post("/api/agent/auto", json={"on": False})).json() == {"auto": False}
    run(go())


def test_testnet_rest_guard():
    base = {"KASPA_MODE": "testnet", "AGENT_PRIVKEY": "0" * 64, "AGENT_ADDR": "kaspatest:qq" + "q" * 40}
    with pytest.raises(NetworkGuardError):
        load_settings(env_path="/nonexistent", environ={**base, "KASPA_REST": "https://api.kaspa.org"})
    with pytest.raises(NetworkGuardError):
        load_settings(env_path="/nonexistent", environ={**base, "KASPA_REST": "https://evil.example/tn10"})


def test_paper_broker_bounded_with_exact_aggregates():
    b = PaperBroker(cash=1e15)
    for i in range(3000):
        b.execute("BUY", 1.0, 1.0)
        b.execute("SELL", 1.0, 1.1 if i % 2 else 0.9)
        b.mark(i, 1.0, 1.0)
    assert len(b.trades) <= 2000 and len(b.curve) <= 5000
    s = b.snapshot(1.0, 1.0)
    assert s["trades"] == 6000 and abs(s["win_rate"] - 0.5) < 1e-9


def test_trackrecord_cached_and_confirmed_txs_not_refetched(run):
    async def go():
        sk, c = make()
        await c.post("/api/agent/step")
        await c.post("/api/anchor")
        calls = []
        anchor_tx = sk.store.batches()[0]["txid"]
        orig = sk.chain.get_tx

        async def counted(txid):
            if txid == anchor_tx:
                calls.append(txid)
            return await orig(txid)
        sk.chain.get_tx = counted
        a = (await c.get("/api/trackrecord")).json()
        n1 = len(calls)
        b = (await c.get("/.well-known/agent.json")).json()
        await c.get("/api/trackrecord")
        assert len(calls) == n1 and a["batches"][0]["status"] == "VALID"
        assert b["trackrecord"]["summary"]["batches_valid"] == 1
        await c.post("/api/agent/step")            # new event: response cache invalidated, tx cache still serves the batch
        await c.get("/api/trackrecord")
        assert len(calls) == n1
    run(go())


def test_features_endpoint_has_values_daa_and_normal_fee(run):
    async def go():
        sk, c = make()
        f = (await c.get("/api/kaspa/features")).json()
        assert f["daa"] and f["fee_sompi_per_gram"]["normal"] and f["values"]["health_label"] and f["explanations"]["fee"]
    run(go())


def test_mock_loopback_open_skips_token_only_when_enabled(run):
    async def go():
        sk, c = make(ADMIN_TOKEN="s3", MOCK_LOOPBACK_OPEN="1")
        sk.s.mock_loopback_open = True
        import httpx
        # ASGITransport default client is 127.0.0.1
        assert (await c.post("/api/anchor")).status_code != 401
        assert (await c.post("/api/anchor", headers={"x-forwarded-for": "9.9.9.9"})).status_code == 401
        sk.s.mock_loopback_open = False
        assert (await c.post("/api/anchor")).status_code == 401
    run(go())


def test_unlock_ms_excludes_llm_wait(run):
    async def go():
        sk, c = make()

        async def slow(signal, sentiment):
            await asyncio.sleep(0.5)
            return {"text": "slow", "provider": "ollama"}
        sk.llm.explain_brief = slow
        _, info = await sk.agent.buy("brief")
        assert info["total_ms"] >= 500 and info["unlock_ms"] < 400
    run(go())
