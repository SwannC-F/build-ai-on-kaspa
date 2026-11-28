"""kaspa402 base framework: offline, mock chain + fake testnet backend. No network, no .env."""
import asyncio
import base64
import json
import sys
import warnings
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI, Request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kaspa402 import Kaspa402Client, Kip9Error, PaymentError, Paywall, decode_settlement, kip9  # noqa: E402
from kaspa402 import x402_compat as xc  # noqa: E402
from kaspa402.backends import BackendError, Tn10Rest  # noqa: E402
from kaspa402.client import RemoteMockWallet  # noqa: E402

SOMPI = 100_000_000


def make_app(**kw):
    app = FastAPI()
    pay = Paywall(app, mode="mock", **kw)

    @app.get("/joke")
    @pay(price_kas=0.2)
    async def joke():
        return {"joke": "ok"}

    @app.get("/other")
    @pay(price_kas=0.2)
    async def other():
        return {"x": 1}

    @app.get("/item/{iid}")
    @pay(price_kas=0.3)
    def item(iid: int, request: Request, q: str = "z"):          # sync handler, path+query params, own Request
        return {"iid": iid, "q": q, "paid_txid": request.state.k402["txid"]}

    @app.get("/free")
    async def free():
        return {"free": True}

    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    return app, pay, http


def run(coro):
    return asyncio.run(coro)


def test_402_shape():
    async def go():
        app, pay, http = make_app()
        r = await http.get("/joke")
        assert r.status_code == 402
        b = r.json()
        a = b["accepts"][0]
        assert b["x402Version"] == 1 and b["error"] == "payment_required"
        assert a["scheme"] == "exact" and a["network"] == "kaspa-testnet-10" and a["asset"] == "KAS"
        assert a["maxAmountRequired"] == str(int(0.2 * SOMPI)) and a["amountKAS"] == "0.2"
        assert a["payTo"] == pay.s.server_addr and a["resource"] == "/joke"
        rid = a["extra"]["request_id"]
        assert rid.startswith("sk_") and bytes.fromhex(a["extra"]["payload_hex"]).decode() == rid
        assert json.loads(base64.b64decode(r.headers["payment-required"])) == b      # v1 header == body
        v2 = xc.decode_payment_required(r.headers["payment-required-v2"])             # upstream shape
        req = v2["accepts"][0]
        assert v2["x402Version"] == 2 and req["network"] == "kaspa:testnet-10" and req["amount"] == a["maxAmountRequired"]
        assert req["extra"]["sesamek"]["request_id"] == rid and v2["resource"]["url"] == "/joke"
        assert (await http.get("/free")).json() == {"free": True}
        assert (await http.get("/.well-known/kaspa402")).json()["routes"]["/joke"]["kas"] == 0.2
    run(go())


def test_pay_and_verify_through_client():
    async def go():
        app, pay, http = make_app()
        async with Kaspa402Client.mock(wallet=pay.chain, http=http) as c:
            r = await c.get("/joke")
        assert r.status_code == 200 and r.json() == {"joke": "ok"}
        s = decode_settlement(r)
        p = c.payments[0]
        assert s["success"] and s["transaction"] == p["txid"] and s["amount"] == str(int(0.2 * SOMPI))
        assert r.headers["x-k402-txid"] == p["txid"]
        rows = pay.payments()
        assert len(rows) == 1 and rows[0]["txid"] == p["txid"] and rows[0]["resource"] == "/joke"
        # handler params + sync handler + request.state
        async with Kaspa402Client.mock(wallet=pay.chain, http=http) as c:
            r = await c.get("/item/7?q=a")
        assert r.json()["iid"] == 7 and r.json()["q"] == "a" and r.json()["paid_txid"] == c.payments[0]["txid"]
    run(go())


async def _manual(pay, http, path, sompi=None):
    r = await http.get(path)
    a = r.json()["accepts"][0]
    txid = await pay.chain.pay(a["payTo"], sompi or int(a["maxAmountRequired"]), bytes.fromhex(a["extra"]["payload_hex"]))
    return a, txid


def test_replay_rejected():
    async def go():
        app, pay, http = make_app()
        _, txid = await _manual(pay, http, "/joke")
        ok = await http.get("/joke", headers={"X-PAYMENT": txid})
        assert ok.status_code == 200
        again = await http.get("/joke", headers={"X-PAYMENT": txid})
        assert again.status_code == 402 and again.json()["error"] == "payment_replayed"
        # a second request must NOT reuse the same challenge either: new 402, fresh request_id
        assert "accepts" in again.json()
    run(go())


