"""Chain backends the paywall verifies against. A backend is any object with `async get_tx(txid) -> dict | None`:
{"txid", "outputs": [{"addr","sompi"}], "payload": bytes, "accepted": bool}.

  * MockChain (sesamek.chain): in-memory, also acts as the payer wallet for demos/tests.
  * Tn10Rest: read-only Kaspa testnet-10 REST lookup (no private key on the provider side)."""
from __future__ import annotations

import asyncio
import time
from urllib.parse import urlparse

import httpx

from .core import valid_txid

DEFAULT_REST = "https://api-tn10.kaspa.org"


class BackendError(Exception):
    pass


def guard_rest(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if not (("tn10" in host or "testnet" in host) and host != "api.kaspa.org"):
        raise BackendError(f"REFUSED: REST host '{host}' is not a testnet-10 host (needs 'tn10' or 'testnet')")
    return url.rstrip("/")


class Tn10Rest:
    """GET {rest}/transactions/{txid}, serialized, <= 1 request/s to the public host. Outputs/payload/is_accepted."""
    mode = "testnet"

    def __init__(self, rest: str = DEFAULT_REST, *, min_gap_s: float = 1.0, http: httpx.AsyncClient | None = None):
        self.rest = guard_rest(rest)
        self.http = http or httpx.AsyncClient(timeout=8)
        self._lock = asyncio.Lock()
        self._last = 0.0
        self._gap = min_gap_s

    async def get_tx(self, txid):
        if not valid_txid(txid, "testnet"):          # never put caller input into the URL path unvalidated
            return None
        async with self._lock:
            gap = self._gap - (time.monotonic() - self._last)
            if gap > 0:
                await asyncio.sleep(gap)
            self._last = time.monotonic()
            try:
                r = await self.http.get(f"{self.rest}/transactions/{txid}")
            except httpx.HTTPError:
                return None
        if r.status_code != 200:
            return None
        j = r.json()
        outs = [{"addr": o.get("script_public_key_address", ""), "sompi": int(o.get("amount", 0))}
                for o in j.get("outputs", [])]
        try:
            payload = bytes.fromhex(j.get("payload") or "")
        except ValueError:
            payload = b""
        return {"txid": txid, "outputs": outs, "payload": payload, "accepted": bool(j.get("is_accepted"))}

    async def close(self):
        await self.http.aclose()
