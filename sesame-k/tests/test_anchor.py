import json

import pytest

from conftest import make
from sesamek import anchor as A
from sesamek.agent import anchor_root, verify_decision


def test_hash_canonical_order_independent():
    assert A.decision_hash({"a": 1, "b": [1, 2]}) == A.decision_hash({"b": [1, 2], "a": 1})
    assert A.decision_hash({"a": 1}) != A.decision_hash({"a": 2})
    assert len(A.decision_hash({})) == 64


@pytest.mark.parametrize("n", [1, 2, 3, 5, 8, 9])
def test_merkle_proofs(n):
    leaves = [A.decision_hash({"i": i}) for i in range(n)]
    root = A.merkle_root(leaves)
    for i in range(n):
        assert A.verify_proof(leaves[i], A.merkle_proof(leaves, i), root)
    assert not A.verify_proof(A.decision_hash({"i": 99}), A.merkle_proof(leaves, 0), root)


def test_anchor_payload_is_35_bytes():
    assert len(A.anchor_payload(A.decision_hash({}))) == 35


def test_end_to_end_cycle_anchor_verify(run):
    async def go():
        sk, c = make(CYCLE_SECONDS=1, ECON_REDUNDANT_MIN=0, ECON_MARGIN=0)     # back-to-back cycles: econ gate must not skip (tested in test_econ.py)
        for _ in range(3):
            r = await sk.agent.cycle()
        assert len(sk.store.decisions()) == 3 and len(sk.store.payments()) >= 3
        did = r["decision"]["id"]
        assert (await verify_decision(sk, did))["reason"] == "not_anchored_yet"
        info = await anchor_root(sk)
        assert info["n"] == 3
        v = await verify_decision(sk, did)
        assert v["match"] is True and v["onchain_payload"].startswith(b"SK1".hex())
        # tamper with the stored decision: verify must fail
        row = sk.store.get_decision(did)
        j = json.loads(row["json"]); j["action"] = "SELL" if j["action"] != "SELL" else "BUY"
        sk.store.db.execute("UPDATE decisions SET json=? WHERE id=?", (A.canonical(j), did)); sk.store.db.commit()
        v2 = await verify_decision(sk, did)
        assert v2["match"] is False and v2["reason"] == "decision_json_tampered"
    run(go())


def test_onchain_mismatch_detected(run):
    async def go():
        sk, c = make()
        r = await sk.agent.cycle()
        info = await anchor_root(sk)
        sk.chain.txs[info["txid"]]["payload"] = b"SK1" + bytes(32)
        v = await verify_decision(sk, r["decision"]["id"])
        assert v["match"] is False and v["reason"] == "onchain_payload_mismatch"
    run(go())


def test_auto_anchor_and_api(run):
    async def go():
        sk, c = make(ANCHOR_EVERY=2)
        await c.post("/api/agent/step"); await c.post("/api/agent/step")
        st = (await c.get("/api/state")).json()
        assert st["mode"] == "mock" and len(st["batches"]) == 1
        did = st["decisions"][0]["id"]
        assert (await c.get(f"/api/verify/{did}")).json()["match"] is True
        assert (await c.post("/api/anchor")).status_code == 409   # nothing left
        assert (await c.get("/api/mode")).json()["mode"] == "mock"
        assert "SESAME-K" in (await c.get("/")).text
    run(go())


def test_budget_exhausted_buys_nothing(run):
    async def go():
        sk, c = make(MAX_KAS_PER_HOUR=0.1)
        r = await sk.agent.cycle()
        assert r["decision"]["signals_bought"] == [] and len(sk.store.payments()) == 0
    run(go())


def test_burst(run):
    async def go():
        sk, c = make()
        res = (await c.post("/api/agent/burst", json={"n": 4})).json()
        assert len([x for x in res["calls"] if "txid" in x]) == 4 and res["avg_ms"] is not None
    run(go())
