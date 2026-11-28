"""Tests for sesamek.x402_compat. Fixtures are copied from the documented upstream vectors
(github.com/elldeeone/kaspa-x402 protocol/vectors/exact/interop-v1.json and settlement-response/*, standard 1.0.1)."""
import base64
import copy
import json

import pytest

from conftest import make
from sesamek import x402_compat as xc

UP_TX = {
  "id": "7489e176a87ffdd5bfd36ca17519036764bbe0454d4cdfac22c5b1341754c4a7",
  "version": 0,
  "inputs": [
    {
      "previousOutpoint": {
        "transactionId": "7070707070707070707070707070707070707070707070707070707070707070",
        "index": 0
      },
      "sequence": "18446744073709551615",
      "sigOpCount": 1,
      "signatureScript": "413897b4d2ebba6840d5f9fdf4ce6421cc82da3ecd5ff43badb07e9c71011d243d559029fb7db9aebbcdc175168d9002d67e4308b84df6db88f73c902b6ae0195b01",
      "utxo": {
        "amount": "50000000",
        "scriptPublicKey": "000020989c0b76cb563971fdc9bef31ec06c3560f3249d6ee9e5d83c57625596e05f6fac"
      }
    }
  ],
  "outputs": [
    {
      "value": "20000000",
      "scriptPublicKey": "000020f991f944d1e1954a7fc8b9bf62e0d78f015f4c07762d505e20e6c45260a3661bac",
      "covenant": None
    },
    {
      "value": "29700000",
      "scriptPublicKey": "000020989c0b76cb563971fdc9bef31ec06c3560f3249d6ee9e5d83c57625596e05f6fac",
      "covenant": None
    }
  ],
  "lockTime": "0",
  "subnetworkId": "0000000000000000000000000000000000000000",
  "gas": "0",
  "payload": "",
  "storageMass": "63670"
}

UP_ADDITIVE_REQ = {
  "scheme": "exact",
  "network": "kaspa:testnet-10",
  "amount": "20000000",
  "asset": "KAS",
  "payTo": "kaspatest:ppakk4efunamcdw5uqglluwam94r747ftxdcyw423rx8rdyx9w4r78eljka3q",
  "maxTimeoutSeconds": 60,
  "extra": {
    "binding": "kaspa-exact-v2",
    "profile": "additive",
    "paymentFlow": "upfront",
    "finality": "accepted",
    "transactionEncoding": "kaspa-sdk-safe-json-v2.0.0",
    "payToScriptPublicKey": "0000aa207b6b5729e4fbbc35d4e011fff1ddd96a3f57c9599b823aaa88cc71b4862baa3f87",
    "templateId": "kaspa-x402-kip10-additive-v1",
    "headId": "9090909090909090909090909090909090909090909090909090909090909090",
    "headVersion": "0",
    "expectedHeadOutpoint": {
      "index": 0,
      "txid": "7171717171717171717171717171717171717171717171717171717171717171"
    },
    "headAmount": "100000000",
    "headScriptPublicKey": "0000aa207b6b5729e4fbbc35d4e011fff1ddd96a3f57c9599b823aaa88cc71b4862baa3f87",
    "headRedeemScript": "632056b328b30c8bf5839e24058747879408bdb36241dc9c2e7c619faa12b2920967ac67b9bfb9c388b9c2048096980094b9bea268",
    "additiveThresholdSompi": "10000000",
    "challengeId": "9191919191919191919191919191919191919191919191919191919191919191",
    "challengeExpiresAt": "2099-01-01T00:00:00.000Z",
    "paymentOutputIndex": 0,
    "assetKind": "native",
    "assetDecimals": 8
  }
}
UP_ADDITIVE_HASH = "cb65bf5ec0bf33d8c9e4af76bdc409786580e619f3904732eb64bdde09259437"
UP_TXID = "7489e176a87ffdd5bfd36ca17519036764bbe0454d4cdfac22c5b1341754c4a7"
UP_SCHNORR_ADDR = "kaspatest:qruer72y68se2jnlezum7chq678szh6vqamz65z7yrnvg5nq5dnpkw0ggt9lz"   # corrective-402.json payTo
UP_SCHNORR_SPK = "000020f991f944d1e1954a7fc8b9bf62e0d78f015f4c07762d505e20e6c45260a3661bac"   # = UP_TX output 0 script
UP_FAILURE = {"success": False, "errorReason": "invalid_transaction_state", "transaction": "",
              "network": "kaspa:testnet-10", "payer": "kaspatest:" + "q" * 58}


