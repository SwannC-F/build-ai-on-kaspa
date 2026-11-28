"""Paywall: gate any FastAPI endpoint with HTTP 402 paid in KAS (Kaspa testnet-10 or mock).

    app = FastAPI(); pay = Paywall(app)

    @app.get("/joke")
    @pay(price_kas=0.2)
    async def joke(): return {"joke": "..."}

Flow: no payment -> 402 (v1 body + `payment-required` + `payment-required-v2` headers, challenge id = request_id);
client pays on-chain with request_id as tx payload and retries with `X-PAYMENT: <txid>`; the provider verifies
(txid format, anti-replay, TTL, payTo, amount >= price, payload == request_id, payment_pending while indexing) and
runs the handler. TESTNET ONLY; not audited."""
from __future__ import annotations

import functools
import inspect
import os
import time
import typing
import warnings

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from . import core, kip9
from . import x402_compat as xc
from .backends import DEFAULT_REST, Tn10Rest

MOCK_PAY_TO = "kaspatest:qmockserver00000000000000000000000000000000000000000000server"
MOCK_PAYER = "kaspatest:qmockagent0000000000000000000000000000000000000000000000agent"
MOCK_PAY_PATH = "/_k402/mock/pay"
_REQ = "_k402_request"


class PaywallSettings:
    """What core.build_challenge / verify_payment read from `ctx.s`."""
    def __init__(self, mode, server_addr, challenge_ttl=120, min_conf=0, rl_challenge_per_min=120, rl_verify_per_min=30):
        self.mode, self.server_addr, self.challenge_ttl, self.min_conf = mode, server_addr, challenge_ttl, min_conf
        self.rl_challenge_per_min, self.rl_verify_per_min = rl_challenge_per_min, rl_verify_per_min