def test_underpay_rejected_and_challenge_survives():
    async def go():
        app, pay, http = make_app()
        a, txid = await _manual(pay, http, "/joke", sompi=int(0.19 * SOMPI))
        r = await http.get("/joke", headers={"X-PAYMENT": txid})
        assert r.status_code == 402 and r.json()["error"] == "payment_underpaid"
        # exact price on the same challenge still works (underpay did not consume it)
        txid2 = await pay.chain.pay(a["payTo"], int(a["maxAmountRequired"]), bytes.fromhex(a["extra"]["payload_hex"]))
        assert (await http.get("/joke", headers={"X-PAYMENT": txid2})).status_code == 200
    run(go())


def test_wrong_resource_unknown_payload_expired_and_garbage():
    async def go():
        app, pay, http = make_app()
        _, txid = await _manual(pay, http, "/joke")                      # challenge bound to /joke
        r = await http.get("/other", headers={"X-PAYMENT": txid})
        assert r.json()["error"] == "payment_wrong_payload"
        # payload that is not one of our challenges
        bad = await pay.chain.pay(pay.s.server_addr, int(0.2 * SOMPI), b"hello")
        assert (await http.get("/joke", headers={"X-PAYMENT": bad})).json()["error"] == "payment_wrong_payload"
        # expired challenge
        a, txid2 = await _manual(pay, http, "/joke")
        pay.store.db.execute("UPDATE challenges SET expires=1 WHERE id=?", (a["extra"]["request_id"],))
        assert (await http.get("/joke", headers={"X-PAYMENT": txid2})).json()["error"] == "payment_expired"
        # garbage / injection-shaped txid: refused before any lookup
        for g in ("../../etc/passwd", "zz", "a" * 64 + "/x", "mock_" + "g" * 32):
            assert (await http.get("/joke", headers={"X-PAYMENT": g})).json()["error"] == "payment_invalid"
        # unknown but well-formed mock txid in mock mode
        assert (await http.get("/joke", headers={"X-PAYMENT": "mock_" + "0" * 32})).json()["error"] == "payment_invalid"
    run(go())


def test_mainnet_output_refused():
    class Chain:
        async def get_tx(self, txid):
            return {"txid": txid, "payload": rid.encode(), "accepted": True,
                    "outputs": [{"addr": "kaspa:qqqq", "sompi": 10 ** 9}, {"addr": "kaspatest:qserver", "sompi": 10 ** 9}]}
    rid = "sk_x"
    async def go():
        app, pay, http = make_app(backend=Chain())
        r = await http.get("/joke")
        a = r.json()["accepts"][0]
        nonlocal rid
        rid = a["extra"]["request_id"]
        pay.s.server_addr = "kaspatest:qserver"
        out = await http.get("/joke", headers={"X-PAYMENT": "mock_" + "1" * 32})
        assert out.json()["error"] == "payment_invalid"
    run(go())


class FakeTn10:
    """Testnet-mode backend: a tx is invisible for the first `lag` lookups (REST indexer lag), then shows up."""
    def __init__(self, lag):
        self.lag, self.calls, self.txs = lag, 0, {}

    async def get_tx(self, txid):
        self.calls += 1
        return None if self.calls <= self.lag else self.txs.get(txid)


