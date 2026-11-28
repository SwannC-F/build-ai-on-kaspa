import json
import httpx
import pytest
from sesamek.intel import onchain as oc
from sesamek.intel.contracts import validate


@pytest.fixture(autouse=True)
def iso(tmp_path, monkeypatch):
    monkeypatch.setattr(oc, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(oc, "WATCHLIST_FILE", tmp_path / "nowl.json")
    monkeypatch.delenv("KASPA_WATCHLIST", raising=False)
    oc._last_req.clear()


def client(fx=None):
    fx = fx or oc._fixture()
    def h(req):
        p = req.url.path
        m = {"/info/hashrate": fx["hashrate"], "/info/blockdag": fx["blockdag"],
             "/info/fee-estimate": fx["fee"], "/info/price": fx["price"]}
        if p in m:
            return httpx.Response(200, json=m[p])
        if p.endswith("/full-transactions"):
            assert req.url.params["limit"] == "5"
            return httpx.Response(200, json=fx["address_txs"])
        if p.startswith("/transactions/"):
            if p.endswith("0" * 64):
                return httpx.Response(404, json={"detail": "Transaction not found"})
            return httpx.Response(200, json={"transaction_id": p.split("/")[-1], "payload": "abcd", "is_accepted": True,
                                             "block_time": 1, "outputs": [{"amount": 5, "script_public_key_address": "kaspatest:qx"}]})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(h))


def test_mock_pulse_valid():
    p = oc.fetch_chain_pulse(mock=True)
    assert validate("ChainPulse", p) == []
    assert p["hashrate"] > 1e15 and p["network"] == "mock-fixture"


def test_env_mock_default(monkeypatch):
    monkeypatch.setenv("KASPA_MODE", "mock")
    assert oc.fetch_chain_pulse()["daa_score"] > 0


def test_live_pulse_parsing_via_http():
    p = oc.fetch_chain_pulse(mock=False, http=client())
    assert validate("ChainPulse", p) == []
    assert p["fee_estimate"] == 100 and p["price"] == pytest.approx(0.02630694)
    assert p["hashrate"] == pytest.approx(319411.1766885574e12)


def test_pulse_cached(monkeypatch):
    n = {"c": 0}
    base = client()
    def counting(req):
        n["c"] += 1
        return base._transport.handle_request(req)
    c = httpx.Client(transport=httpx.MockTransport(counting))
    oc.fetch_chain_pulse(mock=False, http=c)
    oc.fetch_chain_pulse(mock=False, http=c)
    assert n["c"] == 4


def test_whales_mock_demo():
    ev = oc.watch_whales(mock=True)
    assert [e["txid"] for e in ev] == ["aa11", "bb22"]
    assert ev[0]["direction"] == "in" and ev[1]["direction"] == "out"
    assert all(validate("WhaleEvent", e) == [] for e in ev)
    assert "DEMO" in ev[0]["label"]


def test_whales_min_kas_filter():
    assert len(oc.watch_whales(mock=True, min_kas=0.5)) == 3
    assert oc.watch_whales(mock=True, min_kas=10**9) == []


def test_live_whales_http_and_net_flow():
    ev = oc.watch_whales(["kaspa:qdemo_watch"], min_kas=100000, mock=False, http=client())
    assert {e["txid"]: e["amount_kas"] for e in ev} == {"aa11": 250000.0, "bb22": 200000.0}


def test_live_rejects_non_mainnet_and_empty_default():
    assert oc.watch_whales(["kaspatest:qabc"], mock=False, http=client()) == []
    assert oc.watch_whales(mock=False, http=client()) == []   # no unsourced default watchlist


def test_env_watchlist(monkeypatch):
    monkeypatch.setenv("KASPA_WATCHLIST", "kaspa:qa=Foo, kaspa:qb")
    wl = oc.load_watchlist(mock=False)
    assert wl[0]["label"] == "Foo" and len(wl) == 2


def test_http_error_skipped():
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert oc.watch_whales(["kaspa:qx"], mock=False, http=c) == []


def test_tn10_verify():
    t = oc.verify_tn10_tx("ab" * 32, http=client())
    assert t["accepted"] and t["outputs"] == [{"addr": "kaspatest:qx", "sompi": 5}] and t["payload"] == b"\xab\xcd"
    assert oc.verify_tn10_tx("0" * 64, http=client()) is None
    assert oc.verify_tn10_tx("nothex", http=client()) is None
    assert oc.verify_tn10_tx("ab" * 32, mock=True) is None


def test_onchain_score():
    ev = oc.watch_whales(mock=True)
    assert -1 <= oc.onchain_score(None, ev) <= 1
    assert oc.onchain_score(None, []) == 0.0
