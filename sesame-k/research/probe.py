"""Kaspa testnet-10 probe. Run: .venv/bin/python research/probe.py  (never prints privkey)"""
import asyncio, os, sys
from pathlib import Path
from kaspa import (PrivateKey, Resolver, RpcClient, NetworkType, PaymentOutput, Address,
                   create_transactions, sompi_to_kaspa)

ENV = Path(__file__).resolve().parent.parent / ".env"
NET = "testnet-10"

def load_env():
    d = {}
    if ENV.exists():
        for l in ENV.read_text().splitlines():
            if "=" in l:
                k, v = l.split("=", 1); d[k] = v
    return d

def ensure_key():
    d = load_env()
    if "KASPA_PRIVKEY" not in d:
        pk = PrivateKey.random() if hasattr(PrivateKey, "random") else None
        if pk is None:
            from kaspa import Keypair
            kp = Keypair.random(); pk = PrivateKey(kp.private_key)
        addr = pk.to_address("testnet").to_string()
        fd = os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(f"KASPA_PRIVKEY={pk.to_string()}\nKASPA_ADDRESS={addr}\nKASPA_NETWORK={NET}\n")
        d = load_env()
    return d

async def connect():
    c = RpcClient(resolver=Resolver(), network_id=NET)
    await c.connect()
    return c

async def main():
    d = ensure_key(); addr = d["KASPA_ADDRESS"]
    print("address:", addr)
    c = await connect()
    print("connected:", c.is_connected, "url:", c.url)
    print("server_info:", await c.get_server_info())
    dag = await c.get_block_dag_info()
    print("dag:", {k: dag[k] for k in ("network","blockCount","virtualDaaScore") if k in dag})
    bal = await c.get_balance_by_address({"address": addr})
    print("balance_sompi:", bal)
    utxos = await c.get_utxos_by_addresses({"addresses": [addr]})
    print("utxos:", len(utxos["entries"]))
    await c.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
