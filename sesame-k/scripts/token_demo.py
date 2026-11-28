#!/usr/bin/env python3
"""SKC demo on Igra Galleon testnet: mint to the agent, transfer, buy a signal (burn). TESTNET ONLY.

  --status   read-only: supply + agent balance
  --provenance  check L1 payload <-> L2 contract both ways, prints OURS: VERIFIED
  --run      mint 10 SKC to the agent, transfer 1 SKC, burn 1 SKC for signal 'brief';
             txids appended to pitch/txids-tn10.txt (section "L2 token")
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import token_common as C

SERVER_SINK = "0x000000000000000000000000000000000000dEaD"  # public sink, no key


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--status", action="store_true")
    p.add_argument("--run", action="store_true")
    p.add_argument("--provenance", action="store_true")
    p.add_argument("--amount", type=float, default=10.0, help="SKC to mint")
    return p.parse_args(argv)


def contract(w3):
    info = json.loads((C.ROOT / "data" / "token.json").read_text())
    return w3.eth.contract(address=info["address"], abi=C.load_build()["abi"]), info


def send(w3, a, fn, timeout=120, est_retries=5, sleep=3):
    """Sign+send one tx, WAIT for its receipt (status must be 1) before returning the hash.
    estimate_gas is retried: the RPC may still serve the pre-block state right after a receipt."""
    import time
    nonce = w3.eth.get_transaction_count(a.address, "pending")
    tx = fn.build_transaction({"from": a.address, "nonce": nonce, "gasPrice": w3.eth.gas_price,
                               "chainId": C.CHAIN_ID, "gas": 1_000_000})
    for i in range(est_retries):
        try:
            tx["gas"] = int(w3.eth.estimate_gas({k: v for k, v in tx.items()}) * 1.2)
            break
        except Exception:
            if i == est_retries - 1:
                raise
            time.sleep(sleep)
    h = w3.eth.send_raw_transaction(a.sign_transaction(tx).raw_transaction)
    rc = w3.eth.wait_for_transaction_receipt(h, timeout=timeout)
    if rc.status != 1:
        raise RuntimeError(f"tx reverted: {h.hex()}")
    return h.hex()


def status():
    w3 = C.w3(); c, info = contract(w3); a = C.acct()
    return {"address": info["address"], "totalSupply": c.functions.totalSupply().call() / 1e18,
            "agentBalance": c.functions.balanceOf(a.address).call() / 1e18}


def steps(w3, c, a, amount, to=SERVER_SINK):
    wei = int(amount * 1e18)
    return [("mint", c.functions.mint(a.address, wei)),
            (f"transfer 1 SKC to {to}", c.functions.transfer(to, int(1e18))),
            ("buySignal brief (burn 1 SKC)", c.functions.buySignal(w3.keccak(text="brief"), int(1e18)))]


def provenance():
    import httpx
    w3 = C.w3(); c, info = contract(w3)
    addr = info["address"]
    txid = c.functions.kaspaAnchorTx().call().hex()
    code_hash = C.runtime_hash(w3, addr).hex()
    r = httpx.get(f"{C.API_L1}/transactions/{txid}", timeout=30).json()
    p = C.decode_provenance(bytes.fromhex(r["payload"]))
    checks = {"L1 payload chain id": p["chain_id"] == C.CHAIN_ID,
              "L1 payload -> our contract": p["address"].lower() == addr.lower(),
              "L1 payload -> runtime code hash": p["code_hash"] == code_hash,
              "L1 tx accepted": bool(r.get("is_accepted")),
              "L2 kaspaAnchorTx -> that L1 tx": txid != "00" * 32,
              "owner is our L2 key": c.functions.owner().call().lower() == C.acct().address.lower()}
    for k, v in checks.items():
        print(("ok   " if v else "FAIL ") + k)
    print("OURS: VERIFIED" if all(checks.values()) else "OURS: NOT VERIFIED")
    return all(checks.values())


def run(amount):
    w3 = C.w3(); c, info = contract(w3); a = C.acct()
    wei = int(amount * 1e18); lines = ["# --- L2 token: SKC on Igra Galleon testnet (chain 38836) ---",
        f"contract {info['address']}  {C.EXPLORER}/address/{info['address']}",
        f"deploy {info['deploy_tx']}  {C.EXPLORER}/tx/{info['deploy_tx']}"]
    for label, fn in steps(w3, c, a, amount):
        h = send(w3, a, fn); lines.append(f"{label} {h}  {C.EXPLORER}/tx/{h}"); print(lines[-1])
    with open(C.ROOT / "pitch" / "txids-tn10.txt", "a") as f:
        f.write("\n" + "\n".join(lines) + "\n")
    print(status())


def main(argv=None):
    a = parse_args(argv)
    if a.status: print(status())
    if a.run: run(a.amount)
    if a.provenance: raise SystemExit(0 if provenance() else 1)


if __name__ == "__main__":
    main()
