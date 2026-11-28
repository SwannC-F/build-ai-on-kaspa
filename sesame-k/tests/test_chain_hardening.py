"""Chain hardening: fee rate, exact-UTXO planning, one-tx-per-pay, storage mass, config comments, wRPC flag.
SDK-backed tests build real transactions OFFLINE with synthetic UTXOs (no network, no key of value). Real-network
paths (get_fee_estimate, submit, wRPC lookup against a live node) are UNTESTED until the agent address is funded."""
import asyncio

import pytest

from sesamek import chain as C
from sesamek.config import SOMPI, load_settings, parse_env_value, read_env_file

kaspa = pytest.importorskip("kaspa")
ADDR = "kaspatest:qqdcf32k0vfxgsyet5ldt246q4jaw8scx3sysx0lnstlt6w4m5rc7tsx6em34"


def mkentry(i, amount):
    from kaspa import PrivateKey, UtxoEntryReference, pay_to_address_script
    a = PrivateKey("01" * 32).to_public_key().to_address("testnet")
    return UtxoEntryReference.from_dict({
        "address": a.to_string(), "outpoint": {"transactionId": f"{i:064x}", "index": 0}, "amount": int(amount),
        "scriptPublicKey": pay_to_address_script(a), "blockDaaScore": 1, "isCoinbase": False, "covenantId": None})


def fake(i, amount):                                  # plain RPC-shaped dict for the pure planner
    return {"outpoint": {"transactionId": f"{i:064x}", "index": 0}, "utxoEntry": {"amount": amount}}


# ---- (1) fee = max(estimate, floor)
def test_fee_rate_floor_and_estimate():
    est = {"priorityBucket": {"feerate": 5.0, "estimatedSeconds": 1}, "normalBuckets": [{"feerate": 2.0}],
           "lowBuckets": [{"feerate": 1.0}]}
    assert C.fee_rate_from_estimate(est, "normal", 100) == 100          # estimate below floor -> floor
    assert C.fee_rate_from_estimate({"estimate": est}, "priority", 1) == 5.0
    big = {"priorityBucket": {"feerate": 900.0}, "normalBuckets": [{"feerate": 450.0}], "lowBuckets": [{"feerate": 1}]}
    assert C.fee_rate_from_estimate(big, "normal", 100) == 450.0        # estimate above floor wins
    for junk in (None, {}, {"estimate": {}}, "x", {"normalBuckets": []}):
        assert C.fee_rate_from_estimate(junk, "normal", 100) == 100     # garbled -> floor, never 0


def test_est_fee_matches_sdk_generator():
    from kaspa import Address, PaymentOutput, create_transactions
    for plen in (0, 36, 80):
        fee = C.est_fee(plen, 100)
        r = create_transactions(network_id="testnet-10", entries=[mkentry(1, 25_000_000 + fee)], change_address=Address(ADDR),
                                outputs=[PaymentOutput(Address(ADDR), 25_000_000)], payload=b"x" * plen,
                                priority_fee=0, fee_rate=100.0)
        t = r["transactions"][0]
        assert (int(t.fee_amount), int(t.change_amount), len(r["transactions"])) == (fee, 0, 1)


# ---- KIP-9 numbers
def test_storage_mass_formula_matches_sdk():
    assert kaspa.maximum_standard_transaction_mass() == C.MAX_STANDARD_MASS
    for ins, outs in (([30_000_000], [25_000_000, 4_830_000]), ([5 * SOMPI], [1_000_000, 5 * SOMPI - 1_200_000]),
                      ([25_169_600], [25_000_000])):
        assert abs(kaspa.calculate_storage_mass("testnet-10", ins, outs) - C.storage_mass(ins, outs)) <= 2


def test_small_price_with_change_is_rejected_exact_is_fine():
    assert C.storage_mass([5 * SOMPI], [5_000_000, 5 * SOMPI - 5_200_000]) > C.MAX_STANDARD_MASS  # 0.05 w/ change
    p = 5_000_000
    assert C.storage_mass([C.exact_input_value(p, 36, 100)], [p]) < C.MAX_STANDARD_MASS            # 0.05 exact
    # 0.01 KAS cannot be paid at the 100/g floor even with no change: finding, surfaced by min_exact_price
    assert C.min_exact_price(36, 100) > 1_000_000
    assert C.min_exact_price(36, 100) < 2_000_000