def test_payment_pending_then_ok_with_backoff():
    addr = "kaspatest:qqdcf32k0vfxgsyet5ldt246q4jaw8scx3sysx0lnstlt6w4m5rc7tsx6em34"   # real checksum-valid address
    txid = "ab" * 32

    class Wallet:
        def __init__(self, be):
            self.be = be

        async def pay(self, to, sompi, payload):
            self.be.txs[txid] = {"txid": txid, "outputs": [{"addr": to, "sompi": sompi}], "payload": payload, "accepted": False}
            return txid

    async def go():
        be = FakeTn10(lag=2)
        app = FastAPI()
        pay = Paywall(app, mode="testnet", pay_to=addr, backend=be, lookup_tries=1)

        @app.get("/p")
        @pay(price_kas=0.2)
        async def p():
            return {"ok": True}
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
        r0 = await http.get("/p")
        assert r0.json()["accepts"][0]["payTo"] == addr
        v2 = xc.decode_payment_required(r0.headers["payment-required-v2"])["accepts"][0]
        assert v2["extra"]["payToScriptPublicKey"] == xc.address_script_hex(addr)
        c = Kaspa402Client(Wallet(be), http=http, backoff_s=0.01, backoff_max_s=0.02, max_wait_s=5)
        r = await c.get("/p")
        assert r.status_code == 200 and c.payments[0]["tries"] == 3         # pending, pending, ok
        # raw pending response: same header retried, no new challenge issued
        be2 = FakeTn10(lag=1)
        app2 = FastAPI()
        pay2 = Paywall(app2, mode="testnet", pay_to=addr, backend=be2, lookup_tries=1)

        @app2.get("/p")
        @pay2(price_kas=0.2)
        async def p2():
            return 1
        h2 = httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://t")
        a = (await h2.get("/p")).json()["accepts"][0]
        await Wallet(be2).pay(addr, int(a["maxAmountRequired"]), bytes.fromhex(a["extra"]["payload_hex"]))
        rp = await h2.get("/p", headers={"X-PAYMENT": txid})
        assert rp.status_code == 402 and rp.json()["error"] == "payment_pending" and "accepts" not in rp.json()
        assert rp.headers["retry-after"] == "3"
        assert (await h2.get("/p", headers={"X-PAYMENT": txid})).status_code == 200
    run(go())


def test_client_gives_up_when_pending_forever_and_guards():
    addr = "kaspatest:qpayto0000000000000000000000000000000000000000000000000000"

    class Wallet:
        async def pay(self, *a):
            return "cd" * 32

    async def go():
        app = FastAPI()
        pay = Paywall(app, mode="testnet", pay_to=addr, backend=FakeTn10(lag=10 ** 9), lookup_tries=1)

        @app.get("/p")
        @pay(price_kas=0.2)
        async def p():
            return 1
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
        c = Kaspa402Client(Wallet(), http=http, backoff_s=0.01, backoff_max_s=0.01, max_wait_s=0.1)
        with pytest.raises(PaymentError) as e:
            await c.get("/p")
        assert e.value.code == "payment_pending"
        c2 = Kaspa402Client(Wallet(), http=http, max_price_kas=0.1)         # 0.2 > 0.1: never pays
        with pytest.raises(PaymentError) as e:
            await c2.get("/p")
        assert e.value.code == "price_too_high"
    run(go())


def test_client_refuses_foreign_network_and_mainnet_address():
    async def go():
        for net, to, code in (("kaspa-mainnet", "kaspatest:qx", "invalid_network"), ("kaspa-testnet-10", "kaspa:qx", "refused_address")):
            body = {"accepts": [{"network": net, "payTo": to, "maxAmountRequired": "20000000",
                                 "extra": {"request_id": "sk_1", "payload_hex": "00"}}]}

            def handler(req, body=body):
                return httpx.Response(402, json=body)
            http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

            class W:
                async def pay(self, *a):
                    raise AssertionError("must not pay")
            with pytest.raises(PaymentError) as e:
                await Kaspa402Client(W(), http=http).get("http://x/")
            assert e.value.code == code
    run(go())


