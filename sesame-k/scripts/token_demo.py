#!/usr/bin/env python3
"""SKC demo on Igra Galleon testnet: mint to the agent, transfer, buy a signal (burn). TESTNET ONLY.

  --status   read-only: supply + agent balance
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
    p.add_argument("--amount", type=float, default=10.0, help="SKC to mint")
    return p.parse_args(argv)


def contract(w3):
    info = json.loads((C.ROOT / "data" / "token.json").read_text())
    return w3.eth.contract(address=info["address"], abi=C.load_build()["abi"]), info


def send(w3, a, fn):
    tx = fn.build_transaction({"from": a.address, "nonce": w3.eth.get_transaction_count(a.address),
                               "gasPrice": w3.eth.gas_price, "chainId": C.CHAIN_ID})
    tx["gas"] = int(w3.eth.estimate_gas(tx) * 1.2)
    h = w3.eth.send_raw_transaction(a.sign_transaction(tx).raw_transaction)
    rc = w3.eth.wait_for_transaction_receipt(h, timeout=180)
    assert rc.status == 1, "tx reverted"
    return h.hex()


def status():
    w3 = C.w3(); c, info = contract(w3); a = C.acct()
    return {"address": info["address"], "totalSupply": c.functions.totalSupply().call() / 1e18,
            "agentBalance": c.functions.balanceOf(a.address).call() / 1e18}


def run(amount):
    w3 = C.w3(); c, info = contract(w3); a = C.acct()
    wei = int(amount * 1e18); lines = ["# --- L2 token: SKC on Igra Galleon testnet (chain 38836) ---",
        f"contract {info['address']}  {C.EXPLORER}/address/{info['address']}",
        f"deploy {info['deploy_tx']}  {C.EXPLORER}/tx/{info['deploy_tx']}"]
    for label, fn in [("mint", c.functions.mint(a.address, wei)),
                      ("transfer 1 SKC", c.functions.transfer(SERVER_SINK, int(1e18))),
                      ("buySignal brief (burn 1 SKC)", c.functions.buySignal(w3.keccak(text="brief"), int(1e18)))]:
        h = send(w3, a, fn); lines.append(f"{label} {h}  {C.EXPLORER}/tx/{h}"); print(lines[-1])
    with open(C.ROOT / "pitch" / "txids-tn10.txt", "a") as f:
        f.write("\n" + "\n".join(lines) + "\n")
    print(status())


def main(argv=None):
    a = parse_args(argv)
    if a.status: print(status())
    if a.run: run(a.amount)


if __name__ == "__main__":
    main()
