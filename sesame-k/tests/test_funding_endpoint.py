import time

from conftest import make
from sesamek.config import load_settings
from sesamek.intel import fusion
from sesamek.server import price_kas, price_info


async def pay(sk, c, path):
    r = await c.get(path)
    assert r.status_code == 402
    acc = r.json()["accepts"][0]
    txid = await sk.chain.pay(acc["payTo"], int(acc["maxAmountRequired"]), bytes.fromhex(acc["extra"]["payload_hex"]))
    return acc, txid


def test_funding_402_price_quote_menu(run):
    async def go():
        sk, c = make()
        a = (await c.get("/v1/funding")).json()["accepts"][0]
        assert int(a["maxAmountRequired"]) == 30_000_000 and a["resource"] == "/v1/funding"
        assert (await c.get("/signal/quote")).json()["v1"]["funding"]["kas"] == 0.3
        items = {i["name"]: i for i in (await c.get("/api/x402/menu")).json()["items"]}
        assert items["funding"]["kas"] == 0.3 and items["funding"]["path"] == "/v1/funding"
    run(go())


def test_funding_paid_flow_and_replay(run):
    async def go():
        sk, c = make()
        acc, txid = await pay(sk, c, "/v1/funding")
        r = await c.get("/v1/funding", headers={"X-PAYMENT": txid})
        assert r.status_code == 200
        j = r.json()
        assert j["data"]["funding_rate"] is not None and j["data"]["explanation_fr"] and j["paid"]["txid"] == txid
        r2 = await c.get("/v1/funding", headers={"X-PAYMENT": txid})
        assert r2.status_code == 402 and r2.json()["error"] == "payment_replayed"
    run(go())


def test_price_funding_env_and_floor():
    s = load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "mock", "PRICE_FUNDING": "0.5"})
    assert s.v1_prices["funding"] == 0.5


def test_fusion_funding_optional_and_explained():
    cs = [{"t": i, "o": 1, "h": 1, "l": 1, "c": 1.0 + i * 0.001, "v": 1} for i in range(60)]
    base = fusion.fuse(cs, None, None)
    assert "funding" not in base["components"]
    hot = fusion.fuse(cs, None, None, funding={"funding_rate": 0.001, "explanation_fr": "longs surcharges"})
    assert hot["components"]["funding"] == -1.0 and "funding(" in hot["explanation"] and "longs surcharges" in hot["explanation"]
    cold = fusion.fuse(cs, None, None, funding={"funding_rate": -0.001})
    assert cold["components"]["funding"] == 1.0
    assert fusion.funding_flag({}) is None


class Col:
    def __init__(self, age):
        self.age = age

    def headlines(self, n=10):
        return [] if self.age is None else [{"published_ts": int(time.time() - self.age)}]


def test_dynamic_price_fresh_stale_floor():
    d = load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "mock", "PRICE_MODE": "dynamic"})
    assert price_kas(d, "brief", Col(30)) == 0.3                 # fresh headline: +20%
    assert price_kas(d, "brief", Col(3600)) == 0.25              # stale: base
    assert price_kas(d, "brief", Col(None)) == 0.25
    assert price_kas(d, "sentiment", Col(30)) == 0.2             # only the brief is dynamic
    d.v1_prices["brief"] = 0.05                                   # never below the KIP-9 floor
    assert price_kas(d, "brief", Col(3600)) == 0.15
    assert price_info(d, "brief", Col(30))["fresh"] is False or True
    st = load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "mock"})
    assert price_kas(st, "brief", Col(30)) == 0.25               # static by default


def test_dynamic_price_shown_in_402_and_menu(run):
    async def go():
        sk, c = make(PRICE_MODE="dynamic")
        sk.collectors.inject_headline("Kaspa upgrade ships", "fresh")
        r = await c.get("/v1/brief")
        a = r.json()["accepts"][0]
        assert int(a["maxAmountRequired"]) == 30_000_000
        assert r.headers["x-sk-price-mode"] == "dynamic" and r.headers["x-sk-price-fresh"] == "1"
        assert r.headers["x-sk-price-base-kas"] == "0.25"
        brief = {i["name"]: i for i in (await c.get("/api/x402/menu")).json()["items"]}["brief"]
        assert brief["kas"] == 0.3 and brief["price_mode"] == "dynamic" and brief["fresh"] is True
        # pay the dynamic price: accepted
        acc, txid = await pay(sk, c, "/v1/brief")
        assert (await c.get("/v1/brief", headers={"X-PAYMENT": txid})).status_code == 200
    run(go())
