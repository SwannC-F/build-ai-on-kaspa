"""ChainAdapter: MockChain (in-memory) and KaspaTN10 (real, kaspa==2.1.0 SDK + REST verify).
Interface (all async): pay(to, sompi, payload)->txid, get_tx(txid)->dict|None, anchor(payload)->txid, balance()->sompi.
get_tx -> {"txid","outputs":[{"addr","sompi"}],"payload":bytes,"accepted":bool}"""
import asyncio
import hashlib
import os
import re
import time

import httpx

from .config import SOMPI, guard_address


class ChainError(Exception):
    pass


_TXID = re.compile(r"^[0-9a-f]{64}$")
_MOCK_TXID = re.compile(r"^mock_[0-9a-f]{32}$")


def valid_txid(txid, mode="testnet") -> bool:
    """Real TN10 txids are exactly 64 lowercase hex chars; mock txids (mock mode only) are mock_ + 32 hex."""
    if not isinstance(txid, str):
        return False
    return bool(_TXID.match(txid) or (mode == "mock" and _MOCK_TXID.match(txid)))


class MockChain:
    """Same interface, realistic TN10 tx shapes. txids are prefixed mock_."""
    mode = "mock"

    def __init__(self, agent_addr, balance_kas=100.0):
        self.agent_addr = guard_address(agent_addr)
        self._bal = int(balance_kas * SOMPI)
        self.txs: dict = {}
        self._n = 0
        self.fee = 205_600

    async def pay(self, to, sompi, payload: bytes):
        guard_address(to)
        if sompi + self.fee > self._bal:
            raise ChainError("insufficient mock balance")
        self._n += 1
        txid = "mock_" + hashlib.sha256(f"{self._n}:{time.time_ns()}".encode() + payload).hexdigest()[:32]
        self._bal -= self.fee if to == self.agent_addr else sompi + self.fee
        self.txs[txid] = {"txid": txid, "outputs": [{"addr": to, "sompi": int(sompi)}], "payload": bytes(payload),
                          "accepted": True, "from": self.agent_addr}
        await asyncio.sleep(0.05)  # mimic mempool latency
        return txid

    async def anchor(self, payload: bytes):
        return await self.pay(self.agent_addr, 20_000_000, payload)

    async def get_tx(self, txid):
        return self.txs.get(txid)

    async def balance(self):
        return self._bal

    async def close(self):
        pass


class KaspaTN10:
    """Real adapter. Submit path is UNTESTED until the agent address is funded (faucet)."""
    mode = "testnet"

    def __init__(self, settings):
        self.s = settings
        self._rpc = None
        self._rest_lock = asyncio.Lock()
        self._rest_last = 0.0
        self._lock = asyncio.Lock()      # serialize sends: one tx at a time avoids UTXO double-spend
        self.http = httpx.AsyncClient(timeout=8)

    async def _client(self):
        from kaspa import Resolver, RpcClient
        if self._rpc is None or not self._rpc.is_connected:
            c = RpcClient(resolver=Resolver(), network_id="testnet-10")
            await c.connect()
            self._rpc = c
        return self._rpc

    async def _send(self, to, sompi, payload):
        from kaspa import Address, PaymentOutput, PrivateKey, create_transactions
        guard_address(to)
        async with self._lock:
            c = await self._client()
            me = self.s.agent_addr
            res = await c.get_utxos_by_addresses({"addresses": [me]})
            entries = res["entries"]
            if not entries:
                raise ChainError("agent address has no UTXOs: fund it from the TN10 faucet")
            out = create_transactions(network_id="testnet-10", entries=entries, change_address=Address(me),
                                      outputs=[PaymentOutput(Address(to), int(sompi))], payload=bytes(payload),
                                      priority_fee=0)
            pk = PrivateKey(self.s.privkey)
            txid = None
            for t in out["transactions"]:
                t.sign([pk])
                txid = await t.submit(c)
            return str(txid)

    async def pay(self, to, sompi, payload: bytes):
        return await self._send(to, sompi, payload)

    async def anchor(self, payload: bytes):
        return await self._send(self.s.agent_addr, 20_000_000, payload)

    async def get_tx(self, txid):
        """REST GET /transactions/{txid}. Field names VERIFY on first live tx (outputs[].script_public_key_address)."""
        if not valid_txid(txid, "testnet"):          # never put caller input into the URL path unvalidated
            return None
        async with self._rest_lock:                  # <= 1 REST req/s to the public host, serialized
            gap = 1.0 - (time.monotonic() - self._rest_last)
            if gap > 0:
                await asyncio.sleep(gap)
            self._rest_last = time.monotonic()
            try:
                r = await self.http.get(f"{self.s.rest}/transactions/{txid}")
            except httpx.HTTPError:
                return None
        if r.status_code != 200:
            return None
        j = r.json()
        outs = [{"addr": o.get("script_public_key_address", ""), "sompi": int(o.get("amount", 0))}
                for o in j.get("outputs", [])]
        pl = j.get("payload") or ""
        try:
            payload = bytes.fromhex(pl)
        except ValueError:
            payload = b""
        return {"txid": txid, "outputs": outs, "payload": payload, "accepted": bool(j.get("is_accepted"))}

    async def balance(self):
        try:
            r = await self.http.get(f"{self.s.rest}/addresses/{self.s.agent_addr}/balance")
            return int(r.json().get("balance", 0))
        except Exception:
            return 0

    async def split_utxos(self, n=20, each_kas=0.5):
        """Best-effort: pre-split agent wallet into n small UTXOs (AGY #4). Run once after funding."""
        from kaspa import Address, PaymentOutput, PrivateKey, create_transactions, kaspa_to_sompi
        async with self._lock:
            c = await self._client()
            me = self.s.agent_addr
            entries = (await c.get_utxos_by_addresses({"addresses": [me]}))["entries"]
            outs = [PaymentOutput(Address(me), kaspa_to_sompi(each_kas)) for _ in range(n)]
            out = create_transactions(network_id="testnet-10", entries=entries, change_address=Address(me),
                                      outputs=outs, priority_fee=0)
            pk = PrivateKey(self.s.privkey)
            ids = []
            for t in out["transactions"]:
                t.sign([pk])
                ids.append(str(await t.submit(c)))
            return ids

    async def close(self):
        await self.http.aclose()
        if self._rpc is not None:
            try:
                await self._rpc.disconnect()
            except Exception:
                pass


def make_chain(settings):
    return MockChain(settings.agent_addr) if settings.mode == "mock" else KaspaTN10(settings)


if __name__ == "__main__":  # python -m sesamek.chain split|balance
    import sys
    from .config import load_settings
    s = load_settings()
    ch = make_chain(s)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "balance"
    if cmd == "balance":
        print(s.mode, s.agent_addr, asyncio.run(ch.balance()) / SOMPI, "KAS")
    elif cmd == "split" and s.mode == "testnet":
        print(asyncio.run(ch.split_utxos(int(sys.argv[2]) if len(sys.argv) > 2 else 20)))
