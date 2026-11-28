"""Offline tests for sesamek.x402_native (native kaspa-x402 exact path). Upstream interop vector = Schnorr + digest."""
import json
import time

import httpx
import pytest

from conftest import ENV
from kaspa402 import x402_compat as xc
from sesamek import x402_native as xn
from sesamek.app import create_app
from sesamek.config import load_settings

# upstream vectors (protocol/vectors/exact/interop-v1.json, requestAuthorization)
VEC = {"input": {"network": "kaspa:testnet-10", "profile": "additive",
                 "transactionId": "a960b50b6938536dd9563873c50c93c39f1d0dff223d8b1c042e4534b77ab4ef", "paymentOutputIndex": 0,
                 "amount": "20000000", "payTo": "kaspatest:ppakk4efunamcdw5uqglluwam94r747ftxdcyw423rx8rdyx9w4r78eljka3q",
                 "payToScriptPublicKey": "0000aa207b6b5729e4fbbc35d4e011fff1ddd96a3f57c9599b823aaa88cc71b4862baa3f87",
                 "paymentRequirementsHash": "cb65bf5ec0bf33d8c9e4af76bdc409786580e619f3904732eb64bdde09259437",
                 "requestHash": "9999999999999999999999999999999999999999999999999999999999999999",
                 "paymentIdentifier": "exact_http_vector_0001",
                 "challengeId": "9191919191919191919191919191919191919191919191919191919191919191", "inputIndex": 1,
                 "expiresAt": "2099-01-01T00:00:00.000Z"},
       "sha256": "31502b63ddf437ec50dfa7ef627b3e2ae6a509a765140fd311b5899479222e32",
       "pub": "989c0b76cb563971fdc9bef31ec06c3560f3249d6ee9e5d83c57625596e05f6f",
       "sig": "b3cf6ded9de69d07610d77dcd7f90fa536a8c17d7c2d7f87f3700786995788dfd7090c519ba3ea6a63914167c2069cafc90e2feb0970410d856f28e76c74807d"}
KS = "11" * 32


def test_upstream_authorization_vector():
    i = VEC["input"]
    d = xn.auth_digest(network=i["network"], profile=i["profile"], txid=i["transactionId"], out_index=0, amount=i["amount"],
                       pay_to=i["payTo"], pay_spk=i["payToScriptPublicKey"], req_hash=i["paymentRequirementsHash"],
                       request_hash_=i["requestHash"], payment_id=i["paymentIdentifier"], challenge_id=i["challengeId"],
                       input_index=1, expires_at=i["expiresAt"])
    assert d.hex() == VEC["sha256"]
    assert xn.schnorr_verify(d, bytes.fromhex(VEC["pub"]), bytes.fromhex(VEC["sig"]))
    bad = bytearray(bytes.fromhex(VEC["sig"]))
    bad[5] ^= 1
    assert not xn.schnorr_verify(d, bytes.fromhex(VEC["pub"]), bytes(bad))
    assert not xn.schnorr_verify(d[::-1], bytes.fromhex(VEC["pub"]), bytes.fromhex(VEC["sig"]))


def test_schnorr_roundtrip():
    m = bytes(range(32))
    assert xn.schnorr_verify(m, xn.schnorr_pubkey(bytes.fromhex(KS)), xn.schnorr_sign(m, bytes.fromhex(KS)))


def test_iso_roundtrip():
    t = 1_900_000_000.123
    assert abs(xn.parse_iso(xn.iso_ms(t)) - t) < 0.002


def test_safe_json_roundtrip_and_txid_matches_sdk():
    from kaspa import PaymentOutput, PrivateKey, UtxoEntryReference, create_transactions, pay_to_address_script
    pk = PrivateKey(KS)
    a = pk.to_public_key().to_address("testnet")
    e = UtxoEntryReference.from_dict({"address": a.to_string(), "outpoint": {"transactionId": "70" * 32, "index": 0},
                                      "amount": 50_000_000, "scriptPublicKey": pay_to_address_script(a), "blockDaaScore": 1,
                                      "isCoinbase": False, "covenantId": None})
    t = create_transactions(network_id="testnet-10", entries=[e], change_address=a, outputs=[PaymentOutput(a, 20_000_000)],
                            payload=b"", priority_fee=0, fee_rate=100.0)["transactions"][0]
    t.sign([pk])
    d = t.transaction.to_dict()
    safe = xn.sdk_to_safe(d)
    assert xc.txid_v0(safe) == d["id"]                      # our BLAKE2b recompute == SDK id
    from kaspa import Transaction
    assert Transaction.from_dict(xn.safe_to_sdk(safe)).id == d["id"]


# ---------------------------------------------------------------- server flow with a fake wRPC
PAYER_PK = "22" * 32


def addr(pk_hex):
    from kaspa import PrivateKey
    return PrivateKey(pk_hex).to_public_key().to_address("testnet").to_string()


def entry(amount, a, i=1):
    from kaspa import PrivateKey, UtxoEntryReference, pay_to_address_script
    ad = PrivateKey(PAYER_PK).to_public_key().to_address("testnet")
    return UtxoEntryReference.from_dict({"address": a, "outpoint": {"transactionId": f"{i:064x}", "index": 0}, "amount": amount,
                                         "scriptPublicKey": pay_to_address_script(ad), "blockDaaScore": 1, "isCoinbase": False,
                                         "covenantId": None})


