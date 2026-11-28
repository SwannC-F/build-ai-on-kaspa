"""Compatibility layer with the community Kaspa x402 binding (github.com/elldeeone/kaspa-x402, standard 1.0.1).

Pure functions, no I/O, no server import (server.py stays untouched; the integrator wires these in).
See research/X402_ALIGNMENT.md for the field-by-field comparison and the deviations that cannot be bridged.

What this module does
  * render_payment_required(body)   our v1 402 body  -> their x402 v2 PaymentRequired (exact / standard-native)
  * payment_required_headers(body)  {"payment-required": base64(v2)} (their canonical header name)
  * parse_payment_header(value)     their PAYMENT-SIGNATURE / our X-PAYMENT (txid or base64 {"txid"}) -> ParsedPayment
  * settlement_response(...)        their PAYMENT-RESPONSE object + header encoder
  * helpers: Kaspa address -> scriptPublicKey, v0 txid recompute, canonical JSON + requirements hash

Hard limits (not bridgeable here, see the doc): their exact scheme requires an EMPTY tx payload and a signed,
unbroadcast transaction plus a Schnorr request authorization; ours binds payment to a challenge through the tx
payload and expects an already broadcast txid. parse_payment_header therefore flags needs_broadcast and leaves
the request_id mapping to the challenge extra echoed in `accepted`.
"""
from __future__ import annotations

import base64
import hashlib
import json
import time
from dataclasses import dataclass, field

X402_VERSION = 2
LEGACY_VERSION = 1
SCHEME = "exact"
BINDING = "kaspa-exact-v2"
PROFILE = "standard-native"
TX_ENCODING = "kaspa-sdk-safe-json-v2.0.0"
ASSET = "KAS"
NETWORKS = ("kaspa:testnet-10",)            # kaspa:mainnet is recognised by the spec but REFUSED here (TN10 only)
MAINNET = "kaspa:mainnet"
OUR_NETWORK = "kaspa-testnet-10"
NETWORK_TO_THEIRS = {OUR_NETWORK: "kaspa:testnet-10"}
NETWORK_TO_OURS = {v: k for k, v in NETWORK_TO_THEIRS.items()}
H_REQUIRED = "PAYMENT-REQUIRED"             # server -> client, base64(PaymentRequired)
H_PAYMENT = "PAYMENT-SIGNATURE"             # client -> server, base64(PaymentPayload)
H_RESPONSE = "PAYMENT-RESPONSE"             # server -> client, base64(SettlementResponse)
LEGACY_HEADERS = ("X-PAYMENT", "X-PAYMENT-RESPONSE")   # explicitly "not part of this standard" upstream
MAX_HEADER_BYTES = 256 * 1024               # our own bound (the upstream budget is separate)
SOMPI = 100_000_000

# our error code -> upstream public wire reason (errors.md)
ERROR_MAP = {
    "payment_required": "invalid_payload",           # no payment presented: plain 402, kept for completeness
    "payment_invalid": "invalid_payload",
    "payment_wrong_payload": "invalid_payload",
    "payment_replayed": "invalid_transaction_state",
    "payment_expired": "invalid_payment_requirements",
    "payment_underpaid": "invalid_payment_requirements",
    "payment_unconfirmed": "invalid_transaction_state",
    "payment_pending": "invalid_transaction_state",
}


class CompatError(ValueError):
    """Malformed or unsupported x402 v2 material. .reason is the upstream public wire reason."""

    def __init__(self, reason, msg=""):
        super().__init__(msg or reason)
        self.reason = reason


# ----------------------------------------------------------------------------- addresses
_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_GEN = (0x98F2BC8E61, 0x79B76D99E2, 0xF33E5FB3C4, 0xAE2EABE2A8, 0x1E4F43E470)


def _polymod(values):
    c = 1
    for d in values:
        c0 = c >> 35
        c = ((c & 0x07FFFFFFFF) << 5) ^ d
        for i, g in enumerate(_GEN):
            if (c0 >> i) & 1:
                c ^= g
    return c ^ 1


def decode_address(addr):
    """Kaspa bech32 address -> (prefix, version, payload bytes). Raises CompatError on a bad checksum."""
    if not isinstance(addr, str) or ":" not in addr:
        raise CompatError("invalid_payment_requirements", "bad address")
    prefix, data = addr.split(":", 1)
    try:
        vals = [_CHARSET.index(ch) for ch in data]
    except ValueError:
        raise CompatError("invalid_payment_requirements", "bad address charset") from None
    if len(vals) <= 8:
        raise CompatError("invalid_payment_requirements", "address too short")
    if _polymod([ord(c) & 31 for c in prefix] + [0] + vals) != 0:
        raise CompatError("invalid_payment_requirements", "bad address checksum")
    acc = bits = 0
    out = bytearray()
    for v in vals[:-8]:
        acc = (acc << 5) | v
        bits += 5
        while bits >= 8:
            bits -= 8
            out.append((acc >> bits) & 0xFF)
    if not out:
        raise CompatError("invalid_payment_requirements", "empty address payload")
    return prefix, out[0], bytes(out[1:])