# ---- (2) planner
def test_plan_prefers_exact_then_change_and_skips_unsafe():
    rate, plen, price = 100.0, 36, int(0.25 * SOMPI)
    ex = C.exact_input_value(price, plen, rate)
    ents = [fake(1, 5 * SOMPI), fake(2, ex), fake(3, 30_000_000), fake(4, 2 * SOMPI)]
    plans = C.plan_pay(ents, price, plen, rate)
    assert plans[0].mode == "exact" and C.entry_amount(plans[0].entry) == ex
    assert plans[0].change == 0
    modes = [p.mode for p in plans]
    assert modes[1:] == ["change", "change"]                       # 2 KAS and 5 KAS pass; 0.3 KAS (change .048) skipped
    amounts = [p.amount for p in plans[1:]]
    assert amounts == sorted(amounts) and 30_000_000 not in amounts
    assert all(p.change >= 20_000_000 for p in plans if p.mode == "change")


def test_plan_nothing_when_only_unsafe_utxos():
    assert C.plan_pay([fake(1, 30_000_000)], 25_000_000, 36, 100.0) == []
    assert C.plan_pay([fake(1, int(0.05 * SOMPI))], 5_000_000, 36, 100.0) == []      # too small for price+fee
    # small price: a big UTXO would need change -> storage mass too high -> no plan, caller must split
    assert C.plan_pay([fake(1, 10 * SOMPI)], 5_000_000, 36, 100.0) == []


def test_plan_excludes_pending_outpoints():
    ex = C.exact_input_value(25_000_000, 36, 100.0)
    e = fake(7, ex)
    assert C.plan_pay([e], 25_000_000, 36, 100.0)
    assert C.plan_pay([e], 25_000_000, 36, 100.0, exclude={C.entry_key(e)}) == []


def test_plan_change_fee_follows_storage_mass_and_max_fee():
    plans = C.plan_pay([fake(1, 5 * SOMPI)], 25_000_000, 36, 100.0)
    assert plans and plans[0].est_fee > 1_000_000                  # fee ~ storage mass x rate, not just compute mass
    assert C.plan_pay([fake(1, 5 * SOMPI)], 25_000_000, 36, 100.0, max_fee=1_000_000) == []


def test_exact_value_never_hardcoded_scales_with_rate():
    assert C.exact_input_value(25_000_000, 36, 200) > C.exact_input_value(25_000_000, 36, 100)


def test_split_batches_respect_storage_mass():
    vals = [C.exact_input_value(25_000_000, 36, 100)] * 8
    b = C.plan_split_batches(100 * SOMPI, vals, 100.0)
    assert len(b) > 1 and sum(len(x["outputs"]) for x in b) == 8     # one tx with 8 x 0.25 would exceed the limit
    assert all(x["storage_mass"] <= C.MAX_STANDARD_MASS for x in b)
    with pytest.raises(C.ChainError):
        C.plan_split_batches(1_000_000, vals, 100.0)


def test_default_split_values_skip_infeasible():
    s = load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "mock", "PRICE_SENTIMENT": "0.01"})
    bad = C.infeasible_prices(s)
    assert int(0.01 * SOMPI) in bad and int(0.25 * SOMPI) not in bad
    vals = C.default_split_values(s)
    assert vals and len(vals) % s.split_per_price == 0
    assert min(vals) >= C.min_exact_price(36, s.fee_floor, s.fee_headroom)


# ---- (2b) real SDK builds, offline: exactly one tx
def test_build_exact_is_one_tx_no_change():
    price = 25_000_000
    t, info = C.build_single_tx([mkentry(1, C.exact_input_value(price, 36, 100))], ADDR, ADDR, price, b"x" * 36, 100.0,
                                max_fee=5_000_000, min_change=20_000_000, mode="exact")
    assert info["change"] == 0 and info["outputs"] == 1 and info["mass"] == C.est_mass_1in1out(36)
    assert info["storage_mass"] < C.MAX_STANDARD_MASS and info["fee"] >= C.est_fee(36, 100)


def test_build_refuses_silent_fee_burn():
    price = 25_000_000                                            # 5 KAS input, generator folds change into fee
    with pytest.raises(C.ChainError, match="MAX_FEE_SOMPI"):
        C.build_single_tx([mkentry(1, 5 * SOMPI)], ADDR, ADDR, price, b"x" * 36, 100.0, max_fee=1_000_000,
                          min_change=0, mode="change")


def test_build_refuses_unaffordable_and_mass_overflow():
    with pytest.raises(C.ChainError):
        C.build_single_tx([mkentry(1, 25_000_000)], ADDR, ADDR, 25_000_000, b"x", 100.0, max_fee=5_000_000,
                          min_change=0, mode="exact")           # no room for the fee
    with pytest.raises(C.ChainError):
        C.build_single_tx([mkentry(1, 10 * SOMPI)], ADDR, ADDR, 1_000_000, b"x", 100.0, max_fee=10 ** 9,
                          min_change=0, mode="change")          # storage mass exceeds maximum


