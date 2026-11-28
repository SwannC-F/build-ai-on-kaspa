#!/usr/bin/env python
"""Measure a TN10 payment at a given price WITH and WITHOUT change: mass, storage mass, fee. Settles the KIP-9
threshold empirically. Dry-run by default (builds + prints, sends nothing); --submit really sends both txs.

  .venv/bin/python scripts/measure_tx.py --price 0.25            # funded testnet: real UTXOs, dry-run
  .venv/bin/python scripts/measure_tx.py --price 0.05 --offline  # synthetic UTXOs, SDK math only, no network
  .venv/bin/python scripts/measure_tx.py --sweep                 # storage-mass table over prices x input sizes

Offline/synthetic mode needs no key and no funds (uses a throwaway public dummy key, never a real one).
Real-network parts (fee estimate, UTXO fetch, --submit) are UNTESTED until the agent address is funded.
TESTNET-10 only; prints no secrets, no addresses. Run from the sesame-k directory."""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sesamek.chain import (MAX_STANDARD_MASS, ChainError, build_single_tx, est_fee, exact_input_value,  # noqa: E402
                           entry_amount, fee_rate_from_estimate, storage_mass)
from sesamek.config import SOMPI, load_settings  # noqa: E402


def synthetic_env():
    """Dummy key/address/entries so the SDK can build txs offline (value is public and worthless)."""
    from kaspa import PrivateKey, UtxoEntryReference, pay_to_address_script
    addr = PrivateKey("01" * 32).to_public_key().to_address("testnet")
    spk = pay_to_address_script(addr)

    def mk(i, amount):
        return UtxoEntryReference.from_dict({
            "address": addr.to_string(), "outpoint": {"transactionId": f"{i:064x}", "index": 0}, "amount": int(amount),
            "scriptPublicKey": spk, "blockDaaScore": 1, "isCoinbase": False, "covenantId": None})
    return addr.to_string(), mk


def row(label, info, err=None):
    if err:
        return f"  {label:<22} REFUSED: {err}"
    return (f"  {label:<22} mass={info['mass']:<6} storage_mass={info['storage_mass']:<8} fee={info['fee']:<8} "
            f"({info['fee'] / SOMPI:.6f} KAS) outputs={info['outputs']} change={info['change']}")


def measure(entries_with_change, entry_exact, me, to, price, payload, rate, st, label_prefix=""):
    res = []
    for label, ent, mode in (("exact (no change)", entry_exact, "exact"), ("with change", entries_with_change, "change")):
        try:
            t, info = build_single_tx([ent], me, to, price, payload, rate, max_fee=st["max_fee"],
                                      min_change=0 if mode == "change" else st["min_change"], mode=mode)
            info["over_limit"] = info["storage_mass"] > MAX_STANDARD_MASS or info["mass"] > MAX_STANDARD_MASS
            res.append((label, t, info, None))
        except ChainError as ex:
            res.append((label, None, None, str(ex)))
    return res


def sweep(rate, payload_len):
    print(f"storage mass (limit {MAX_STANDARD_MASS}) for pay P from input I with change; '-' = 1-in/1-out exact")
    inputs = [0.3, 0.5, 1, 2, 5, 20, 100]
    print("  price   exact   " + "  ".join(f"in={i:<6}" for i in inputs))
    for p in (0.01, 0.05, 0.1, 0.2, 0.25, 0.3, 0.5, 1.0):
        ps = int(p * SOMPI)
        ex = storage_mass([exact_input_value(ps, payload_len, rate)], [ps])
        cells = []
        for i in inputs:
            ch = int(i * SOMPI) - ps - est_fee(payload_len, rate)
            if ch <= 0:
                cells.append("   n/a   ")
                continue
            sm = storage_mass([int(i * SOMPI)], [ps, ch])
            cells.append(f"{sm:>8}{'*' if sm > MAX_STANDARD_MASS else ' '}")
        print(f"  {p:<6}  {ex:<6}  " + " ".join(cells))
    print("  (* = over the standard limit: rejected)")


async def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--price", type=float, default=0.25, help="payment in KAS")
    ap.add_argument("--payload-bytes", type=int, default=36)
    ap.add_argument("--offline", action="store_true", help="synthetic UTXOs, no network")
    ap.add_argument("--input-kas", type=float, default=5.0, help="size of the 'with change' input (offline)")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--submit", action="store_true", help="REALLY send both txs on TN10 (needs funds)")
    a = ap.parse_args()
    s = load_settings()
    floor = s.fee_floor
    payload = b"x" * a.payload_bytes
    price = int(round(a.price * SOMPI))
    if a.sweep:
        return sweep(floor, a.payload_bytes)
    st = {"max_fee": s.max_fee_sompi, "min_change": s.min_change_sompi}
    live = s.mode == "testnet" and not a.offline
    if live:
        from sesamek.chain import KaspaTN10
        ch = KaspaTN10(s)
        c = await ch._client()
        rate = await ch.fee_rate(c)
        entries = (await c.get_utxos_by_addresses({"addresses": [s.agent_addr]}))["entries"]
        if not entries:
            print("agent address has no UTXOs: fund it from the TN10 faucet, or use --offline")
            return 1
        need = price + est_fee(a.payload_bytes, rate)
        exact = min((e for e in entries if need <= entry_amount(e) <= need + s.exact_slack_sompi),
                    key=entry_amount, default=None)
        big = max(entries, key=entry_amount)
        me, to = s.agent_addr, s.server_addr
        print(f"LIVE dry-run={not a.submit} rate={rate} sompi/gram (source={ch.last_fee_source}) utxos={len(entries)}")
    else:
        me, mk = synthetic_env()
        to = me
        rate = floor
        exact = mk(1, exact_input_value(price, a.payload_bytes, rate, 1.0))
        big = mk(2, int(a.input_kas * SOMPI))
        print(f"OFFLINE synthetic UTXOs, rate={rate} sompi/gram (floor), nothing is sent")
    print(f"price {a.price} KAS, payload {a.payload_bytes} B, limit {MAX_STANDARD_MASS}")
    if exact is None:
        print("  no exact-size UTXO available (run: python -m sesamek.chain split); measuring change case only")
    results = measure(big, exact, me, to, price, payload, rate, st) if exact is not None else \
        [r for r in measure(big, big, me, to, price, payload, rate, st) if r[0] == "with change"]
    for label, t, info, err in results:
        print(row(label, info, err))
        if info and info["over_limit"]:
            print("      ^ over the standard mass limit: the node would reject this")
    if live and a.submit:
        from kaspa import PrivateKey
        pk = PrivateKey(s.privkey)
        for label, t, info, err in results:
            if t is None:
                continue
            t.sign([pk])
            print(f"  submitted {label}: {await t.submit(c)}")          # UNTESTED until funded
    elif a.submit:
        print("--submit ignored: not in live testnet mode")
    sweep(rate, a.payload_bytes) if a.offline else None
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
