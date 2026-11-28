"""Economic gate (sesamek/econ.py): the agent refuses to buy a signal that is not worth its price."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import make  # noqa: E402

from sesamek import econ  # noqa: E402
from sesamek.agent import anchor_root, verify_decision  # noqa: E402


def candles(step, n=120, p0=0.12):
    out, p = [], p0
    for i in range(n):
        p *= 1 + (step if i % 2 else -step)
        out.append({"t": i * 60, "o": p, "h": p, "l": p, "c": p, "v": 1000.0})
    return out


def with_market(sk, step):
    async def fake():
        return candles(step), "test"
    sk.market.candles = fake


def kw(**o):
    d = dict(vol=0.003, conf=0.6, notional=20000, budget_left_kas=20, age_s=None)
    d.update(o)
    return d


def test_pure_buy_when_ev_high():
    g = econ.evaluate("orderbook", 0.2, **kw())
    assert g["decision"] == "BUY" and g["ev_kas"] > g["cost_kas"] * 1.5 and g["cost_kas"] == 0.202
    assert g["message"].startswith("ACHAT")


def test_pure_each_skip_reason():
    assert econ.evaluate("orderbook", 0.2, **kw(vol=0.0001))["reason_code"] == "skip_flat_market"
    assert econ.evaluate("orderbook", 0.2, **kw(age_s=30))["reason_code"] == "skip_redundant"
    assert econ.evaluate("orderbook", 0.2, **kw(budget_left_kas=0.1))["reason_code"] == "skip_budget"
    g = econ.evaluate("orderbook", 0.2, **kw(vol=0.0006, notional=3000))
    assert g["reason_code"] == "skip_ev_below_cost" and g["decision"] == "SKIP"
    assert "coût" in g["message"] and "gain attendu" in g["message"] and "KAS" in g["message"]
    assert set(econ.REASONS) == {"skip_ev_below_cost", "skip_redundant", "skip_budget", "skip_flat_market"}


def test_stale_info_is_worth_more_than_fresh():
    fresh = econ.evaluate("orderbook", 0.2, **kw(age_s=200))["ev_kas"]
    stale = econ.evaluate("orderbook", 0.2, **kw(age_s=3600))["ev_kas"]
    assert stale > fresh


def test_cycle_buys_in_volatile_market(run):
    async def go():
        sk, c = make()
        with_market(sk, 0.0035)
        r = await sk.agent.cycle()
        e = r["econ"]
        assert e["verdict"] == "BUY" and r["decision"]["econ"] == e
        assert len(r["decision"]["signals_bought"]) >= 1 and len(sk.store.payments()) >= 1
        st = (await c.get("/api/state")).json()
        assert st["econ"]["n_buy"] >= 1 and st["decisions"][0]["econ"]["verdict"] == "BUY"
    run(go())


def test_cycle_skips_flat_market_and_pays_nothing(run):
    async def go():
        sk, c = make()
        with_market(sk, 0.0001)
        r = await sk.agent.cycle()
        assert r["econ"]["verdict"] == "SKIP" and r["econ"]["gates"][0]["reason_code"] == "skip_flat_market"
        assert r["decision"]["signals_bought"] == [] and sk.store.payments() == []
        assert "marché plat" in r["econ"]["message"] and r["econ"]["saved_kas"] > 0
    run(go())


def test_second_cycle_is_redundant(run):
    async def go():
        sk, c = make()
        with_market(sk, 0.0035)
        await sk.agent.cycle()
        n = len(sk.store.payments())
        r = await sk.agent.cycle()
        by = {g["signal"]: g for g in r["econ"]["gates"]}
        assert by["orderbook"]["reason_code"] == "skip_redundant"        # bought a moment ago: not bought again
        assert len(sk.store.payments()) == n + sum(g["decision"] == "BUY" for g in by.values())
        assert all(b["name"] != "orderbook" for b in r["decision"]["signals_bought"])
    run(go())


def test_budget_respected_and_llm_cannot_force_buy(run):
    async def go():
        sk, c = make(MAX_KAS_PER_HOUR=0.1)
        with_market(sk, 0.0035)

        async def greedy(ctx):
            return ["orderbook", "volatility"], "buy everything", "gemini"
        sk.llm.choose = greedy
        r = await sk.agent.cycle()
        assert {g["reason_code"] for g in r["econ"]["gates"]} == {"skip_budget"}
        assert sk.store.payments() == [] and sk.store.spent_last_hour() == 0
    run(go())


def test_llm_cannot_force_buy_in_flat_market_and_may_only_drop(run):
    async def go():
        sk, c = make()
        with_market(sk, 0.0001)

        async def greedy(ctx):
            assert "econ" in ctx and set(ctx["econ"]) == {"orderbook", "volatility"}   # gate numbers are handed to the LLM
            return ["orderbook"], "force", "gemini"
        sk.llm.choose = greedy
        r = await sk.agent.cycle()
        assert sk.store.payments() == [] and r["econ"]["gates"][0]["reason_code"] == "skip_flat_market"
        with_market(sk, 0.0035)

        async def shy(ctx):
            return [], "keep my KAS", "gemini"
        sk.llm.choose = shy
        r = await sk.agent.cycle()
        assert sk.store.payments() == []
        assert {g["reason_code"] for g in r["econ"]["gates"]} == {"skip_llm"}      # an override toward SKIP, recorded
    run(go())


def test_skipped_decision_is_anchored_and_verifiable(run):
    async def go():
        sk, c = make()
        with_market(sk, 0.0001)
        r = await sk.agent.cycle()
        did = r["decision"]["id"]
        assert r["econ"]["verdict"] == "SKIP"
        info = await anchor_root(sk)
        assert info["n"] == 1
        v = await verify_decision(sk, did)
        assert v["match"] is True and v["anchored"] is True
        row = sk.store.get_decision(did)
        j = json.loads(row["json"]); j["econ"]["verdict"] = "BUY"          # rewriting the frugality record is detected
        sk.store.db.execute("UPDATE decisions SET json=? WHERE id=?", (json.dumps(j, sort_keys=True, separators=(",", ":")), did))
        sk.store.db.commit()
        assert (await verify_decision(sk, did))["match"] is False
    run(go())


def test_preview_endpoint_and_step_response(run):
    async def go():
        sk, c = make()
        with_market(sk, 0.0001)
        g = (await c.get("/api/econ/preview/orderbook")).json()
        assert g["decision"] == "SKIP" and g["reason_code"] == "skip_flat_market"
        assert (await c.get("/api/econ/preview/nope")).status_code == 404
        j = (await c.post("/api/agent/step")).json()
        assert j["econ"]["verdict"] == "SKIP"
    run(go())
