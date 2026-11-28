import json

from conftest import make
from sesamek.intel import contracts, fusion
from sesamek.intel.collectors import Collectors


async def pay(sk, c, path):
    r = await c.get(path)
    assert r.status_code == 402
    acc = r.json()["accepts"][0]
    txid = await sk.chain.pay(acc["payTo"], int(acc["maxAmountRequired"]), bytes.fromhex(acc["extra"]["payload_hex"]))
    return acc, txid


def test_prices_and_quote(run):
    async def go():
        sk, c = make()
        q = (await c.get("/signal/quote")).json()
        assert q["v1"]["sentiment"]["kas"] == 0.2 and q["v1"]["brief"]["kas"] == 0.25
        assert q["signals"]["orderbook"]["kas"] == 0.2          # legacy untouched
        r = await c.get("/v1/brief")
        a = r.json()["accepts"][0]
        assert r.status_code == 402 and int(a["maxAmountRequired"]) == 25_000_000 and a["resource"] == "/v1/brief"
        a = (await c.get("/v1/sentiment")).json()["accepts"][0]
        assert int(a["maxAmountRequired"]) == 20_000_000 and a["resource"] == "/v1/sentiment"
    run(go())


def test_sentiment_paid_flow_and_replay(run):
    async def go():
        sk, c = make()
        acc, txid = await pay(sk, c, "/v1/sentiment")
        r = await c.get("/v1/sentiment", headers={"X-PAYMENT": txid})
        assert r.status_code == 200
        j = r.json()
        assert contracts.validate("SentimentScore", j["data"]["sentiment"]) == []
        assert j["data"]["headlines"] and j["paid"]["txid"] == txid and j["signature"]
        r2 = await c.get("/v1/sentiment", headers={"X-PAYMENT": txid})
        assert r2.status_code == 402 and r2.json()["error"] == "payment_replayed"
    run(go())


def test_brief_paid_flow_valid_contract(run):
    async def go():
        sk, c = make()
        acc, txid = await pay(sk, c, "/v1/brief")
        r = await c.get("/v1/brief", headers={"X-PAYMENT": txid})
        assert r.status_code == 200
        b = r.json()["data"]
        assert contracts.validate("Brief", b) == []
        assert b["signal"]["action"] in ("BUY", "SELL", "HOLD") and b["explanation"]["text"]
        assert b["mode"] == "mock" and b["whales"] is not None and b["news"]
    run(go())


def test_underpaid_and_cross_resource_rejected(run):
    async def go():
        sk, c = make()
        acc, _ = await pay(sk, c, "/v1/brief")
        cheap = await sk.chain.pay(acc["payTo"], 1_000_000, bytes.fromhex(acc["extra"]["payload_hex"]))
        r = await c.get("/v1/brief", headers={"X-PAYMENT": cheap})
        assert r.status_code == 402 and r.json()["error"] == "payment_underpaid"
        # a /v1/sentiment payment cannot unlock /v1/brief
        acc2, tx2 = await pay(sk, c, "/v1/sentiment")
        r = await c.get("/v1/brief", headers={"X-PAYMENT": tx2})
        assert r.status_code == 402 and r.json()["error"] == "payment_wrong_payload"
    run(go())


def test_killer_demo_flow(run):
    async def go():
        sk, c = make()
        r = await c.post("/api/demo/killer")
        assert r.status_code == 200
        j = r.json()
        assert j["pay"]["sompi"] == 25_000_000 and j["brief_summary"]["sentiment"] == "BULLISH"
        assert j["decision"]["signals_bought"][0]["name"] == "brief"
        assert j["decision"]["action"] in ("BUY", "HOLD") and j["total_ms"] < 5000
        st = (await c.get("/api/state")).json()
        assert st["payments"][0]["resource"] == "brief"
    run(go())


def test_intel_and_backtest_endpoints(run):
    async def go():
        sk, c = make()
        i = (await c.get("/api/intel")).json()
        assert i["mode"] == "mock" and i["timeline"] and i["chain"] and "whales" in i
        b = (await c.get("/api/backtest")).json()
        assert b["report"]["equity_curve"] and b["report"]["buy_hold_curve"] and "note" in b
    run(go())


def test_collectors_mock_refresh_and_failure_isolated(run):
    async def go():
        col = Collectors(mock=True)
        await col.refresh_all()
        assert all(s["ok"] for s in col.status.values())
        assert fusion.fuse(col.candles(), col.sentiment, col.chain, col.whales)["action"] in ("BUY", "SELL", "HOLD")
        col._news = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
        assert await col.run_once("news") is False and col.status["news"]["error"].startswith("RuntimeError")
        col.start()
        await col.stop()
    run(go())


def test_fused_strategy_agent_cycle(run):
    async def go():
        sk, c = make(STRATEGY="fused")
        out = await sk.agent.cycle()
        d = out["decision"]
        assert d["strategy"] == "fused_v1" and d["features"]["momentum"] is not None
    run(go())


def test_demo_headline_has_no_fake_url_and_backtest_has_period(run):
    async def go():
        col = Collectors(mock=True)
        await col.refresh_all()
        it = col.inject_headline("Test demo headline")
        assert it["url"] is None and it["source"] == "demo-mock"
        assert all(not (t.get("url") or "").startswith("https://example.invalid") for t in col.timeline())
        bt = col.get_backtest()
        assert bt["report"]["period"]["days"] >= 1 and bt["candles"] > 0
    run(go())


def test_dashboard_french_and_honest_verify():
    from pathlib import Path
    h = (Path(__file__).parent.parent / "sesamek" / "static" / "dashboard.html").read_text()
    for s in ("Vérifier le hash", "Rafale x5", "MATCH (local, pas encore ancré)", "MATCH on-chain", "explorateur TN10 (testnet seulement)", "Backtest sur "):
        assert s in h
    assert "Backtest 30 d" not in h
