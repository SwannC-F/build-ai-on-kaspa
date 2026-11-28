"""kaspa-x402 NATIVE live demo (TN10): 402 -> client signs tx locally (no broadcast) -> PAYMENT-SIGNATURE -> 200 + PAYMENT-RESPONSE.
Usage: BASE=http://127.0.0.1:8412 .venv/bin/python scripts/x402_native_demo.py [orderbook]
The agent key comes from .env (never printed). The SERVER broadcasts the tx."""
import asyncio
import base64
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import httpx  # noqa: E402

from kaspa402 import x402_compat as xc  # noqa: E402
from sesamek import x402_native as xn  # noqa: E402
from sesamek.config import load_settings  # noqa: E402

os.environ["KASPA_MODE"] = "testnet"          # agent key + address from .env (never printed)
BASE = os.environ.get("BASE", "http://127.0.0.1:8412")
EXPLORER = "https://explorer-tn10.kaspa.org/txs/"


async def main(name="orderbook"):
    from kaspa import Resolver, RpcClient
    s = load_settings()
    path = f"/signal/{name}"
    async with httpx.AsyncClient(base_url=BASE, timeout=30) as h:
        r = await h.get(path)
        print(f"1) GET {path} -> {r.status_code}")
        v2 = r.headers["payment-required-v2"]
        req = xc.select_kaspa_exact(xc.decode_payment_required(v2))
        print(f"   PAYMENT-REQUIRED(v2): amount={req['amount']} sompi payTo={req['payTo'][:22]}... network={req['network']} "
              f"timeout={req['maxTimeoutSeconds']}s rid={req['extra']['sesamek']['request_id']}")
        c = RpcClient(resolver=Resolver(), network_id="testnet-10")
        await c.connect()
        try:
            entries = (await c.get_utxos_by_addresses({"addresses": [s.agent_addr]}))["entries"]
        finally:
            await c.disconnect()
        sig, info = xn.build_payment_signature(challenge_b64=v2, resource_path=path, query="", entries=entries,
                                               privkey_hex=s.privkey, payer=s.agent_addr)
        print(f"2) signed locally (not broadcast): txid={info['txid']} mode={info['mode']} fee={info['fee']} change={info['change']}")
        pl = info["payload"]["payload"]
        print(f"   PAYMENT-SIGNATURE: {len(sig)} B base64; type={pl['type']} profile={pl['profile']} outIdx={pl['paymentOutputIndex']} "
              f"requestHash={pl['requestHash'][:16]}... auth.sig={pl['authorization']['signature'][:16]}... payload(tx)=empty")
        r2 = await h.get(path, headers={"PAYMENT-SIGNATURE": sig})
        print(f"3) GET {path} + PAYMENT-SIGNATURE -> {r2.status_code}")
        if r2.status_code != 200:
            print("   ", r2.text[:300])
            return 1
        resp = json.loads(base64.b64decode(r2.headers["payment-response"]))
        print("   PAYMENT-RESPONSE:", json.dumps(resp, separators=(",", ":")))
        print("   body.paid:", json.dumps(r2.json().get("paid")))
        print(f"   txid={resp['transaction']}\n   explorer={EXPLORER}{resp['transaction']}")
        r3 = await h.get(path, headers={"PAYMENT-SIGNATURE": sig})
        print(f"4) replay of the same PAYMENT-SIGNATURE -> {r3.status_code} error={r3.json().get('error')}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(*sys.argv[1:2])))
