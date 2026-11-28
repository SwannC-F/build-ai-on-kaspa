"""Pays the /joke endpoint of examples/hello_paywall.py: 402 -> pay -> 200.
Usage: python examples/hello_client.py [base_url]   (mock: the provider serves the mock wallet)
       KASPA402_CLIENT=testnet python examples/hello_client.py URL   (real TN10 wallet from .env, spends test KAS)"""
import asyncio
import os
import sys

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kaspa402 import Kaspa402Client, decode_settlement  # noqa: E402


async def main(base="http://127.0.0.1:8403"):
    url = base.rstrip("/") + "/joke"
    r = httpx.get(url)
    print(f"1. GET /joke without payment -> {r.status_code}")
    acc = r.json()["accepts"][0]
    print(f"   pay {acc['amountKAS']} KAS to {acc['payTo'][:24]}... payload(request_id)={acc['extra']['request_id']}")
    print("   headers:", [h for h in r.headers if h.startswith("payment-required")])
    client = (Kaspa402Client.from_env() if os.environ.get("KASPA402_CLIENT") == "testnet"
              else Kaspa402Client.mock(base))
    async with client as c:
        r = await c.get(url)
        p = c.payments[-1]
    print(f"2. paid {p['sompi'] / 1e8:g} KAS, txid {p['txid']} (pay {p['pay_ms']} ms, unlock {p['unlock_ms']} ms, tries {p['tries']})")
    print(f"3. retry with X-PAYMENT -> {r.status_code} {r.json()}")
    print("   PAYMENT-RESPONSE:", decode_settlement(r)["success"])


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:2]))
