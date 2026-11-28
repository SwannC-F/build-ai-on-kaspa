"""/api/state and /api/wallet never block on a slow chain: stale-while-revalidate, single-flight."""
import asyncio
import time

from conftest import make
from sesamek.app import SWCache


class SlowChain:
    mode = "mock"

    def __init__(self, delay=5.0):
        self.delay, self.nbal, self.nutxo = delay, 0, 0

    async def balance(self):
        self.nbal += 1
        await asyncio.sleep(self.delay)
        return 123 * 10**8

    async def utxo_list(self, limit=50):
        self.nutxo += 1
        await asyncio.sleep(self.delay)
        return [{"txid": "a" * 64, "index": 0, "amount_kas": 5.0}]

    async def close(self):
        pass


def test_state_fast_with_slow_chain(run):
    async def go():
        sk, c = make()
        sk.chain = SlowChain(5.0)
        t = time.monotonic()
        r = await c.get("/api/state")
        dt = time.monotonic() - t
        assert r.status_code == 200 and dt < 0.5, dt
        j = r.json()
        assert j["balance_kas"] is None and j["stale"] is True
        t = time.monotonic()
        for _ in range(5):
            await c.get("/api/state")
        assert time.monotonic() - t < 0.5
        assert sk.chain.nbal == 1                      # single-flight: one refresh despite 6 polls
        sk.bal_cache.task.cancel()
    run(go())


def test_state_serves_cached_balance(run):
    async def go():
        sk, c = make()
        sk.chain = SlowChain(0.0)
        await c.get("/api/state")                      # cold: refresh runs
        await asyncio.sleep(0.05)
        j = (await c.get("/api/state")).json()
        assert j["balance_kas"] == 123 and j["stale"] is False
    run(go())


def test_cache_single_flight(run):
    async def go():
        n = 0

        async def fn():
            nonlocal n
            n += 1
            await asyncio.sleep(0.2)
            return n
        c = SWCache(fn, ttl=10)
        await asyncio.gather(*[c.peek() for _ in range(20)])
        await asyncio.sleep(0.3)
        assert n == 1 and c.value == 1
        assert (await c.peek()) == (1, False)          # fresh: no new refresh
        assert n == 1
    run(go())


def test_cache_keeps_last_good_on_error(run):
    async def go():
        ok = [True]

        async def fn():
            if not ok[0]:
                raise RuntimeError("down")
            return 7
        c = SWCache(fn, ttl=0.01)
        await c.peek(wait=1)
        ok[0] = False
        await asyncio.sleep(0.02)
        await c.peek()
        await asyncio.sleep(0.05)
        assert c.value == 7
    run(go())


def test_wallet_serves_cache_while_refreshing(run):
    async def go():
        sk, c = make()
        sk.chain = SlowChain(0.0)
        await c.get("/api/wallet")
        await asyncio.sleep(0.05)
        sk.chain.delay = 5.0
        sk.bal_cache.ts -= 100                         # expire: refresh now runs slowly in the background
        sk.utxo_cache.ts -= 100
        t = time.monotonic()
        j = (await c.get("/api/wallet")).json()
        assert time.monotonic() - t < 0.5
        assert j["balance_kas"] == 123 and j["utxo_count"] == 1 and j["stale"] is True
        sk.bal_cache.task.cancel()
        sk.utxo_cache.task.cancel()
    run(go())
