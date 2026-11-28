"""./run.sh frugal : the economic gate in action, mock chain, no server, no network.
Flat market -> SKIP (reason + numbers), volatile market -> BUY, same signal again -> SKIP redundant, tiny budget -> SKIP budget.
Every decision (SKIP included) is hashed, anchored and verified."""
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.update(KASPA_MODE="mock", MARKET="synthetic", LLM="rules", ANCHOR_EVERY="0", DB_PATH=":memory:", COLLECT="0")

import httpx  # noqa: E402

from sesamek.agent import Agent, anchor_root, verify_decision  # noqa: E402
from sesamek.app import create_app  # noqa: E402
from sesamek.config import load_settings  # noqa: E402


def candles(step, n=120, p0=0.12):
    """Deterministic 1-minute candles: alternating +/- step returns (vol ~ step)."""
    out, p = [], p0
    for i in range(n):
        p *= 1 + (step if i % 2 else -step)
        out.append({"t": i * 60, "o": p, "h": p, "l": p, "c": p, "v": 1000.0})
    return out


def show(title, r):
    e, d = r["econ"], r["decision"]
    print(f"\n== {title}")
    for g in e["gates"]:
        print(f"   [{g['decision']:4}] {g['signal']:<10} {g['reason_code']}")
        print(f"          {g['message']}")
    if not e["gates"]:
        print("   (aucun signal payant envisagé)")
    paid = sum(b["sompi"] for b in d["signals_bought"]) / 1e8
    print(f"   -> action papier {d['action']} ({d['reason_code']}), payé {paid:.2f} KAS, id {d['id']}")


async def main():
    s = load_settings(env_path="/nonexistent", environ=dict(os.environ))
    app = create_app(s, agent_client=None)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://frugal")
    sk = app.state.sk
    sk.agent = Agent(sk, client)
    cur = {"c": candles(0.0001)}

    async def fake():
        return cur["c"], "demo"
    sk.market.candles = fake
    print(f"SESAME-K frugal : marge x{s.econ_margin}, frais {s.econ_fee_kas} KAS, budget {s.max_kas_per_hour} KAS/h (chaîne simulée)")
    ids = []
    steps = [("1. marché plat (vol 0,01 %/min)", 0.0001), ("2. marché volatil (vol 0,35 %/min) : l'agent achète", 0.0035),
             ("3. même marché volatil, 3 s plus tard : information redondante", 0.0035)]
    for title, step in steps:
        cur["c"] = candles(step)
        r = await sk.agent.cycle()
        show(title, r)
        ids.append(r["decision"]["id"])
    s.max_kas_per_hour = sk.store.spent_last_hour() / 1e8 + 0.1        # almost no budget left
    sk.agent.last_buy.clear()

    async def greedy(ctx):           # a (fake) LLM that wants to buy everything: it cannot get past the gate
        return list(ctx["prices"]), "je veux tout acheter", "gemini"
    sk.llm.choose = greedy
    r = await sk.agent.cycle()
    show("4. un LLM veut tout acheter, mais le budget horaire est presque épuisé (0,10 KAS)", r)
    ids.append(r["decision"]["id"])
    info = await anchor_root(sk)
    print(f"\n== ancrage : {info['n']} décisions (SKIP inclus) dans une racine Merkle {info['root'][:16]}...")
    for did in ids:
        v = await verify_decision(sk, did)
        e = (await asyncio.to_thread(sk.store.get_decision, did))["json"]
        print(f"   {did}  match={v['match']}  verdict={__import__('json').loads(e)['econ']['verdict']}")
    st = app.state.sk
    n_buy = sum(1 for i in ids if __import__('json').loads(st.store.get_decision(i)["json"])["econ"]["verdict"] == "BUY")
    print(f"\nBilan : {n_buy} achat(s), {len(ids) - n_buy} refus ; chaque refus est ancré : le track record prouve la frugalité.")
    await client.aclose()


asyncio.run(main())
