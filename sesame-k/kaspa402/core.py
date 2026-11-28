"""Shared x402-on-Kaspa server logic (challenge, parse, verify). Used by kaspa402.Paywall and by sesamek.server.

`ctx` is duck-typed: .s (mode, server_addr, challenge_ttl, min_conf, rl_challenge_per_min, rl_verify_per_min),
.store (sesamek.store.Store-like), .chain (async get_tx), .limiter (RateLimiter-like).
Accept iff: (1) challenge exists, unexpired, unused (atomic consume, txid unique); (2) tx visible (mempool, or accepted
when min_conf>0); (3) outputs to payTo >= price; (4) tx payload == request_id; (5) kaspatest: addresses only."""
import asyncio
import base64
import json
import re
import secrets
import time

from fastapi.responses import JSONResponse

from . import x402_compat as xc

SOMPI = 100_000_000
NETWORK = "kaspa-testnet-10"


_TXID = re.compile(r"^[0-9a-f]{64}$")
_MOCK_TXID = re.compile(r"^mock_[0-9a-f]{32}$")


def valid_txid(txid, mode="testnet") -> bool:
    """Real TN10 txids are exactly 64 lowercase hex chars; mock txids (mock mode only) are mock_ + 32 hex."""
    if not isinstance(txid, str):
        return False
    return bool(_TXID.match(txid) or (mode == "mock" and _MOCK_TXID.match(txid)))


def build_challenge(ctx, key, sompi, *, resource, description, mime="application/json", error=None, client=None):
    """402 response. v1 JSON body + `payment-required` (b64 v1) + `payment-required-v2` (upstream shape, informational).
    `key` = what the challenge is bound to (stored in the ledger); `resource` = what the client sees."""
    s = ctx.s
    if error == "payment_pending":      # same X-PAYMENT, same request_id: no new challenge (would burn the rate budget)
        return JSONResponse({"error": "payment_pending", "retry_after_s": 3,
                             "hint": "tx not indexed yet; retry the SAME X-PAYMENT header"},
                            status_code=402, headers={"retry-after": "3"})
    if not ctx.limiter.allow("challenge", client or "?", s.rl_challenge_per_min):
        return JSONResponse({"error": "rate_limited"}, status_code=429, headers={"retry-after": "60"})
    rid = "sk_" + secrets.token_hex(8)
    if not ctx.store.new_challenge(rid, key, sompi, s.challenge_ttl):
        return JSONResponse({"error": "too_many_open_challenges"}, status_code=429, headers={"retry-after": "30"})
    body = {"x402Version": 1, "error": error or "payment_required",
            "accepts": [{"scheme": "exact", "network": NETWORK, "asset": "KAS",
                         "maxAmountRequired": str(sompi), "amountKAS": f"{sompi / SOMPI:g}", "payTo": s.server_addr,
                         "resource": resource, "description": description, "mimeType": mime,
                         "extra": {"request_id": rid, "payload_hex": rid.encode().hex(),
                                   "expires_at": int(time.time()) + s.challenge_ttl, "min_confirmations": s.min_conf}}]}
    hdr = {"payment-required": base64.b64encode(json.dumps(body).encode()).decode()}
    try:   # same challenge in the upstream kaspa-x402 v2 shape (informational: native settlement not implemented)
        hdr["payment-required-v2"] = xc.b64_json_encode(xc.render_payment_required(body))
    except xc.CompatError:
        pass
    return JSONResponse(body, status_code=402, headers=hdr)


def parse_payment(header: str):
    """X-PAYMENT = raw txid, or base64 JSON {"txid","request_id"}."""
    h = header.strip()
    try:
        j = json.loads(base64.b64decode(h, validate=True))
        if isinstance(j, dict) and j.get("txid"):
            return str(j["txid"]), j.get("request_id")
    except Exception:
        pass
    return h, None


def resolve_payment(x_payment, payment_signature):
    """(legacy_header | None, error_code | None). X-PAYMENT (ours) wins. PAYMENT-SIGNATURE is accepted in the legacy
    shape (txid / {"txid"}); a native upstream PaymentPayload is parsed and refused honestly: the server-side
    broadcast + Schnorr authorization path is NOT implemented (research/X402_ALIGNMENT.md)."""
    if x_payment:
        return x_payment, None
    if not payment_signature:
        return None, None
    try:
        p = xc.parse_payment_header(payment_signature)
    except xc.CompatError:
        return None, "payment_invalid"
    if p.native:
        return None, "payment_native_unsupported"
    return p.legacy_header(), None


async def fetch_tx(ctx, txid, tries=6):
    """Poll for a tx. On testnet the chain adapter itself enforces <= 1 REST request/s, so this is the whole budget."""
    for i in range(tries):
        tx = await ctx.chain.get_tx(txid)
        if tx:
            return tx
        if i < tries - 1:
            await asyncio.sleep(0.05 if ctx.s.mode == "mock" else 0.5)
    return None


async def verify_payment(ctx, key, header, client=None, *, fetch=None, valid=None, tries=None):
    """Returns (ok, error_code, info). `fetch(ctx, txid, tries)` / `valid(txid, mode)` can be swapped (tests)."""
    s = ctx.s
    fetch = fetch or fetch_tx
    valid = valid or valid_txid
    txid, claimed = parse_payment(header)
    if not valid(txid, s.mode):                      # strict format BEFORE any lookup (no URL/path steering)
        return False, "payment_invalid", {}
    if claimed is not None and not isinstance(claimed, str):
        return False, "payment_invalid", {}
    if ctx.store.txid_seen(txid):
        return False, "payment_replayed", {}
    if not ctx.limiter.allow("verify", client or "?", s.rl_verify_per_min):
        return False, "rate_limited", {}
    tx = await fetch(ctx, txid, tries if tries is not None else (1 if s.mode == "mock" else 30))
    if not tx:
        # testnet: a well-formed txid not indexed yet (REST lag 6-15 s) is pending, not invalid: the client retries the SAME header
        return False, ("payment_invalid" if s.mode == "mock" else "payment_pending"), {}
    payload = tx["payload"].decode("utf-8", "ignore")
    rid = payload
    if claimed and claimed != payload:
        return False, "payment_wrong_payload", {}
    ch = ctx.store.get_challenge(rid)
    if not ch or ch["resource"] != key:
        return False, "payment_wrong_payload", {}
    if ch["used"]:
        return False, "payment_replayed", {}
    if ch["expires"] < time.time():
        return False, "payment_expired", {}
    for o in tx["outputs"]:
        if o["addr"].startswith("kaspa:"):
            return False, "payment_invalid", {}          # mainnet address anywhere: hard refuse
    paid = sum(o["sompi"] for o in tx["outputs"] if o["addr"] == s.server_addr)
    if paid < ch["sompi"]:
        return False, "payment_underpaid", {}
    if s.min_conf > 0 and not tx["accepted"]:
        return False, "payment_invalid", {"pending": True}
    if not ctx.store.consume(rid, txid):
        return False, "payment_replayed", {}
    return True, None, {"request_id": rid, "txid": txid, "sompi": paid, "accepted": tx["accepted"]}
