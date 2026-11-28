import base64
import json

import pytest

from conftest import make
from sesamek.config import NetworkGuardError, guard_address, load_settings


def test_challenge_shape_and_header(run):
    async def go():
        sk, c = make()
        r = await c.get("/signal/orderbook")
        assert r.status_code == 402
        b = r.json()
        a = b["accepts"][0]
        assert b["x402Version"] == 1 and b["error"] == "payment_required"
        assert a["scheme"] == "exact" and a["network"] == "kaspa-testnet-10" and a["asset"] == "KAS"
        assert a["payTo"].startswith("kaspatest:") and int(a["maxAmountRequired"]) == 20_000_000
        assert bytes.fromhex(a["extra"]["payload_hex"]).decode() == a["extra"]["request_id"]
        assert json.loads(base64.b64decode(r.headers["payment-required"])) == b
    run(go())


def test_free_and_unknown(run):
    async def go():
        sk, c = make()
        assert (await c.get("/signal/ticker")).status_code == 200
        assert (await c.get("/signal/nope")).status_code == 404
        q = (await c.get("/signal/quote")).json()
        assert q["signals"]["orderbook"]["kas"] == 0.2
    run(go())


async def pay_flow(sk, c, name="orderbook", **kw):
    ch = (await c.get(f"/signal/{name}")).json()["accepts"][0]
    pay_to = kw.get("pay_to", ch["payTo"])
    sompi = kw.get("sompi", int(ch["maxAmountRequired"]))
    payload = kw.get("payload", bytes.fromhex(ch["extra"]["payload_hex"]))
    txid = await sk.chain.pay(pay_to, sompi, payload)
    return txid, ch


def test_happy_path_and_replay(run):
    async def go():
        sk, c = make()
        txid, ch = await pay_flow(sk, c)
        r = await c.get("/signal/orderbook", headers={"X-PAYMENT": txid})
        assert r.status_code == 200
        j = r.json()
        assert j["paid"]["txid"] == txid and "imbalance" in j["data"] and len(j["signature"]) == 64
        r2 = await c.get("/signal/orderbook", headers={"X-PAYMENT": txid})
        assert r2.status_code == 402 and r2.json()["error"] == "payment_replayed"
        assert len(sk.store.payments()) == 1
    run(go())


def test_base64_json_header(run):
    async def go():
        sk, c = make()
        txid, ch = await pay_flow(sk, c, "volatility", sompi=30_000_000)
        h = base64.b64encode(json.dumps({"txid": txid, "request_id": ch["extra"]["request_id"]}).encode()).decode()
        assert (await c.get("/signal/volatility", headers={"X-PAYMENT": h})).status_code == 200
    run(go())


def test_underpaid(run):
    async def go():
        sk, c = make()
        txid, _ = await pay_flow(sk, c, sompi=19_999_999)
        r = await c.get("/signal/orderbook", headers={"X-PAYMENT": txid})
        assert r.status_code == 402 and r.json()["error"] == "payment_underpaid"
    run(go())


def test_wrong_recipient(run):
    async def go():
        sk, c = make()
        other = "kaspatest:q" + "x" * 60
        txid, _ = await pay_flow(sk, c, pay_to=other)
        r = await c.get("/signal/orderbook", headers={"X-PAYMENT": txid})
        assert r.json()["error"] == "payment_underpaid"
    run(go())


def test_wrong_payload_and_cross_resource(run):
    async def go():
        sk, c = make()
        txid, _ = await pay_flow(sk, c, payload=b"sk_deadbeefdeadbeef")
        assert (await c.get("/signal/orderbook", headers={"X-PAYMENT": txid})).json()["error"] == "payment_wrong_payload"
        # payment for orderbook cannot unlock volatility
        txid2, _ = await pay_flow(sk, c, "orderbook", sompi=30_000_000)
        r = await c.get("/signal/volatility", headers={"X-PAYMENT": txid2})
        assert r.json()["error"] == "payment_wrong_payload"
    run(go())


def test_claimed_request_id_mismatch(run):
    async def go():
        sk, c = make()
        txid, ch = await pay_flow(sk, c)
        h = base64.b64encode(json.dumps({"txid": txid, "request_id": "sk_other"}).encode()).decode()
        assert (await c.get("/signal/orderbook", headers={"X-PAYMENT": h})).json()["error"] == "payment_wrong_payload"
    run(go())


def test_expired_and_unknown_tx(run):
    async def go():
        sk, c = make()
        sk.s.challenge_ttl = -5
        txid, _ = await pay_flow(sk, c)
        assert (await c.get("/signal/orderbook", headers={"X-PAYMENT": txid})).json()["error"] == "payment_expired"
        assert (await c.get("/signal/orderbook", headers={"X-PAYMENT": "mock_nonexistent"})).json()["error"] == "payment_invalid"
    run(go())


def test_mainnet_refused(run):
    with pytest.raises(NetworkGuardError):
        guard_address("kaspa:qqqqqqqq")
    with pytest.raises(NetworkGuardError):
        load_settings(env_path="/nonexistent", environ={"KASPA_NETWORK": "mainnet"})
    with pytest.raises(NetworkGuardError):
        guard_address("")
    async def go():
        sk, c = make()
        with pytest.raises(NetworkGuardError):
            await sk.chain.pay("kaspa:qmain", 1, b"x")
    run(go())


def test_mainnet_output_in_tx_refused(run):
    async def go():
        sk, c = make()
        ch = (await c.get("/signal/orderbook")).json()["accepts"][0]
        txid = await sk.chain.pay(ch["payTo"], 20_000_000, bytes.fromhex(ch["extra"]["payload_hex"]))
        sk.chain.txs[txid]["outputs"].append({"addr": "kaspa:qevil", "sompi": 1})
        assert (await c.get("/signal/orderbook", headers={"X-PAYMENT": txid})).json()["error"] == "payment_invalid"
    run(go())