def address_script_hex(addr):
    """Serialized scriptPublicKey (2-byte version 0000 + script) for a Kaspa address, as in payToScriptPublicKey."""
    _, ver, pk = decode_address(addr)
    if ver == 0 and len(pk) == 32:
        return "0000" + "20" + pk.hex() + "ac"          # Schnorr P2PK
    if ver == 1 and len(pk) == 33:
        return "0000" + "21" + pk.hex() + "ab"          # ECDSA P2PK
    if ver == 8 and len(pk) == 32:
        return "0000" + "aa" + "20" + pk.hex() + "87"   # P2SH
    raise CompatError("invalid_payment_requirements", "unsupported address version")


def try_address_script_hex(addr):
    """Same, but None for mock/invalid addresses (mock mode uses non-bech32 placeholders)."""
    try:
        return address_script_hex(addr)
    except CompatError:
        return None


# ----------------------------------------------------------------------------- canonical json / hashes
def canonical_json(obj):
    """Upstream canonical JSON: keys sorted (UTF-16 code units), compact, no undefined/non-finite. ASCII-only keys here."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def requirements_hash(req):
    """paymentRequirementsHash = sha256(canonical JSON of the selected PaymentRequirements)."""
    return hashlib.sha256(canonical_json(req).encode()).hexdigest()


def _u(n, size):
    return int(n).to_bytes(size, "little")


def _vb(b):
    return _u(len(b), 8) + b


def txid_v0(tx):
    """Recompute a version-0 transaction id from a kaspa-sdk-safe-json-v2.0.0 projection (BLAKE2b-256 key
    'TransactionID'; signature scripts, sigop counts and storage mass excluded). Verified against the upstream vector."""
    if int(tx.get("version", -1)) != 0:
        raise CompatError("invalid_payload", "only version-0 (standard-native) transactions are supported")
    p = _u(0, 2) + _u(len(tx["inputs"]), 8)
    for i in tx["inputs"]:
        o = i["previousOutpoint"]
        p += bytes.fromhex(o["transactionId"]) + _u(o["index"], 4) + _vb(b"") + _u(i["sequence"], 8)
    p += _u(len(tx["outputs"]), 8)
    for o in tx["outputs"]:
        spk = bytes.fromhex(o["scriptPublicKey"])           # 2-byte script version || script
        p += _u(o["value"], 8) + spk[:2] + _vb(spk[2:])
    p += _u(tx.get("lockTime", 0), 8) + bytes.fromhex(tx.get("subnetworkId", "00" * 20)) + _u(tx.get("gas", 0), 8)
    p += _vb(bytes.fromhex(tx.get("payload", "") or ""))
    return hashlib.blake2b(p, digest_size=32, key=b"TransactionID").hexdigest()


# ----------------------------------------------------------------------------- b64 json
def b64_json_encode(obj):
    return base64.b64encode(canonical_json(obj).encode()).decode()


def b64_json_decode(value):
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_HEADER_BYTES:
        raise CompatError("invalid_payload", "header empty or over budget")
    try:
        return json.loads(base64.b64decode(value.strip(), validate=True))
    except Exception:
        raise CompatError("invalid_payload", "header must contain base64-encoded JSON") from None


# ----------------------------------------------------------------------------- render: ours -> theirs
def _accept_ours(body):
    acc = (body or {}).get("accepts") or []
    if not acc or not isinstance(acc[0], dict):
        raise CompatError("invalid_payment_requirements", "no accepts entry")
    return acc[0]


def render_payment_required(body, *, resource_url=None, now=None, strict=False):
    """Our x402Version-1 402 body -> upstream x402 v2 PaymentRequired (scheme exact, profile standard-native).

    Our request_id/payload_hex/expires_at/min_confirmations are preserved under extra.sesamek (verifiers must ignore
    unknown extra fields). finality: upstream allows only accepted|confirmed and says mempool is NOT sufficient; with
    min_confirmations == 0 we only see the mempool, so we say "mempool" honestly (a strict upstream client will skip
    the entry) unless strict=True, which forces "accepted" (use only when MIN_CONF >= 1)."""
    a = _accept_ours(body)
    net = NETWORK_TO_THEIRS.get(a.get("network"))
    if net is None:
        raise CompatError("invalid_network", f"unmapped network {a.get('network')!r}")
    ex = a.get("extra") or {}
    now = int(time.time() if now is None else now)
    exp = ex.get("expires_at")
    timeout = max(1, int(exp) - now) if isinstance(exp, (int, float)) else 60
    minconf = int(ex.get("min_confirmations", 0) or 0)
    extra = {"binding": BINDING, "profile": PROFILE, "paymentFlow": "upfront",
             "finality": "confirmed" if minconf > 1 else ("accepted" if (minconf >= 1 or strict) else "mempool"),
             "transactionEncoding": TX_ENCODING, "assetKind": "native", "assetDecimals": 8,
             "sesamek": {k: ex[k] for k in ("request_id", "payload_hex", "expires_at", "min_confirmations") if k in ex}}
    spk = try_address_script_hex(a.get("payTo"))
    if spk:
        extra["payToScriptPublicKey"] = spk                   # absent for mock placeholder addresses (non-compliant)
    req = {"scheme": SCHEME, "network": net, "amount": str(a["maxAmountRequired"]), "asset": ASSET,
           "payTo": a["payTo"], "maxTimeoutSeconds": timeout, "extra": extra}
    out = {"x402Version": X402_VERSION, "error": (body or {}).get("error") or "payment_required",
           "resource": {"url": resource_url or a.get("resource", ""), "description": a.get("description", ""),
                        "mimeType": a.get("mimeType", "application/json")},
           "accepts": [req]}
    return out


def payment_required_headers(body, **kw):
    """Header dict for the 402 response: their canonical PAYMENT-REQUIRED (HTTP headers are case-insensitive)."""
    return {H_REQUIRED.lower(): b64_json_encode(render_payment_required(body, **kw))}


def decode_payment_required(value):
    """Decode + shallow-validate a PAYMENT-REQUIRED header (client side / tests)."""
    j = b64_json_decode(value)
    if not isinstance(j, dict) or j.get("x402Version") != X402_VERSION or not isinstance(j.get("accepts"), list):
        raise CompatError("invalid_x402_version", "not an x402 v2 PaymentRequired")
    return j


def select_kaspa_exact(payment_required):
    """Client-side offer selection: first supported exact/standard-native entry; foreign entries are skipped."""
    for r in payment_required.get("accepts", []):
        if (isinstance(r, dict) and r.get("scheme") == SCHEME and r.get("network") in NETWORKS and r.get("asset") == ASSET
                and (r.get("extra") or {}).get("binding") == BINDING and (r["extra"].get("profile") == PROFILE)):
            return r
    raise CompatError("invalid_payment_requirements", "no supported Kaspa exact entry")


# ----------------------------------------------------------------------------- parse: theirs -> ours
@dataclass
class ParsedPayment:
    txid: str
    request_id: str | None = None          # our challenge id, from accepted.extra.sesamek.request_id (None for legacy txid)
    native: bool = False                   # True = upstream PaymentPayload; False = our legacy X-PAYMENT
    needs_broadcast: bool = False          # upstream clients sign but do NOT broadcast; the server must submit the tx
    transaction: dict | None = None        # decoded safe-json projection (native only)
    paid_sompi: int | None = None          # value of the payTo output (native only)
    payment_identifier: str | None = None
    request_hash: str | None = None
    accepted: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)

    def legacy_header(self):
        """Value to hand to the existing verify_payment(): base64 JSON {"txid","request_id"} (their parser accepts it)."""
        d = {"txid": self.txid}
        if self.request_id:
            d["request_id"] = self.request_id
        return base64.b64encode(json.dumps(d).encode()).decode()


def parse_legacy(header):
    """Our current format: raw txid, or base64 JSON {"txid","request_id"}. Mirrors server.parse_payment."""
    h = (header or "").strip()
    try:
        j = json.loads(base64.b64decode(h, validate=True))
        if isinstance(j, dict) and j.get("txid"):
            return ParsedPayment(str(j["txid"]), j.get("request_id"))
    except Exception:
        pass
    return ParsedPayment(h)


def parse_payment_header(value, *, expected=None, now=None):
    """Accept BOTH formats. expected = our rendered requirement (accepts[0] of render_payment_required) to compare
    against; when given, accepted must equal it exactly (upstream rule: accepted must match a server offer)."""
    value = (value or "").strip()
    if not value:
        raise CompatError("invalid_payload", "empty payment header")
    try:
        j = json.loads(base64.b64decode(value, validate=True)) if len(value) <= MAX_HEADER_BYTES else None
    except Exception:
        j = None
    if not (isinstance(j, dict) and j.get("x402Version") == X402_VERSION and "payload" in j):
        if isinstance(j, dict) and j.get("x402Version") not in (None, X402_VERSION) and "payload" in j:
            raise CompatError("invalid_x402_version", "unsupported x402 version")
        return parse_legacy(value)                              # backward compatible: txid / {"txid"}
    return _parse_native(j, expected=expected, now=now)


def _parse_native(j, *, expected, now):
    acc, pl = j.get("accepted"), j.get("payload")
    if not isinstance(acc, dict) or not isinstance(pl, dict):
        raise CompatError("invalid_payload", "accepted/payload must be objects")
    if acc.get("scheme") != SCHEME:
        raise CompatError("invalid_scheme", "only exact is supported")
    net = acc.get("network")
    if net == MAINNET:
        raise CompatError("invalid_network", "REFUSED: mainnet (TESTNET-10 only)")
    if net not in NETWORKS:
        raise CompatError("invalid_network", f"unsupported network {net!r}")
    ex = acc.get("extra") or {}
    if acc.get("asset") != ASSET or ex.get("binding") != BINDING or ex.get("profile") != PROFILE:
        raise CompatError("invalid_payment_requirements", "only exact/standard-native on KAS is supported")
    if expected is not None and acc != expected:
        raise CompatError("invalid_payment_requirements", "accepted does not match the offered requirements")
    if pl.get("type") != "exact-transaction" or pl.get("transactionEncoding") != TX_ENCODING:
        raise CompatError("invalid_payload", "unsupported payload type/encoding")
    raw = pl.get("transaction")
    try:
        tx = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        tx = None
    if not isinstance(tx, dict):
        raise CompatError("invalid_payload", "transaction must be a safe-json string")
    try:
        txid = txid_v0(tx)
    except CompatError:
        raise
    except Exception:
        raise CompatError("invalid_payload", "malformed transaction projection") from None
    if tx.get("id") and str(tx["id"]).lower() != txid:
        raise CompatError("invalid_payload", "convenience id disagrees with recomputed transaction id")
    idx = pl.get("paymentOutputIndex", 0)
    outs = tx.get("outputs") or []
    if not isinstance(idx, int) or isinstance(idx, bool) or not 0 <= idx < len(outs):
        raise CompatError("invalid_payload", "bad paymentOutputIndex")
    out = outs[idx]
    spk = ex.get("payToScriptPublicKey")
    if spk and str(out.get("scriptPublicKey", "")).lower() != spk.lower():
        raise CompatError("invalid_payload", "payment output script differs from payToScriptPublicKey")
    paid = int(out["value"])
    if str(paid) != str(acc.get("amount")):
        raise CompatError("invalid_payment_requirements", "payment output value != advertised amount (exact)")
    warns = []
    if tx.get("payload"):
        warns.append("tx payload non-empty: upstream exact requires an empty payload")
    auth = pl.get("authorization") or {}
    if not auth.get("signature") or not pl.get("requestHash"):
        warns.append("request authorization missing: NOT verified here (Schnorr check not implemented)")
    else:
        warns.append("request authorization present but its Schnorr signature is NOT verified by this module")
    if auth.get("expiresAt"):
        warns.append("authorization expiry not enforced here")
    pid = None
    pi = (j.get("extensions") or {}).get("payment-identifier")
    if isinstance(pi, dict):
        info = pi.get("info") if isinstance(pi.get("info"), dict) else pi
        pid = info.get("id") if isinstance(info.get("id"), str) else None
    rid = (ex.get("sesamek") or {}).get("request_id") or ex.get("request_id")
    return ParsedPayment(txid, rid if isinstance(rid, str) else None, True, True, tx, paid, pid,
                         pl.get("requestHash"), acc, warns)


# ----------------------------------------------------------------------------- settlement response
def settlement_response(txid, *, payer="", amount="0", network="kaspa:testnet-10", finality="accepted",
                        success=True, error_reason=None):
    """Upstream SettlementResponse (no x402Version field). Failure: success false, errorReason, transaction ''."""
    if not success:
        return {"success": False, "errorReason": ERROR_MAP.get(error_reason, error_reason or "unexpected_settle_error"),
                "transaction": "", "network": network, "payer": payer}
    return {"success": True, "transaction": txid, "network": network, "payer": payer, "amount": str(amount),
            "extensions": {"kaspa": {"binding": BINDING, "profile": PROFILE, "paymentOutputIndex": 0,
                                     "finality": finality, "transactionEncoding": TX_ENCODING}}}


def payment_response_headers(resp):
    return {H_RESPONSE.lower(): b64_json_encode(resp)}


def to_wire_error(our_code):
    return ERROR_MAP.get(our_code, "unexpected_settle_error")