def our_body(addr=UP_SCHNORR_ADDR, sompi=20_000_000, rid="sk_0123456789abcdef", expires=1_000_060, minconf=0):
    return {"x402Version": 1, "error": "payment_required",
            "accepts": [{"scheme": "exact", "network": "kaspa-testnet-10", "asset": "KAS",
                         "maxAmountRequired": str(sompi), "amountKAS": f"{sompi / 1e8:g}", "payTo": addr,
                         "resource": "/signal/orderbook", "description": "SESAME-K orderbook signal",
                         "mimeType": "application/json",
                         "extra": {"request_id": rid, "payload_hex": rid.encode().hex(), "expires_at": expires,
                                   "min_confirmations": minconf}}]}


def native_header(accepted, tx=UP_TX, **over):
    pay = {"type": "exact-transaction", "profile": "standard-native", "payerAddress": "kaspatest:qpayer",
           "transaction": json.dumps(tx), "transactionEncoding": xc.TX_ENCODING, "paymentOutputIndex": 0,
           "requestHash": "ab" * 32,
           "authorization": {"version": "kaspa-x402-exact-request-authorization-v2", "digest": "cd" * 32,
                             "inputIndex": 0, "expiresAt": "2099-01-01T00:00:00.000Z", "signature": "ef" * 64}}
    pay.update(over)
    env = {"x402Version": 2, "accepted": accepted, "payload": pay}
    return base64.b64encode(json.dumps(env).encode()).decode()


# ---- primitives against upstream vectors
def test_txid_v0_matches_upstream_vector():
    assert xc.txid_v0(UP_TX) == UP_TXID == UP_TX["id"]


def test_txid_v0_rejects_v1_and_changes_with_output():
    t = copy.deepcopy(UP_TX)
    t["outputs"][0]["value"] = "20000001"
    assert xc.txid_v0(t) != UP_TXID
    t["version"] = 1
    with pytest.raises(xc.CompatError):
        xc.txid_v0(t)


def test_requirements_hash_matches_upstream_vector():
    assert xc.requirements_hash(UP_ADDITIVE_REQ) == UP_ADDITIVE_HASH


def test_address_scripts_match_upstream():
    assert xc.address_script_hex(UP_SCHNORR_ADDR) == UP_SCHNORR_SPK                               # P2PK schnorr (v0)
    assert xc.address_script_hex(UP_ADDITIVE_REQ["payTo"]) == UP_ADDITIVE_REQ["extra"]["payToScriptPublicKey"]  # P2SH (v8)


def test_address_bad_checksum_and_mock():
    bad = UP_SCHNORR_ADDR[:-1] + ("q" if UP_SCHNORR_ADDR[-1] != "q" else "p")
    with pytest.raises(xc.CompatError):
        xc.address_script_hex(bad)
    assert xc.try_address_script_hex("kaspatest:qmockserver000") is None


# ---- render
def test_render_shape_matches_documented_exact_requirement():
    v2 = xc.render_payment_required(our_body(), now=1_000_000, strict=True)
    assert v2["x402Version"] == 2 and v2["resource"]["url"] == "/signal/orderbook"
    r = v2["accepts"][0]
    assert (r["scheme"], r["network"], r["asset"], r["amount"]) == ("exact", "kaspa:testnet-10", "KAS", "20000000")
    assert r["payTo"] == UP_SCHNORR_ADDR and r["maxTimeoutSeconds"] == 60
    e = r["extra"]
    assert (e["binding"], e["profile"], e["paymentFlow"], e["finality"], e["transactionEncoding"]) == (
        "kaspa-exact-v2", "standard-native", "upfront", "accepted", "kaspa-sdk-safe-json-v2.0.0")
    assert e["payToScriptPublicKey"] == UP_SCHNORR_SPK
    assert e["sesamek"]["request_id"] == "sk_0123456789abcdef"
    assert "maxAmountRequired" not in r                      # renamed to amount
    assert isinstance(r["amount"], str) and isinstance(r["maxTimeoutSeconds"], int)


def test_render_is_pure_and_keeps_input():
    b = our_body()
    before = copy.deepcopy(b)
    xc.render_payment_required(b, now=1_000_000)
    assert b == before


def test_render_finality_honesty():
    assert xc.render_payment_required(our_body(minconf=0), now=1_000_000)["accepts"][0]["extra"]["finality"] == "mempool"
    assert xc.render_payment_required(our_body(minconf=1), now=1_000_000)["accepts"][0]["extra"]["finality"] == "accepted"
    assert xc.render_payment_required(our_body(minconf=5), now=1_000_000)["accepts"][0]["extra"]["finality"] == "confirmed"


