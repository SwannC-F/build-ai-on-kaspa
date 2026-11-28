"""Buys one file from examples/vault_paywall.py and checks it is exactly what the catalogue announced.
Usage: python examples/vault_client.py [base_url]   (mock: the provider serves the mock wallet)
       KASPA402_CLIENT=testnet python examples/vault_client.py URL   (real TN10 wallet from .env, spends test KAS)"""
import asyncio
import hashlib
import os
import sys
import time

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kaspa402 import Kaspa402Client  # noqa: E402


async def main(base="http://127.0.0.1:8404"):
    base = base.rstrip("/")
    item = httpx.get(base + "/vault").json()[0]
    sha = item["sha256"]
    print(f"1. catalogue: {sha[:16]}... {item['bytes']} bytes, {item['price_kas']} KAS")
    print(f"2. GET without payment -> {httpx.get(f'{base}/vault/{sha}').status_code}")
    client = (Kaspa402Client.from_env() if os.environ.get("KASPA402_CLIENT") == "testnet"
              else Kaspa402Client.mock(base))
    t0 = time.time()
    async with client as c:
        r = await c.get(f"{base}/vault/{sha}")
        p = c.payments[-1]
    print(f"3. paid -> {r.status_code}, txid {p['txid']} (pay {p['pay_ms']} ms, unlock {p['unlock_ms']} ms, "
          f"total {time.time() - t0:.1f} s)")
    ok = hashlib.sha256(r.content).hexdigest() == sha
    print(f"4. delivered file matches the catalogue hash: {ok}")
    return ok


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main(*sys.argv[1:2])) else 1)
