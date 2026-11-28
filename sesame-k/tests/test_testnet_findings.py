"""TN10 findings (research/TESTNET_FINDINGS.md): price floor, payment_pending, anchor pending indexation."""
import httpx
import pytest

from conftest import make, ENV
from sesamek import server as srv
from sesamek import trackrecord as T
from sesamek.agent import anchor_root, verify_decision, Agent
from sesamek.config import load_settings, NetworkGuardError, MIN_TESTNET_PRICE_KAS

TN = {"KASPA_MODE": "testnet", "KASPA_PRIVKEY": "x", "KASPA_ADDRESS": "kaspatest:qq", "KASPA_REST": "https://api-tn10.kaspa.org"}


@pytest.mark.parametrize("var", ["PRICE_SENTIMENT", "PRICE_BRIEF", "PRICE_ORDERBOOK", "PRICE_VOLATILITY"])
def test_testnet_refuses_price_below_floor(var):
    with pytest.raises(NetworkGuardError, match="KIP-9"):
        load_settings(env_path="/nonexistent", environ={**TN, var: "0.05"})
    with pytest.raises(NetworkGuardError):
        load_settings(env_path="/nonexistent", environ={**TN, var: "0.14"})


def test_testnet_default_prices_ok_and_mock_any_price():
    s = load_settings(env_path="/nonexistent", environ=TN)
    assert s.v1_prices == {"sentiment": 0.2, "brief": 0.25, "funding": 0.3} and s.prices == {"orderbook": 0.2, "volatility": 0.3}
    assert min({**s.prices, **s.v1_prices}.values()) >= MIN_TESTNET_PRICE_KAS
    m = load_settings(env_path="/nonexistent", environ={**ENV, "PRICE_SENTIMENT": "0.01"})
    assert m.v1_prices["sentiment"] == 0.01


def test_payment_pending_is_distinct_and_retried_by_agent(run, monkeypatch):
    async def go():
        sk, client = make()
        sk.s.mode = "testnet"                       # fetch_tx would poll 30x: stub it
        calls = {"n": 0}
        real = srv.fetch_tx

        async def slow(sk_, txid, tries=6):
            calls["n"] += 1
            return None if calls["n"] < 3 else await real(sk_, txid, 1)
        monkeypatch.setattr(srv, "fetch_tx", slow)
        r = await client.get("/v1/brief")
        acc = r.json()["accepts"][0]
        txid = await sk.chain.pay(acc["payTo"], int(acc["maxAmountRequired"]), bytes.fromhex(acc["extra"]["payload_hex"]))
        sk.s.mode = "mock"                          # txid format check is mode-dependent; keep the mock txid valid
        orig = srv.valid_txid
        monkeypatch.setattr(srv, "valid_txid", lambda t, m: orig(t, "mock"))
        sk.s.mode = "testnet"
        r1 = await client.get("/v1/brief", headers={"X-PAYMENT": txid})
        assert r1.status_code == 402 and r1.json()["error"] == "payment_pending"
        assert "accepts" not in r1.json()           # same header is retried, no new challenge
        r2 = await client.get("/v1/brief", headers={"X-PAYMENT": txid})
        assert r2.json()["error"] == "payment_pending"
        r3 = await client.get("/v1/brief", headers={"X-PAYMENT": txid})
        assert r3.status_code == 200
    run(go())


def test_agent_retries_same_header_until_ok(run, monkeypatch):
    async def go():
        sk, client = make()
        seen = []
        real_get = client.get

        async def fake_get(url, headers=None, **kw):
            if headers and "X-PAYMENT" in headers:
                seen.append(headers["X-PAYMENT"])
                if len(seen) < 3:
                    return httpx.Response(402, json={"error": "payment_pending"})
            return await real_get(url, headers=headers, **kw)
        monkeypatch.setattr(client, "get", fake_get)
        async def nosleep(_): return None
        monkeypatch.setattr("sesamek.agent.asyncio.sleep", nosleep)
        sig, info = await sk.agent.buy("orderbook")
        assert len(seen) == 3 and len(set(seen)) == 1 and info["txid"] == seen[0]
    run(go())


def test_agent_http_client_timeout_at_least_90s():
    import re, pathlib
    src = pathlib.Path(srv.__file__).with_name("app.py").read_text()
    assert re.search(r"base_url=s\.base_url, timeout=(\d+)", src) and int(re.search(r"timeout=(\d+)\)", src.split("base_url=s.base_url")[1]).group(1)) >= 90


def test_verify_decision_pending_when_anchor_not_indexed(run):
    async def go():
        sk, _ = make()
        await sk.agent.cycle()
        await anchor_root(sk)
        did = sk.store.decisions()[0]["id"]
        sk.s.mode = "testnet"
        sk.chain.txs.clear()                        # indexer lag: tx not visible yet
        v = await verify_decision(sk, did)
        assert v["pending"] is True and v["match"] is None and v["anchored"] is True and v["reason"] == "anchor_pending_indexation"
    run(go())


def test_trackrecord_pending_not_missing_when_young(run):
    async def go():
        sk, _ = make()
        await sk.agent.cycle()
        await anchor_root(sk)
        sk.chain.txs.clear()
        sk.chain.mode = "testnet"
        r = await T.verify_track_record(sk.store, sk.chain)
        assert r["batches"][0]["status"] == T.PENDING and r["summary"]["batches_pending"] == 1 and r["summary"]["batches_missing"] == 0
        td = await T.tamper_demo(sk.store, sk.chain)
        assert td["pending"] is True
        # old batch with the tx still absent: really MISSING
        sk.store.db.execute("UPDATE batches SET ts=ts-100000")
        r = await T.verify_track_record(sk.store, sk.chain)
        assert r["batches"][0]["status"] == T.MISSING
    run(go())
