"""Native kaspa-x402 `exact` / standard-native settlement for SESAME-K (TN10 only).

Client signs a v0 transaction and sends it in PAYMENT-SIGNATURE (base64 PaymentPayload); the SERVER verifies, consumes
the challenge (anti-replay store), broadcasts over wRPC and answers with PAYMENT-RESPONSE. The legacy X-PAYMENT txid
flow is untouched (server.py only routes PAYMENT-SIGNATURE payloads here).

Implemented vs upstream standard 1.0.1 (research/X402_ALIGNMENT.md): safe-json tx envelope, txid recompute (BLAKE2b),
paymentRequirementsHash, request authorization digest + BIP340 Schnorr (checked against the upstream interop vector),
empty tx payload, 1 payTo output + <=1 change output, expiry window, server-side broadcast.
Label "native-like" where it differs: see GAPS below (also returned by `GAPS`).
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from datetime import datetime, timedelta, timezone

from kaspa402 import x402_compat as xc

SCOPE = "kaspa-x402-exact-request-authorization-v2"
SOMPI = 100_000_000
GAPS = [
    "requestHash is NOT the upstream normalized-request hash (spec text not found): we use sha256(canonical{method,path,query}) computed by the server itself",
    "finality: we answer after mempool acceptance (finality='mempool'), upstream requires 'accepted' before running the handler",
    "no facilitator (/verify, /settle) and no payment-identifier idempotency; replay = txid + challenge consumed once in our store",
    "tx id/sighash validity is delegated to the node (submit_transaction); we verify the authorization signature and the funding UTXO ourselves",
    "standard-native only (no additive / batch profiles); challenge request_id rides in accepted.extra.sesamek (tx payload stays empty)",
    "SettlementResponse minimal: success/transaction/network/payer/amount/extensions.kaspa",
]


class NativeError(Exception):
    def __init__(self, code, msg=""):
        super().__init__(msg or code)
        self.code = code


# ------------------------------------------------------------------ BIP340 Schnorr (pure python, secp256k1)
_P = 2**256 - 2**32 - 977
_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
      0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)


def _add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    if a[0] == b[0] and (a[1] + b[1]) % _P == 0:
        return None
    lam = (3 * a[0] * a[0] * pow(2 * a[1], -1, _P) if a == b else (b[1] - a[1]) * pow(b[0] - a[0], -1, _P)) % _P
    x = (lam * lam - a[0] - b[0]) % _P
    return x, (lam * (a[0] - x) - a[1]) % _P


def _mul(pt, k):
    r = None
    while k:
        if k & 1:
            r = _add(r, pt)
        pt = _add(pt, pt)
        k >>= 1
    return r


def _tagged(tag, *parts):
    t = hashlib.sha256(tag.encode()).digest()
    return hashlib.sha256(t + t + b"".join(parts)).digest()


def _lift(x):
    if x >= _P:
        return None
    y2 = (pow(x, 3, _P) + 7) % _P
    y = pow(y2, (_P + 1) // 4, _P)
    if y * y % _P != y2:
        return None
    return x, y if y % 2 == 0 else _P - y


def schnorr_pubkey(sk32: bytes) -> bytes:
    return _mul(_G, int.from_bytes(sk32, "big"))[0].to_bytes(32, "big")


def schnorr_sign(msg32: bytes, sk32: bytes, aux: bytes | None = None) -> bytes:
    d = int.from_bytes(sk32, "big")
    pt = _mul(_G, d)
    if pt[1] % 2:
        d = _N - d
    aux = aux if aux is not None else secrets.token_bytes(32)
    t = (d ^ int.from_bytes(_tagged("BIP0340/aux", aux), "big")).to_bytes(32, "big")
    px = pt[0].to_bytes(32, "big")
    k = int.from_bytes(_tagged("BIP0340/nonce", t, px, msg32), "big") % _N
    r = _mul(_G, k)
    if r[1] % 2:
        k = _N - k
    rx = r[0].to_bytes(32, "big")
    e = int.from_bytes(_tagged("BIP0340/challenge", rx, px, msg32), "big") % _N
    return rx + ((k + e * d) % _N).to_bytes(32, "big")


def schnorr_verify(msg32: bytes, pub32: bytes, sig64: bytes) -> bool:
    try:
        if len(msg32) != 32 or len(pub32) != 32 or len(sig64) != 64:
            return False
        pt = _lift(int.from_bytes(pub32, "big"))
        r, s = int.from_bytes(sig64[:32], "big"), int.from_bytes(sig64[32:], "big")
        if pt is None or r >= _P or s >= _N:
            return False
        e = int.from_bytes(_tagged("BIP0340/challenge", sig64[:32], pub32, msg32), "big") % _N
        R = _add(_mul(_G, s), _mul(pt, _N - e))
        return R is not None and R[1] % 2 == 0 and R[0] == r
    except Exception:
        return False


# ------------------------------------------------------------------ hashes / digest
def request_hash(method: str, path: str, query: str = "") -> str:
    """native-like requestHash: sha256 of canonical {method,path,query}. Server recomputes it from the real request."""
    return hashlib.sha256(xc.canonical_json({"method": method.upper(), "path": path, "query": query}).encode()).hexdigest()


def iso_ms(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(ts * 1000) % 1000:03d}Z"


def parse_iso(s: str) -> float:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc).timestamp()


def auth_digest(*, network, profile, txid, out_index, amount, pay_to, pay_spk, req_hash, request_hash_, payment_id,
                challenge_id, input_index, expires_at) -> bytes:
    obj = {"scope": SCOPE, "network": network, "profile": profile, "transactionId": txid, "paymentOutputIndex": out_index,
           "amount": str(amount), "payTo": pay_to, "payToScriptPublicKey": pay_spk, "paymentRequirementsHash": req_hash,
           "requestHash": request_hash_, "paymentIdentifier": payment_id, "challengeId": challenge_id,
           "inputIndex": input_index, "expiresAt": expires_at}
    return hashlib.sha256(xc.canonical_json(obj).encode()).digest()


# ------------------------------------------------------------------ SDK dict <-> safe-json
def _spk_hex(spk):
    return f"{int(spk['version']):04x}" + spk["script"]


def sdk_to_safe(d: dict) -> dict:
    """kaspa-sdk Transaction.to_dict() -> kaspa-sdk-safe-json-v2.0.0 projection (u64 as strings, spk = version||script)."""
    ins = []
    for i in d["inputs"]:
        e = {"previousOutpoint": {"transactionId": i["previousOutpoint"]["transactionId"], "index": int(i["previousOutpoint"]["index"])},
             "sequence": str(i["sequence"]), "sigOpCount": int(i["sigOpCount"]), "signatureScript": i.get("signatureScript") or ""}
        if i.get("utxo"):
            e["utxo"] = {"amount": str(i["utxo"]["amount"]), "scriptPublicKey": _spk_hex(i["utxo"]["scriptPublicKey"])}
        ins.append(e)
    outs = [{"value": str(o["value"]), "scriptPublicKey": _spk_hex(o["scriptPublicKey"]), "covenant": o.get("covenant")}
            for o in d["outputs"]]
    return {"id": d["id"], "version": int(d["version"]), "inputs": ins, "outputs": outs, "lockTime": str(d["lockTime"]),
            "subnetworkId": d["subnetworkId"], "gas": str(d["gas"]), "payload": d.get("payload") or "",
            "storageMass": str(d.get("storageMass", d.get("mass", 0)))}


def safe_to_sdk(t: dict) -> dict:
    ins = [{"previousOutpoint": i["previousOutpoint"], "signatureScript": i["signatureScript"],
            "sequence": int(i["sequence"]), "sigOpCount": int(i["sigOpCount"]), "computeBudget": 0} for i in t["inputs"]]
    outs = [{"value": int(o["value"]), "scriptPublicKey": {"version": int(o["scriptPublicKey"][:4], 16), "script": o["scriptPublicKey"][4:]},
             "covenant": o.get("covenant")} for o in t["outputs"]]
    return {"id": xc.txid_v0(t), "version": int(t["version"]), "inputs": ins, "outputs": outs, "lockTime": int(t["lockTime"]),
            "subnetworkId": t["subnetworkId"], "gas": int(t["gas"]), "payload": t.get("payload") or "",
            "mass": int(t.get("storageMass", 0)), "storageMass": int(t.get("storageMass", 0))}


# ------------------------------------------------------------------ server side
def requirement_checks(acc: dict, ch: dict, server_addr: str):
    ex = acc.get("extra") or {}
    if acc.get("scheme") != xc.SCHEME or acc.get("asset") != xc.ASSET or acc.get("network") not in xc.NETWORKS:
        raise NativeError("payment_invalid", "scheme/asset/network")
    if ex.get("binding") != xc.BINDING or ex.get("profile") != xc.PROFILE:
        raise NativeError("payment_invalid", "binding/profile")
    if acc.get("payTo") != server_addr:
        raise NativeError("payment_invalid", "payTo differs")
    if str(acc.get("amount")) != str(ch["sompi"]):
        raise NativeError("payment_underpaid", "amount differs from the challenge")
    spk = xc.try_address_script_hex(server_addr)
    if not spk or str(ex.get("payToScriptPublicKey", "")).lower() != spk.lower():
        raise NativeError("payment_invalid", "payToScriptPublicKey")
    mt = acc.get("maxTimeoutSeconds")
    if not isinstance(mt, int) or isinstance(mt, bool) or not 0 < mt < 2**32:
        raise NativeError("payment_invalid", "maxTimeoutSeconds")
    return spk


def verify_payload(j: dict, ch: dict, *, server_addr: str, rid: str, req_hash_expected: str, now: float):
    """Pure checks on a decoded PaymentPayload against the stored challenge. Returns dict(txid, tx, payer, paid, pubkey, ...)."""
    acc, pl = j.get("accepted") or {}, j.get("payload") or {}
    spk = requirement_checks(acc, ch, server_addr)
    if ((acc.get("extra") or {}).get("sesamek") or {}).get("request_id") != rid:
        raise NativeError("payment_wrong_payload", "request_id echo differs")
    if pl.get("type") != "exact-transaction" or pl.get("profile") != xc.PROFILE or pl.get("transactionEncoding") != xc.TX_ENCODING:
        raise NativeError("payment_invalid", "payload type/profile/encoding")
    if "challengeId" in pl:
        raise NativeError("payment_invalid", "challengeId must be absent for standard-native")
    if pl.get("requestHash") != req_hash_expected:
        raise NativeError("payment_wrong_payload", "requestHash differs from the server-computed one")
    try:
        tx = json.loads(pl["transaction"])
        txid = xc.txid_v0(tx)
    except xc.CompatError as ex:
        raise NativeError("payment_invalid", str(ex))
    except Exception:
        raise NativeError("payment_invalid", "malformed transaction")
    if tx.get("id") and str(tx["id"]).lower() != txid:
        raise NativeError("payment_invalid", "convenience id != recomputed txid")
    if tx.get("payload") or int(tx.get("lockTime", 0)) or int(tx.get("gas", 0)) or tx.get("subnetworkId", "00" * 20) != "00" * 20:
        raise NativeError("payment_invalid", "payload/lockTime/gas/subnetwork must be empty/zero")
    ins, outs = tx.get("inputs") or [], tx.get("outputs") or []
    if not ins or not 1 <= len(outs) <= 2:
        raise NativeError("payment_invalid", "need >=1 input and 1 payment + <=1 change output")
    idx = pl.get("paymentOutputIndex")
    if not isinstance(idx, int) or isinstance(idx, bool) or not 0 <= idx < len(outs):
        raise NativeError("payment_invalid", "paymentOutputIndex")
    if outs[idx]["scriptPublicKey"].lower() != spk.lower() or str(outs[idx]["value"]) != str(ch["sompi"]):
        raise NativeError("payment_underpaid", "payment output != payTo/amount")
    if sum(1 for o in outs if o["scriptPublicKey"].lower() == spk.lower()) != 1:
        raise NativeError("payment_invalid", "exactly one output to payTo")
    payer = pl.get("payerAddress") or ""
    pspk = xc.try_address_script_hex(payer)
    if not pspk or not payer.startswith("kaspatest:"):
        raise NativeError("payment_invalid", "payerAddress (kaspatest only)")
    for k, o in enumerate(outs):
        if k != idx and o["scriptPublicKey"].lower() != pspk.lower():
            raise NativeError("payment_invalid", "change must return to payerAddress")
    auth = pl.get("authorization") or {}
    if auth.get("version") != SCOPE or not isinstance(auth.get("inputIndex"), int) or not 0 <= auth["inputIndex"] < len(ins):
        raise NativeError("payment_invalid", "authorization header")
    try:
        exp = parse_iso(auth["expiresAt"])
    except Exception:
        raise NativeError("payment_invalid", "expiresAt")
    if not now < exp <= now + acc["maxTimeoutSeconds"] + 0.001 or exp > ch["expires"] + 2.0:
        raise NativeError("payment_expired", "authorization outside the validity window")
    # payer pubkey = x-only key committed by the payer address (standard P2PK: 0x20 <32B> 0xac)
    if not (pspk.startswith("0000" + "20") and pspk.endswith("ac") and len(pspk) == 4 + 2 + 64 + 2):
        raise NativeError("payment_invalid", "payer must be a Schnorr P2PK address")
    pub = bytes.fromhex(pspk[6:70])
    rh = xc.requirements_hash(acc)
    dig = auth_digest(network=acc["network"], profile=xc.PROFILE, txid=txid, out_index=idx, amount=acc["amount"],
                      pay_to=acc["payTo"], pay_spk=spk, req_hash=rh, request_hash_=pl["requestHash"],
                      payment_id=(j.get("extensions") or {}).get("payment-identifier", {}).get("id") if isinstance((j.get("extensions") or {}).get("payment-identifier"), dict) else None,
                      challenge_id=None, input_index=auth["inputIndex"], expires_at=auth["expiresAt"])
    try:
        sig = bytes.fromhex(auth.get("signature", ""))
    except ValueError:
        sig = b""
    if auth.get("digest") and auth["digest"].lower() != dig.hex():
        raise NativeError("payment_invalid", "authorization digest mismatch")
    if not schnorr_verify(dig, pub, sig):
        raise NativeError("payment_invalid", "authorization signature invalid")
    return {"txid": txid, "tx": tx, "payer": payer, "paid": int(ch["sompi"]), "pub": pub, "pspk": pspk,
            "input_index": auth["inputIndex"], "idx": idx}


class ChainRpc:
    """wRPC access through the chain adapter (KaspaTN10._client). utxo_ok() asks the node, never trusts tx hints."""

    def __init__(self, chain):
        self.chain = chain

    async def utxo_ok(self, payer: str, outpoint: dict, spk_hex: str) -> bool:
        c = await self.chain._client()
        res = await c.get_utxos_by_addresses({"addresses": [payer]})
        for e in res["entries"]:
            op = e["outpoint"]
            if op["transactionId"] == outpoint["transactionId"] and int(op["index"]) == int(outpoint["index"]):
                s = (e.get("utxoEntry") or e)["scriptPublicKey"]
                s = s if isinstance(s, str) else f"{int(s['version']):04x}{s['script']}" if isinstance(s, dict) else str(s)
                return s.lower().endswith(spk_hex.lower()[4:])
        return False

    async def submit(self, sdk_tx: dict) -> str:
        from kaspa import Transaction
        c = await self.chain._client()
        r = await c.submit_transaction({"transaction": Transaction.from_dict(sdk_tx), "allowOrphan": False})
        return str(r["transactionId"])


class MockRpc:
    """Offline backend: any outpoint is 'funded'; submit returns the recomputed id."""

    def __init__(self):
        self.submitted = []

    async def utxo_ok(self, payer, outpoint, spk_hex):
        return True

    async def submit(self, sdk_tx):
        self.submitted.append(sdk_tx)
        return "mock-submit"


def default_rpc(ctx):
    r = getattr(ctx, "native_rpc", None)
    if r is not None:
        return r
    return MockRpc() if getattr(ctx.chain, "mode", "") == "mock" else ChainRpc(ctx.chain)


async def settle(ctx, key, sig_header, *, resource_path, query="", client=None, now=None):
    """(ok, error_code, info). Same contract as core.verify_payment; info adds native_response (PAYMENT-RESPONSE b64)."""
    s, now = ctx.s, time.time() if now is None else now
    if not ctx.limiter.allow("verify", client or "?", s.rl_verify_per_min):
        return False, "rate_limited", {}
    try:
        j = xc.b64_json_decode(sig_header)
        if not isinstance(j, dict) or j.get("x402Version") != xc.X402_VERSION:
            raise NativeError("payment_invalid", "x402Version")
        rid = (((j.get("accepted") or {}).get("extra") or {}).get("sesamek") or {}).get("request_id")
        ch = ctx.store.get_challenge(rid) if isinstance(rid, str) else None
        if not ch or ch["resource"] != key:
            raise NativeError("payment_wrong_payload", "unknown challenge")
        if ch["used"]:
            raise NativeError("payment_replayed", "challenge already used")
        if ch["expires"] < now:
            raise NativeError("payment_expired", "challenge expired")
        v = verify_payload(j, ch, server_addr=s.server_addr, rid=rid, now=now,
                           req_hash_expected=request_hash("GET", resource_path, query))
        if ctx.store.txid_seen(v["txid"]):
            raise NativeError("payment_replayed", "txid already seen")
        rpc = default_rpc(ctx)
        i = v["tx"]["inputs"][v["input_index"]]
        if not await rpc.utxo_ok(v["payer"], i["previousOutpoint"], v["pspk"]):
            raise NativeError("payment_invalid", "authorizing input is not a UTXO of payerAddress")
        if not ctx.store.consume(rid, v["txid"]):          # atomic anti-replay claim BEFORE broadcast (upstream rule)
            raise NativeError("payment_replayed", "claim lost")
        try:
            sub = await rpc.submit(safe_to_sdk(v["tx"]))
        except Exception as ex:
            raise NativeError("payment_invalid", f"broadcast refused: {str(ex)[:160]}")
        if sub != "mock-submit" and sub != v["txid"]:
            raise NativeError("payment_invalid", "node txid != recomputed txid")
    except (NativeError, xc.CompatError) as ex:
        return False, getattr(ex, "code", None) or xc.ERROR_MAP.get(getattr(ex, "reason", ""), "payment_invalid"), {}
    resp = xc.settlement_response(v["txid"], payer=v["payer"], amount=str(v["paid"]), network=j["accepted"]["network"],
                                  finality="mempool")
    return True, None, {"request_id": rid, "txid": v["txid"], "sompi": v["paid"], "accepted": False,
                        "native_response": xc.b64_json_encode(resp)}


# ------------------------------------------------------------------ client side
def build_payment_signature(*, challenge_b64: str, resource_path: str, query: str, entries, privkey_hex: str, payer: str,
                            now: float | None = None, rate: float = 100.0) -> tuple[str, dict]:
    """Builds + signs the tx locally (NOT broadcast) and returns (PAYMENT-SIGNATURE header, debug info).
    `entries`: list of kaspa UtxoEntryReference-compatible items; picks one via the chain planner (exact / change)."""
    from kaspa import Address, PaymentOutput, PrivateKey, create_transactions
    from sesamek.chain import entry_key, plan_pay
    now = time.time() if now is None else now
    req = xc.select_kaspa_exact(xc.decode_payment_required(challenge_b64))
    sompi = int(req["amount"])
    plans = plan_pay(entries, sompi, 0, rate, max_fee=10_000_000)
    if not plans:
        raise NativeError("no_utxo", "no exact/change-safe UTXO for this amount (split first)")
    p = plans[0]
    pk = PrivateKey(privkey_hex)
    res = create_transactions(network_id="testnet-10", entries=[p.entry], change_address=Address(payer),
                              outputs=[PaymentOutput(Address(req["payTo"]), sompi)], payload=b"", priority_fee=0, fee_rate=float(rate))
    if len(res["transactions"]) != 1:
        raise NativeError("build", "expected exactly one transaction")
    t = res["transactions"][0]
    t.sign([pk])
    safe = sdk_to_safe(t.transaction.to_dict())
    spk = req["extra"]["payToScriptPublicKey"]
    idx = next(k for k, o in enumerate(safe["outputs"]) if o["scriptPublicKey"] == spk)
    exp = iso_ms(now + int(req["maxTimeoutSeconds"]))
    rh = request_hash("GET", resource_path, query)
    dig = auth_digest(network=req["network"], profile=xc.PROFILE, txid=safe["id"], out_index=idx, amount=req["amount"],
                      pay_to=req["payTo"], pay_spk=spk, req_hash=xc.requirements_hash(req), request_hash_=rh,
                      payment_id=None, challenge_id=None, input_index=0, expires_at=exp)
    sig = schnorr_sign(dig, bytes.fromhex(privkey_hex))
    payload = {"x402Version": xc.X402_VERSION, "accepted": req,
               "payload": {"type": "exact-transaction", "profile": xc.PROFILE, "payerAddress": payer,
                           "transaction": json.dumps(safe, separators=(",", ":")), "transactionEncoding": xc.TX_ENCODING,
                           "paymentOutputIndex": idx, "requestHash": rh,
                           "authorization": {"version": SCOPE, "digest": dig.hex(), "inputIndex": 0, "expiresAt": exp,
                                             "signature": sig.hex()}}}
    return xc.b64_json_encode(payload), {"txid": safe["id"], "fee": int(t.fee_amount), "change": int(t.change_amount),
                                         "mode": p.mode, "entry": entry_key(p.entry), "payload": payload}