class Paywall:
    """Env defaults: KASPA402_MODE (mock|testnet, default mock), KASPA402_PAY_TO (kaspatest: address, required in
    testnet), KASPA402_REST (testnet-10 REST host), KASPA402_DB (sqlite path, default in-memory)."""

    def __init__(self, app=None, *, mode: str | None = None, pay_to: str | None = None, backend=None,
                 rest: str | None = None, db_path: str | None = None, challenge_ttl: int = 120, min_conf: int = 0,
                 enforce_kip9: bool | None = None, lookup_tries: int | None = None,
                 rl_challenge_per_min: int = 120, rl_verify_per_min: int = 30):
        from sesamek.chain import MockChain          # in-memory ledger + payer wallet for mock mode
        from sesamek.ratelimit import RateLimiter
        from sesamek.store import Store
        mode = (mode or os.environ.get("KASPA402_MODE", "mock")).lower()
        if mode not in ("mock", "testnet"):
            raise ValueError("mode must be 'mock' or 'testnet' (Kaspa testnet-10 only)")
        pay_to = pay_to or os.environ.get("KASPA402_PAY_TO") or (MOCK_PAY_TO if mode == "mock" else "")
        if not pay_to:
            raise ValueError("testnet mode needs pay_to= or KASPA402_PAY_TO (a kaspatest: address)")
        if not pay_to.startswith("kaspatest:"):
            raise ValueError("REFUSED: only kaspatest: addresses are allowed (TESTNET-10 only)")
        self.mode = mode
        self.s = PaywallSettings(mode, pay_to, challenge_ttl, min_conf, rl_challenge_per_min, rl_verify_per_min)
        if backend is None:
            backend = MockChain(MOCK_PAYER) if mode == "mock" else Tn10Rest(rest or os.environ.get("KASPA402_REST", DEFAULT_REST))
        self.chain = backend
        self.store = Store(db_path or os.environ.get("KASPA402_DB", ":memory:"))
        self.limiter = RateLimiter()
        self.enforce_kip9 = (mode == "testnet") if enforce_kip9 is None else enforce_kip9
        self.lookup_tries = lookup_tries
        self.routes: dict[str, int] = {}          # path -> price_sompi, informational (/.well-known/kaspa402)
        self.app = app
        if app is not None:
            self.install(app)

    # ------------------------------------------------------------------ app wiring
    def install(self, app):
        """Registers /.well-known/kaspa402 (price list) and, in mock mode only, the mock payer endpoint."""
        @app.get("/.well-known/kaspa402", include_in_schema=False)
        async def _info():
            return {"network": core.NETWORK, "payTo": self.s.server_addr, "mode": self.mode,
                    "routes": {p: {"kas": v / core.SOMPI} for p, v in self.routes.items()}}

        if self.mode == "mock":
            @app.post(MOCK_PAY_PATH, include_in_schema=False)
            async def _mock_pay(body: dict):
                """Mock mode only: lets a client in ANOTHER process pay with the provider's mock wallet (demo)."""
                try:
                    txid = await self.chain.pay(str(body["to"]), int(body["sompi"]), bytes.fromhex(body["payload_hex"]))
                except Exception as e:     # noqa: BLE001 - demo endpoint: report, never crash
                    return JSONResponse({"error": f"mock_pay_failed: {e}"}, status_code=400)
                return {"txid": txid}
        self.app = app

    # ------------------------------------------------------------------ decorator
    def __call__(self, price_kas: float, *, description: str | None = None):
        sompi = kip9.check_price(price_kas, enforce=self.enforce_kip9)
        if sompi < kip9.MIN_PRICE_SOMPI and not self.enforce_kip9:
            warnings.warn(f"price {price_kas} KAS is below the KIP-9 floor {kip9.MIN_PRICE_KAS_TN10} KAS: "
                          "unpayable on a real network (mock mode only)", stacklevel=2)

        def deco(fn):
            hints = typing.get_type_hints(fn)                       # resolve string annotations in the user's module
            sig = inspect.signature(fn)
            params = [p.replace(annotation=hints.get(p.name, p.annotation)) for p in sig.parameters.values()]
            own = next((p.name for p in params if p.annotation is Request), None)   # FastAPI injects ONE Request param
            req_name = own or _REQ
            if not own:
                params.append(inspect.Parameter(_REQ, inspect.Parameter.KEYWORD_ONLY, annotation=Request))
            is_async = inspect.iscoroutinefunction(fn)
            desc = description or (fn.__doc__ or fn.__name__).strip().splitlines()[0]

            @functools.wraps(fn)
            async def wrapper(*a, **kw):
                request: Request = kw[req_name] if own else kw.pop(req_name)
                gate = await self.gate(request, sompi, desc)
                if isinstance(gate, Response):
                    return gate
                out = await fn(*a, **kw) if is_async else await run_in_threadpool(fn, *a, **kw)
                return self._settled(out, gate)

            wrapper.__signature__ = sig.replace(parameters=params, return_annotation=inspect.Signature.empty)
            wrapper.__annotations__ = {p.name: p.annotation for p in params if p.annotation is not inspect.Parameter.empty}
            return wrapper
        return deco

    # ------------------------------------------------------------------ core gate
    async def gate(self, request: Request, sompi: int, description: str = ""):
        """Returns a 402/429 Response, or the settlement info dict when the request is paid and verified."""
        t0 = time.time()
        path = request.url.path
        self.routes.setdefault(path, sompi)
        client = request.client.host if request.client else "?"
        header, perr = core.resolve_payment(request.headers.get("x-payment"), request.headers.get("payment-signature"))
        chall = lambda err=None: core.build_challenge(self, path, sompi, resource=path, description=description,  # noqa: E731
                                                      error=err, client=client)
        if perr:
            return chall(perr)
        if not header:
            return chall()
        ok, err, info = await core.verify_payment(self, path, header, client, tries=self.lookup_tries)
        if not ok:
            return chall(err)
        ms = int((time.time() - t0) * 1000)
        self.store.add_payment(info["txid"], info["request_id"], path, info["sompi"], ms, self.mode, info["accepted"])
        info["verify_ms"] = ms
        request.state.k402 = info
        return info

    @staticmethod
    def _settled(out, info):
        """Attach PAYMENT-RESPONSE (upstream SettlementResponse shape) + our paid summary headers to the handler result."""
        resp = out if isinstance(out, Response) else JSONResponse(jsonable_encoder(out))
        resp.headers.update(xc.payment_response_headers(xc.settlement_response(info["txid"], amount=str(info["sompi"]))))
        resp.headers["x-k402-txid"] = info["txid"]
        resp.headers["x-k402-verify-ms"] = str(info["verify_ms"])
        return resp

    def payments(self, limit=50):
        return self.store.payments(limit)
