"""Async client that pays an HTTP 402 in KAS and retries.

    async with Kaspa402Client.mock(base_url) as c:        # mock wallet served by the provider (demo)
        r = await c.get(base_url + "/joke")               # 402 -> pay -> 200

    Kaspa402Client.from_env()                              # Kaspa testnet-10 wallet from .env (KASPA_PRIVKEY...)

A wallet is any object with `async pay(to, sompi, payload: bytes) -> txid` (sesamek MockChain / KaspaTN10 fit).
Guards: kaspatest: payTo only, network kaspa-testnet-10 only, price <= max_price_kas. TESTNET ONLY."""
from __future__ import annotations

import asyncio
import base64
import json
import time

import httpx

from . import x402_compat as xc
from .core import NETWORK, SOMPI
from .server import MOCK_PAY_PATH


class PaymentError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(f"{code} {detail}".strip())
        self.code = code


class RemoteMockWallet:
    """Pays through the provider's mock endpoint (mock mode only), so client and server can be separate processes."""
    def __init__(self, base_url: str, http: httpx.AsyncClient | None = None):
        self.base_url = base_url.rstrip("/")
        self.http = http

    async def pay(self, to, sompi, payload: bytes):
        r = await self.http.post(self.base_url + MOCK_PAY_PATH,
                                 json={"to": to, "sompi": int(sompi), "payload_hex": payload.hex()})
        if r.status_code != 200:
            raise PaymentError("wallet_failed", r.text[:200])
        return r.json()["txid"]


def _challenge(resp: httpx.Response):
    """The accepted requirement: from the v1 JSON body, else from the upstream v2 header (extra.sesamek)."""
    try:
        acc = resp.json()["accepts"][0]
        if acc.get("extra", {}).get("request_id"):
            return acc
    except Exception:
        pass
    h = resp.headers.get("payment-required-v2") or resp.headers.get(xc.H_REQUIRED)
    if h:
        try:
            req = xc.decode_payment_required(h)["accepts"][0]
            ex = req["extra"]["sesamek"]
            return {"network": xc.NETWORK_TO_OURS.get(req["network"]), "payTo": req["payTo"],
                    "maxAmountRequired": req["amount"], "extra": ex}
        except Exception:
            pass
    raise PaymentError("bad_challenge", "402 without a usable x402 challenge")


class Kaspa402Client:
    def __init__(self, wallet, *, http: httpx.AsyncClient | None = None, max_price_kas: float = 1.0,
                 max_wait_s: float = 60.0, backoff_s: float = 1.0, backoff_max_s: float = 8.0):
        self.wallet = wallet
        self.http = http or httpx.AsyncClient(timeout=30)
        self._own_http = http is None
        if getattr(wallet, "http", 1) is None:
            wallet.http = self.http
        self.max_price_sompi = int(round(max_price_kas * SOMPI))
        self.max_wait_s, self.backoff_s, self.backoff_max_s = max_wait_s, backoff_s, backoff_max_s
        self.payments: list[dict] = []

    @classmethod
    def mock(cls, base_url: str | None = None, *, wallet=None, **kw):
        """Mock wallet: pass the provider's `Paywall.chain` (same process) or a base_url (separate process)."""
        if wallet is None:
            if not base_url:
                raise ValueError("mock client needs wallet= (in-process) or base_url= (remote mock wallet)")
            wallet = RemoteMockWallet(base_url)
        return cls(wallet, **kw)

    @classmethod
    def from_env(cls, env_path=None, **kw):
        """Real Kaspa testnet-10 wallet from .env (KASPA_MODE=testnet, KASPA_PRIVKEY, KASPA_ADDRESS). Never printed."""
        from sesamek.chain import make_chain
        from sesamek.config import load_settings
        s = load_settings(env_path=env_path)
        return cls(make_chain(s), **kw)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()

    async def aclose(self):
        if self._own_http:
            await self.http.aclose()

    async def get(self, url, **kw) -> httpx.Response:
        return await self.request("GET", url, **kw)

    async def request(self, method, url, **kw) -> httpx.Response:
        headers = dict(kw.pop("headers", None) or {})
        r = await self.http.request(method, url, headers=headers, **kw)
        if r.status_code != 402:
            return r
        acc = _challenge(r)
        if acc.get("network") != NETWORK:
            raise PaymentError("invalid_network", str(acc.get("network")))
        if not str(acc.get("payTo", "")).startswith("kaspatest:"):
            raise PaymentError("refused_address", "only kaspatest: payTo is accepted (testnet only)")
        sompi = int(acc["maxAmountRequired"])
        if sompi > self.max_price_sompi:
            raise PaymentError("price_too_high", f"{sompi / SOMPI:g} KAS > max {self.max_price_sompi / SOMPI:g} KAS")
        t0 = time.time()
        txid = await self.wallet.pay(acc["payTo"], sompi, bytes.fromhex(acc["extra"]["payload_hex"]))
        t_pay = time.time()
        headers["X-PAYMENT"] = txid
        deadline, delay = time.time() + self.max_wait_s, self.backoff_s
        tries = 0
        while True:
            r2 = await self.http.request(method, url, headers=headers, **kw)
            tries += 1
            if not (r2.status_code == 402 and _err(r2) == "payment_pending" and time.time() < deadline):
                break
            await asyncio.sleep(delay)          # indexer lag: retry the SAME X-PAYMENT with backoff
            delay = min(delay * 1.5, self.backoff_max_s)
        if r2.status_code != 200:
            raise PaymentError(_err(r2) or f"http_{r2.status_code}", f"txid {txid}")
        self.payments.append({"url": url, "txid": txid, "sompi": sompi, "request_id": acc["extra"]["request_id"],
                              "pay_ms": int((t_pay - t0) * 1000), "unlock_ms": int((time.time() - t_pay) * 1000),
                              "tries": tries})
        return r2


def _err(resp):
    try:
        return resp.json().get("error")
    except Exception:
        return None


def decode_settlement(resp: httpx.Response):
    """The provider's PAYMENT-RESPONSE header (upstream SettlementResponse shape), or None."""
    h = resp.headers.get(xc.H_RESPONSE)
    return xc.b64_json_decode(h) if h else None