def test_render_mock_address_has_no_script_and_unknown_network_refused():
    v2 = xc.render_payment_required(our_body(addr="kaspatest:qmockserver000"), now=1_000_000)
    assert "payToScriptPublicKey" not in v2["accepts"][0]["extra"]
    b = our_body()
    b["accepts"][0]["network"] = "kaspa-mainnet"
    with pytest.raises(xc.CompatError) as ei:
        xc.render_payment_required(b)
    assert ei.value.reason == "invalid_network"
    with pytest.raises(xc.CompatError):
        xc.render_payment_required({"accepts": []})


def test_header_roundtrip_and_selection():
    h = xc.payment_required_headers(our_body(), now=1_000_000)
    assert list(h) == ["payment-required"]
    pr = xc.decode_payment_required(h["payment-required"])
    foreign = {"scheme": "exact", "network": "eip155:8453", "asset": "USDC", "amount": "1", "payTo": "0x1"}
    pr["accepts"].insert(0, foreign)                         # foreign entries must be skipped, not fatal
    assert xc.select_kaspa_exact(pr)["network"] == "kaspa:testnet-10"
    with pytest.raises(xc.CompatError):
        xc.select_kaspa_exact({"accepts": [foreign]})
    with pytest.raises(xc.CompatError):
        xc.decode_payment_required(base64.b64encode(b'{"x402Version":1,"accepts":[]}').decode())
    with pytest.raises(xc.CompatError):
        xc.decode_payment_required("!!notb64")


# ---- parse: native
def accepted_req():
    return xc.render_payment_required(our_body(), now=1_000_000)["accepts"][0]


def test_parse_native_extracts_txid_and_request_id():
    acc = accepted_req()
    p = xc.parse_payment_header(native_header(acc), expected=acc)
    assert p.native and p.needs_broadcast and p.txid == UP_TXID and p.request_id == "sk_0123456789abcdef"
    assert p.paid_sompi == 20_000_000 and p.request_hash == "ab" * 32
    assert any("NOT verified" in w for w in p.warnings)
    # bridged into the existing verify_payment() input
    assert json.loads(base64.b64decode(p.legacy_header())) == {"txid": UP_TXID, "request_id": "sk_0123456789abcdef"}


def test_parse_native_payment_identifier_extension():
    acc = accepted_req()
    env = json.loads(base64.b64decode(native_header(acc)))
    env["extensions"] = {"payment-identifier": {"info": {"required": True, "id": "pay_0123456789abcdef"}}}
    p = xc.parse_payment_header(base64.b64encode(json.dumps(env).encode()).decode(), expected=acc)
    assert p.payment_identifier == "pay_0123456789abcdef"


@pytest.mark.parametrize("mut,reason", [
    (lambda a: a.update(network="kaspa:mainnet"), "invalid_network"),
    (lambda a: a.update(network="tn10"), "invalid_network"),
    (lambda a: a.update(scheme="batch-settlement"), "invalid_scheme"),
    (lambda a: a.update(asset="USDC"), "invalid_payment_requirements"),
    (lambda a: a["extra"].update(profile="additive"), "invalid_payment_requirements"),
    (lambda a: a.update(amount="19999999"), "invalid_payment_requirements"),     # != offered / != output value
])
def test_parse_native_rejects_bad_accepted(mut, reason):
    acc = accepted_req()
    bad = copy.deepcopy(acc)
    mut(bad)
    with pytest.raises(xc.CompatError) as ei:
        xc.parse_payment_header(native_header(bad), expected=acc)
    assert ei.value.reason == reason


def test_parse_native_rejects_tampered_tx():
    acc = accepted_req()
    t = copy.deepcopy(UP_TX)
    t["outputs"][0]["value"] = "20000000"
    t["outputs"][1]["value"] = "29700001"                       # id no longer matches the convenience id
    with pytest.raises(xc.CompatError) as ei:
        xc.parse_payment_header(native_header(acc, tx=t), expected=acc)
    assert ei.value.reason == "invalid_payload"
    t2 = copy.deepcopy(UP_TX)
    t2["outputs"][0]["scriptPublicKey"] = "0000" + "20" + "11" * 32 + "ac"      # wrong recipient
    t2.pop("id")
    with pytest.raises(xc.CompatError):
        xc.parse_payment_header(native_header(acc, tx=t2), expected=acc)