def mk(**over):
    srv = addr("33" * 32)
    s = load_settings(env_path="/nonexistent", environ={**ENV, "SERVER_ADDR": srv, **{k: str(v) for k, v in over.items()}})
    app = create_app(s, agent_client=None)
    app.state.sk.native_rpc = xn.MockRpc()
    return app.state.sk, httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t"), srv


def sign_for(r402, path="/signal/orderbook", **kw):
    payer = addr(PAYER_PK)
    return xn.build_payment_signature(challenge_b64=r402.headers["payment-required-v2"], resource_path=path, query="",
                                      entries=[entry(20_300_000, payer)], privkey_hex=PAYER_PK, payer=payer, **kw)


def tamper(sig, fn):
    j = xc.b64_json_decode(sig)
    fn(j)
    return xc.b64_json_encode(j)


def test_native_happy_path_and_replay(run):
    async def go():
        sk, c, srv = mk()
        r = await c.get("/signal/orderbook")
        assert r.status_code == 402
        sig, info = sign_for(r)
        assert json.loads(info["payload"]["payload"]["transaction"])["payload"] == ""     # empty tx payload (upstream rule)
        r2 = await c.get("/signal/orderbook", headers={"PAYMENT-SIGNATURE": sig})
        assert r2.status_code == 200, r2.text
        resp = xc.b64_json_decode(r2.headers["payment-response"])
        assert resp["success"] and resp["transaction"] == info["txid"] and resp["amount"] == "20000000"
        assert resp["network"] == "kaspa:testnet-10" and resp["payer"] == addr(PAYER_PK)
        assert r2.json()["paid"]["txid"] == info["txid"]
        assert len(sk.native_rpc.submitted) == 1 and sk.native_rpc.submitted[0]["payload"] == ""
        assert sk.store.txid_seen(info["txid"])
        r3 = await c.get("/signal/orderbook", headers={"PAYMENT-SIGNATURE": sig})        # replay
        assert r3.status_code == 402 and r3.json()["error"] == "payment_replayed"
        assert len(sk.native_rpc.submitted) == 1
    run(go())


@pytest.mark.parametrize("mut,code", [
    (lambda j: j["accepted"].update(amount="1"), "payment_invalid"),
    (lambda j: j["accepted"].update(payTo=addr("44" * 32)), "payment_invalid"),
    (lambda j: j["accepted"]["extra"]["sesamek"].update(request_id="sk_nope"), "payment_wrong_payload"),
    (lambda j: j["payload"].update(requestHash="00" * 32), "payment_wrong_payload"),
    (lambda j: j["payload"]["authorization"].update(signature="00" * 64), "payment_invalid"),
    (lambda j: j["payload"]["authorization"].update(expiresAt="2001-01-01T00:00:00.000Z"), "payment_expired"),
    (lambda j: j["payload"].update(profile="additive"), "payment_invalid"),
    (lambda j: j["accepted"].update(network="kaspa:mainnet"), "payment_invalid"),
])
def test_native_rejections(run, mut, code):
    async def go():
        sk, c, srv = mk()
        r = await c.get("/signal/orderbook")
        sig, _ = sign_for(r)
        r2 = await c.get("/signal/orderbook", headers={"PAYMENT-SIGNATURE": tamper(sig, mut)})
        assert r2.status_code == 402 and r2.json()["error"] == code, r2.text
        assert sk.native_rpc.submitted == []
    run(go())


def test_native_wrong_resource_and_tx_tamper(run):
    async def go():
        sk, c, srv = mk()
        r = await c.get("/signal/orderbook")
        sig, _ = sign_for(r)
        assert (await c.get("/signal/volatility", headers={"PAYMENT-SIGNATURE": sig})).json()["error"] == "payment_wrong_payload"

        def bump(j):                                            # change a tx output value -> txid changes -> auth digest mismatch
            t = json.loads(j["payload"]["transaction"])
            t["inputs"][0]["sequence"] = "5"
            t.pop("id", None)
            j["payload"]["transaction"] = json.dumps(t)
        r2 = await c.get("/signal/orderbook", headers={"PAYMENT-SIGNATURE": tamper(sig, bump)})
        assert r2.status_code == 402 and r2.json()["error"] == "payment_invalid"
        assert sk.native_rpc.submitted == []
    run(go())


def test_native_unfunded_input_and_broadcast_failure(run):
    async def go():
        sk, c, srv = mk()
        r = await c.get("/signal/orderbook")
        sig, _ = sign_for(r)

        async def no(*a):
            return False
        sk.native_rpc.utxo_ok = no
        assert (await c.get("/signal/orderbook", headers={"PAYMENT-SIGNATURE": sig})).json()["error"] == "payment_invalid"
        r = await c.get("/signal/orderbook")                     # fresh challenge: broadcast refused by the node
        sig, _ = sign_for(r)
        sk.native_rpc.utxo_ok = lambda *a: _true()

        async def boom(tx):
            raise RuntimeError("rejected by node")
        sk.native_rpc.submit = boom
        r2 = await c.get("/signal/orderbook", headers={"PAYMENT-SIGNATURE": sig})
        assert r2.status_code == 402 and r2.json()["error"] == "payment_invalid"
    run(go())


async def _true():
    return True


def test_legacy_x_payment_unchanged(run):
    async def go():
        sk, c, srv = mk()
        ch = (await c.get("/signal/orderbook")).json()["accepts"][0]
        txid = await sk.chain.pay(ch["payTo"], int(ch["maxAmountRequired"]), bytes.fromhex(ch["extra"]["payload_hex"]))
        r = await c.get("/signal/orderbook", headers={"X-PAYMENT": txid})
        assert r.status_code == 200 and "payment-response" not in r.headers
    run(go())
