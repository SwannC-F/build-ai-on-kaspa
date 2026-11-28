import json

import pytest

from conftest import make
from sesamek import anchor as A
from sesamek import trackrecord as T
from sesamek.agent import anchor_root


async def _setup(n=3, batches=1):
    sk, _ = make(CYCLE_SECONDS=1)
    for _ in range(batches):
        for _ in range(n):
            await sk.agent.cycle()
        await anchor_root(sk)
    return sk


def test_parse_sk1_edge_cases():
    root = "ab" * 32
    p = A.anchor_payload(root)
    assert T.parse_sk1(p) == root
    assert T.parse_sk1(p.hex()) == root
    assert T.parse_sk1("0x" + p.hex()) == root
    assert T.parse_sk1(None) is None
    assert T.parse_sk1(b"") is None
    assert T.parse_sk1(b"SK2" + bytes.fromhex(root)) is None
    assert T.parse_sk1(p + b"\x00") is None          # trailing byte
    assert T.parse_sk1(p[:-1]) is None               # truncated
    assert T.parse_sk1("zz") is None                 # bad hex
    assert T.parse_sk1(12345) is None


def test_explorer_url():
    assert T.explorer_url("a" * 64) == "https://explorer-tn10.kaspa.org/txs/" + "a" * 64
    assert T.explorer_url("mock_" + "a" * 32) is None
    assert T.explorer_url(None) is None


def test_valid_and_stats(run):
    async def go():
        sk = await _setup(3, batches=2)
        r = await T.verify_track_record(sk.store, sk.chain)
        assert [b["status"] for b in r["batches"]] == [T.VALID, T.VALID]
        s = r["summary"]
        assert s["decisions_anchored"] == 6 and s["pct_verified"] == 100.0
        assert s["first_anchor_ts"] <= s["last_anchor_ts"] and s["pnl_paper"] is not None
    run(go())


def test_tampered_real_log(run):
    async def go():
        sk = await _setup()
        row = sk.store.decisions()[0]
        d = json.loads(row["json"]); d["price"] = 999.0
        sk.store.db.execute("UPDATE decisions SET json=? WHERE id=?", (A.canonical(d), row["id"]))
        r = await T.verify_track_record(sk.store, sk.chain)
        b = r["batches"][0]
        assert b["status"] == T.TAMPERED and row["id"] in b["bad_decisions"]
        assert r["summary"]["pct_verified"] == 0.0
    run(go())


def test_deleted_decision_is_tampered(run):
    async def go():
        sk = await _setup()
        sk.store.db.execute("DELETE FROM decisions WHERE id=?", (sk.store.decisions()[0]["id"],))
        assert (await T.verify_track_record(sk.store, sk.chain))["batches"][0]["status"] == T.TAMPERED
    run(go())


def test_missing_on_chain(run):
    async def go():
        sk = await _setup()
        sk.chain.txs.clear()
        b = (await T.verify_track_record(sk.store, sk.chain))["batches"][0]
        assert b["status"] == T.MISSING and b["reason"] == "anchor_tx_not_found"
    run(go())


def test_tx_without_sk1_is_missing(run):
    async def go():
        sk = await _setup()
        txid = sk.store.batches()[0]["txid"]
        sk.chain.txs[txid]["payload"] = b"hello"
        assert (await T.verify_track_record(sk.store, sk.chain))["batches"][0]["status"] == T.MISSING
    run(go())


def test_onchain_root_differs_is_tampered(run):
    async def go():
        sk = await _setup()
        txid = sk.store.batches()[0]["txid"]
        sk.chain.txs[txid]["payload"] = A.anchor_payload("00" * 32)
        assert (await T.verify_track_record(sk.store, sk.chain))["batches"][0]["status"] == T.TAMPERED
    run(go())


def test_scanned_payloads_and_unknown_anchor(run):
    async def go():
        sk = await _setup()
        txid = sk.store.batches()[0]["txid"]
        sk.chain.txs.clear()                       # chain lookup would fail; scan supplies the payload
        pl = A.anchor_payload(sk.store.get_batch(1)["root"]).hex()
        r = await T.verify_track_record(sk.store, sk.chain, scanned={txid: pl, "f" * 64: A.anchor_payload("11" * 32).hex()})
        assert r["batches"][0]["status"] == T.VALID
        assert [x["txid"] for x in r["unknown_onchain_anchors"]] == ["f" * 64]
    run(go())


def test_tamper_demo_leaves_real_log_untouched(run):
    async def go():
        sk = await _setup()
        before = [dict(r) for r in sk.store.decisions(100)]
        r = await T.tamper_demo(sk.store, sk.chain)
        assert r["before"] == T.VALID and r["after"] == T.TAMPERED and r["real_log_modified"] is False
        assert [dict(x) for x in sk.store.decisions(100)] == before
        assert (await T.verify_track_record(sk.store, sk.chain))["batches"][0]["status"] == T.VALID
    run(go())


def test_tamper_demo_no_batch(run):
    async def go():
        sk, _ = make()
        assert (await T.tamper_demo(sk.store, sk.chain))["error"] == "no_anchored_batch"
    run(go())


def test_empty_store(run):
    async def go():
        sk, _ = make()
        s = (await T.verify_track_record(sk.store, sk.chain))["summary"]
        assert s["batches"] == 0 and s["pct_verified"] is None
    run(go())