def test_build_exact_wrong_mode_with_change_rejected():
    with pytest.raises(C.ChainError):
        C.build_single_tx([mkentry(1, 2 * SOMPI)], ADDR, ADDR, 100_000_000, b"x" * 36, 100.0,
                          max_fee=5_000_000, min_change=0, mode="exact")


def test_build_asserts_single_tx(monkeypatch):
    class R:
        pass
    import kaspa as k
    monkeypatch.setattr(k, "create_transactions", lambda **kw: {"transactions": [R(), R()], "summary": None})
    with pytest.raises(C.ChainError, match="exactly 1 transaction"):
        C.build_single_tx([mkentry(1, SOMPI)], ADDR, ADDR, 1000, b"x", 100.0, max_fee=1, min_change=0, mode="exact")


# ---- mock chain
def run(c):
    return asyncio.run(c)


def test_mock_strict_pays_exact_and_refuses_without_split():
    ch = C.MockChain(ADDR, 100.0, strict=True)
    price = 25_000_000
    with pytest.raises(C.ChainError):                                    # one 100 KAS UTXO + 0.25 -> change ok, so first split
        # price 0.01 cannot go via change from a big UTXO in strict mode
        run(ch.pay(ADDR, 1_000_000, b"x" * 36))
    run(ch.split_utxos([C.exact_input_value(price, 36, ch.fee_floor)] * 3))
    n0 = len(ch.utxos)
    txid = run(ch.pay(ADDR, price, b"x" * 36))
    assert ch.tx_info[txid]["mode"] == "exact" and ch.tx_info[txid]["change"] == 0
    assert ch.tx_info[txid]["fee"] >= C.est_fee(36, ch.fee_floor)
    assert len(ch.utxos) == n0                                           # self-pay: input consumed, output returned
    assert run(ch.balance()) < 100 * SOMPI


def test_mock_one_tx_per_pay_and_fee_not_hardcoded():
    a = C.MockChain(ADDR, 100.0, fee_floor=100)
    b = C.MockChain(ADDR, 100.0, fee_floor=400)
    assert b.fee == 4 * a.fee
    n = a._n
    run(a.pay("kaspatest:" + "q" * 10, 30_000_000, b"x" * 36))
    run(a.anchor(b"SK1" + b"0" * 32))
    assert a._n == n + 2
    assert a.last_tx_info["mode"] in ("change", "exact", "mock_legacy")


def test_mock_legacy_default_keeps_small_prices_working():
    ch = C.MockChain(ADDR, 100.0)
    run(ch.pay("kaspatest:" + "q" * 10, 1_000_000, b"x" * 36))
    assert ch.last_tx_info["mode"] == "mock_legacy"


def test_mock_balance_conserved():
    ch = C.MockChain(ADDR, 100.0)
    txid = run(ch.pay("kaspatest:" + "q" * 10, 30_000_000, b"x" * 36))
    assert run(ch.balance()) == 100 * SOMPI - 30_000_000 - ch.tx_info[txid]["fee"]


def test_make_chain_wires_settings():
    s = load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "mock", "FEE_FLOOR_SOMPI_PER_GRAM": "250",
                                                        "MOCK_STRICT_UTXO": "1", "MIN_CHANGE_KAS": "0.5"})
    ch = C.make_chain(s)
    assert (ch.fee_floor, ch.strict, ch.min_change) == (250.0, True, 50_000_000)


# ---- (4) config comments
def test_parse_env_value():
    assert parse_env_value("mock                 # mock | testnet") == "mock"
    assert parse_env_value("  0.2   #c") == "0.2"
    assert parse_env_value("# only comment") == ""
    assert parse_env_value("abc#def") == "abc#def"                       # glued '#' is data
    assert parse_env_value('"a # b"  # c') == "a # b"
    assert parse_env_value("'x'") == "x"
    assert parse_env_value("") == ""


def test_env_file_inline_comments(tmp_path):
    p = tmp_path / "e"
    p.write_text("# head\nKASPA_MODE=mock   # mock | testnet\nexport PORT=9000  # p\nPRICE_ORDERBOOK=0.3\t# tab\nEMPTY=  # nothing\n")
    d = read_env_file(p)
    assert d == {"KASPA_MODE": "mock", "PORT": "9000", "PRICE_ORDERBOOK": "0.3", "EMPTY": ""}
    s = load_settings(env_path=str(p), environ={})
    assert s.mode == "mock" and s.port == 9000 and s.prices["orderbook"] == 0.3