def test_parse_native_bad_output_index_type_and_garbage():
    acc = accepted_req()
    for over in ({"paymentOutputIndex": 5}, {"paymentOutputIndex": True}, {"type": "batch"},
                 {"transactionEncoding": "x"}, {"transaction": "not json"}, {"transaction": 5}):
        with pytest.raises(xc.CompatError):
            xc.parse_payment_header(native_header(acc, **over), expected=acc)
    with pytest.raises(xc.CompatError):
        xc.parse_payment_header("   ")


def test_parse_native_warns_on_nonempty_payload():
    acc = accepted_req()
    t = copy.deepcopy(UP_TX)
    t["payload"] = "aa"
    t.pop("id")
    # payload changes the txid, so the output/script checks still pass; warning must be surfaced
    p = xc.parse_payment_header(native_header(acc, tx=t), expected=acc)
    assert p.txid != UP_TXID and any("payload non-empty" in w for w in p.warnings)


def test_unsupported_x402_version_rejected():
    env = {"x402Version": 3, "accepted": {}, "payload": {}}
    h = base64.b64encode(json.dumps(env).encode()).decode()
    with pytest.raises(xc.CompatError) as ei:
        xc.parse_payment_header(h)
    assert ei.value.reason == "invalid_x402_version"


# ---- parse: legacy stays working
def test_legacy_raw_txid_and_base64_json():
    txid = "ab" * 32
    p = xc.parse_payment_header(txid)
    assert (p.txid, p.request_id, p.native, p.needs_broadcast) == (txid, None, False, False)
    h = base64.b64encode(json.dumps({"txid": txid, "request_id": "sk_1"}).encode()).decode()
    p = xc.parse_payment_header(h)
    assert (p.txid, p.request_id, p.native) == (txid, "sk_1", False)


def test_legacy_parse_equals_server_parse_payment():
    from sesamek.server import parse_payment
    txid = "cd" * 32
    for h in (txid, base64.b64encode(json.dumps({"txid": txid, "request_id": "sk_9"}).encode()).decode(), "zz"):
        p = xc.parse_payment_header(h)
        assert (p.txid, p.request_id) == parse_payment(h)


# ---- responses and errors
def test_settlement_success_and_failure_shapes():
    ok = xc.settlement_response(UP_TXID, payer="kaspatest:qpayer", amount=20_000_000)
    assert ok["success"] is True and ok["transaction"] == UP_TXID and ok["amount"] == "20000000"
    assert ok["network"] == "kaspa:testnet-10" and "x402Version" not in ok
    assert ok["extensions"]["kaspa"]["binding"] == "kaspa-exact-v2"
    bad = xc.settlement_response("", payer=UP_FAILURE["payer"], success=False, error_reason="payment_replayed")
    assert bad == UP_FAILURE                                   # identical to the documented failure vector
    h = xc.payment_response_headers(ok)
    assert json.loads(base64.b64decode(h["payment-response"])) == ok


def test_error_map_covers_server_codes_and_values_are_public_reasons():
    public = {"invalid_x402_version", "invalid_scheme", "invalid_network", "invalid_payment_requirements",
              "invalid_payload", "invalid_transaction_state", "unsupported_scheme", "unexpected_settle_error"}
    for ours in ("payment_invalid", "payment_replayed", "payment_wrong_payload", "payment_expired", "payment_underpaid"):
        assert xc.to_wire_error(ours) in public
    assert xc.to_wire_error("???") == "unexpected_settle_error"
    assert set(xc.ERROR_MAP.values()) <= public


# ---- against the live app (mock mode): our real 402 body renders and our own paid flow still works
def test_render_real_server_challenge_and_legacy_flow_unchanged(run):
    async def go():
        sk, c = make()
        r = await c.get("/signal/orderbook")
        assert r.status_code == 402
        v2 = xc.render_payment_required(r.json())
        a = v2["accepts"][0]
        assert a["amount"] == "20000000" and a["extra"]["sesamek"]["request_id"].startswith("sk_")
        assert "payToScriptPublicKey" not in a["extra"]       # mock placeholder address
        ch = r.json()["accepts"][0]
        txid = await sk.chain.pay(ch["payTo"], int(ch["maxAmountRequired"]), bytes.fromhex(ch["extra"]["payload_hex"]))
        p = xc.parse_payment_header(txid)                     # legacy parse feeds the unchanged server path
        ok = await c.get("/signal/orderbook", headers={"X-PAYMENT": p.legacy_header()})
        assert ok.status_code == 200
    run(go())