def test_kip9_guard():
    # testnet refuses sub-floor prices at decoration time; mock only warns
    app = FastAPI()
    t = Paywall(app, mode="testnet", pay_to="kaspatest:qpayto0000000000000000000000000000000000000000000000000000",
                backend=FakeTn10(0))
    with pytest.raises(Kip9Error):
        t(price_kas=0.01)
    with pytest.raises(Kip9Error):
        t(price_kas=0.05)
    t(price_kas=0.15)
    m = Paywall(FastAPI(), mode="mock")
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        m(price_kas=0.01)
    assert any("KIP-9" in str(x.message) for x in w)
    strict = Paywall(FastAPI(), mode="mock", enforce_kip9=True)
    with pytest.raises(Kip9Error):
        strict(price_kas=0.01)
    with pytest.raises(Kip9Error):
        kip9.check_price(0)
    assert kip9.check_price(0.2) == 20_000_000
    # mass: 0.01 KAS paid from a big input WITH change is non-standard; 0.2 KAS exact is fine
    with pytest.raises(Kip9Error):
        kip9.check_mass([10 * SOMPI], [SOMPI // 100, 10 * SOMPI - SOMPI // 100 - 200_000])
    assert kip9.check_mass([20_200_000], [20_000_000]) <= kip9.MAX_STANDARD_MASS
    # closed-form agrees with the SDK when it is installed
    if kip9.sdk_available():
        import kaspa
        ins, outs = [10 * SOMPI], [SOMPI // 100, 10 * SOMPI - SOMPI // 100]
        assert abs(kaspa.calculate_storage_mass("testnet-10", ins, outs) - kip9._formula(ins, outs)) <= 2
        assert kip9.storage_mass(ins, outs) == kaspa.calculate_storage_mass("testnet-10", ins, outs)
    assert kip9.min_exact_price_sompi() < kip9.MIN_PRICE_SOMPI


def test_config_guards():
    with pytest.raises(ValueError):
        Paywall(mode="testnet", backend=FakeTn10(0), pay_to="")
    with pytest.raises(ValueError):
        Paywall(mode="mock", pay_to="kaspa:qmainnetaddr")                      # mainnet address
    with pytest.raises(ValueError):
        Paywall(mode="mainnet")
    with pytest.raises(BackendError):
        Tn10Rest("https://api.kaspa.org")                                       # mainnet REST host
    Tn10Rest("https://api-tn10.kaspa.org")
    import sesamek.x402_compat
    assert sesamek.x402_compat is xc                                            # moved, aliased


def test_tn10_rest_backend_parses_with_mock_transport():
    txid = "ef" * 32

    def handler(req):
        assert req.url.path == f"/transactions/{txid}"
        return httpx.Response(200, json={"is_accepted": True, "payload": "736b5f31",
                                         "outputs": [{"script_public_key_address": "kaspatest:qa", "amount": 5}]})

    async def go():
        be = Tn10Rest("https://api-tn10.kaspa.org", min_gap_s=0, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        tx = await be.get_tx(txid)
        assert tx == {"txid": txid, "outputs": [{"addr": "kaspatest:qa", "sompi": 5}], "payload": b"sk_1", "accepted": True}
        assert await be.get_tx("../x") is None                                  # never reaches the URL
    run(go())


def test_hello_example_works_through_the_client(monkeypatch):
    """The exact ~10-line example app, paid via the client (in-process wallet AND remote mock wallet endpoint)."""
    monkeypatch.delenv("KASPA402_MODE", raising=False)
    monkeypatch.delenv("KASPA402_PAY_TO", raising=False)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import importlib
    hello = importlib.import_module("examples.hello_paywall")
    assert len([l for l in Path(hello.__file__).read_text().splitlines() if l.strip()]) <= 10

    async def go():
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=hello.app), base_url="http://t")
        assert (await http.get("/joke")).status_code == 402
        async with Kaspa402Client.mock(wallet=hello.pay.chain, http=http) as c:
            r = await c.get("/joke")
        assert r.status_code == 200 and "joke" in r.json()
        c2 = Kaspa402Client(RemoteMockWallet("http://t"), http=http)           # separate-process path: POST /_k402/mock/pay
        r2 = await c2.get("/joke")
        assert r2.status_code == 200 and c2.payments[0]["txid"] != c.payments[0]["txid"]
        assert decode_settlement(r2)["success"] is True
    run(go())


def test_mock_pay_endpoint_absent_in_testnet_mode():
    async def go():
        app = FastAPI()
        Paywall(app, mode="testnet", pay_to="kaspatest:qpayto0000000000000000000000000000000000000000000000000000",
                backend=FakeTn10(0))
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
        r = await http.post("/_k402/mock/pay", json={"to": "x", "sompi": 1, "payload_hex": ""})
        assert r.status_code in (404, 405)
    run(go())


def test_native_payload_and_rate_limit():
    async def go():
        app, pay, http = make_app(rl_challenge_per_min=3)
        # a native upstream PaymentPayload is refused honestly, not mis-accepted
        native = xc.b64_json_encode({"x402Version": 2, "accepted": {}, "payload": {"type": "exact-transaction"}})
        r = await http.get("/joke", headers={"PAYMENT-SIGNATURE": native})
        assert r.status_code == 402 and r.json()["error"] in ("payment_native_unsupported", "payment_invalid")
        codes = [(await http.get("/joke")).status_code for _ in range(4)]
        assert 429 in codes
    run(go())