def test_env_example_parses_clean():
    from pathlib import Path
    ex = Path(__file__).resolve().parent.parent / ".env.example"
    d = read_env_file(ex)
    assert d["KASPA_MODE"] == "mock" and d["ANCHOR_EVERY"] == "3"
    assert not any("#" in v for v in d.values())
    s = load_settings(env_path=str(ex), environ={})
    assert s.mode == "mock" and s.fee_floor == 100 and s.min_change_sompi == 20_000_000 and not s.wrpc_verify


def test_config_chain_defaults():
    s = load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "mock"})
    assert (s.fee_floor, s.fee_bucket, s.wrpc_verify, s.mock_strict_utxo) == (100.0, "normal", False, False)
    with pytest.raises(SystemExit):
        load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "mock", "FEE_BUCKET": "fast"})


# ---- (5) wRPC lookup behind a flag (REST default)
class FakeRpc:
    is_connected = True

    def __init__(self, entry=None, boom=False):
        self.entry, self.boom = entry, boom
        self.calls = 0

    async def get_mempool_entry(self, req):
        self.calls += 1
        if self.boom:
            raise RuntimeError("not in mempool")
        return {"mempoolEntry": self.entry}


def tn10(**env):
    s = load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "testnet", "KASPA_PRIVKEY": "00" * 32,
                                                        "KASPA_ADDRESS": ADDR, "SERVER_ADDR": ADDR, **env})
    return C.KaspaTN10(s)


TXID = "ab" * 32
MEMPOOL = {"fee": 1, "is_orphan": False, "transaction": {
    "payload": b"rid123".hex(), "outputs": [{"value": 5, "scriptPublicKey": "x",
                                              "verboseData": {"scriptPublicKeyAddress": ADDR}}]}}


def test_wrpc_flag_off_never_calls_rpc_and_uses_rest(monkeypatch):
    ch = tn10()
    ch._rpc = FakeRpc(MEMPOOL)
    rest = {"called": 0}

    class Resp:
        status_code = 200

        def json(self):
            return {"outputs": [{"script_public_key_address": ADDR, "amount": 7}], "payload": b"r".hex(), "is_accepted": True}

    async def get(url):
        rest["called"] += 1
        return Resp()
    monkeypatch.setattr(ch.http, "get", get)
    ch._rest_last = -1e9                                              # skip the 1 req/s sleep
    tx = run(ch.get_tx(TXID))
    assert ch._rpc.calls == 0 and rest["called"] == 1 and tx["accepted"] is True and tx["outputs"][0]["sompi"] == 7
    run(ch.close())


def test_wrpc_flag_on_serves_mempool_then_falls_back():
    ch = tn10(WRPC_VERIFY="1")
    ch._rpc = FakeRpc(MEMPOOL)
    tx = run(ch.get_tx(TXID))
    assert tx["payload"] == b"rid123" and tx["accepted"] is False and tx["outputs"] == [{"addr": ADDR, "sompi": 5}]
    ch2 = tn10(WRPC_VERIFY="1")
    ch2._rpc = FakeRpc(boom=True)
    assert run(ch2._get_tx_wrpc(TXID)) is None                         # miss -> REST path would run
    assert run(ch.get_tx("../etc/passwd")) is None                     # txid still validated first
    run(ch.close())
    run(ch2.close())


def test_fee_rate_uses_estimate_with_floor_and_survives_rpc_error():
    ch = tn10()

    class R:
        is_connected = True

        def __init__(self, est):
            self.est = est

        async def get_fee_estimate(self):
            if isinstance(self.est, Exception):
                raise self.est
            return {"estimate": self.est}
    est = {"priorityBucket": {"feerate": 900.0}, "normalBuckets": [{"feerate": 300.0}], "lowBuckets": [{"feerate": 1.0}]}
    ch._rpc = R(est)
    assert run(ch.fee_rate()) == 300.0 and ch.last_fee_source == "estimate"
    ch2 = tn10()
    ch2._rpc = R(RuntimeError("down"))
    assert run(ch2.fee_rate()) == 100.0 and "floor" in ch2.last_fee_source
    run(ch.close())
    run(ch2.close())


def test_spendable_excludes_recent_outpoints():
    ch = tn10()
    e1, e2 = fake(1, 5), fake(2, 6)
    ch._pending[C.entry_key(e1)] = C.time.monotonic()
    assert ch._spendable([e1, e2]) == [e2]
    ch._pending[C.entry_key(e1)] = C.time.monotonic() - C.PENDING_TTL - 1
    assert ch._spendable([e1, e2]) == [e1, e2]
    run(ch.close())
