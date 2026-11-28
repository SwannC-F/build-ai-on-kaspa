#!/usr/bin/env python3
"""Deploy SKC (SESAME-K Signal Credit) on Igra Galleon testnet (chain 38836). TESTNET ONLY.

  --newkey   create L2_PRIVKEY / L2_ADDRESS in .env (chmod 600), never printed
  --faucet   request 0.1 iKAS from the public Igra faucet (sign challenge, no captcha)
  --build    compile contracts/SignalCredit.sol (py-solc-x)
  --deploy   deploy and record the address in data/token.json
"""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import token_common as C


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for f in ("--newkey", "--faucet", "--build", "--deploy", "--balance"):
        p.add_argument(f, action="store_true")
    p.add_argument("--gas-price-gwei", type=float, default=None, help="override legacy gas price")
    return p.parse_args(argv)


def newkey():
    from eth_account import Account
    env = C.ROOT / ".env"
    if "L2_PRIVKEY" in C.load_env():
        print("L2 key already present, kept."); return
    a = Account.create()
    with open(env, "a") as f:
        f.write(f"\nL2_PRIVKEY={a.key.hex()}\nL2_ADDRESS={a.address}\n")
    os.chmod(env, 0o600)
    print("L2 address:", a.address)


def faucet():
    import httpx
    from eth_account.messages import encode_defunct
    a = C.acct()
    r = httpx.post(C.FAUCET + "/challenge", json={"address": a.address}, timeout=30).json()
    sig = a.sign_message(encode_defunct(text=r["challenge"])).signature.hex()
    sig = sig if sig.startswith("0x") else "0x" + sig
    d = httpx.post(C.FAUCET + "/drip", json={"address": a.address, "signature": sig,
                                             "challenge": r["challenge"]}, timeout=60)
    print(d.status_code, d.text[:300])


def gas_price(w3, override):
    return int(override * 1e9) if override else w3.eth.gas_price


def deploy(override=None):
    w3 = C.w3(); a = C.acct(); b = C.load_build()
    gp = gas_price(w3, override)
    ct = w3.eth.contract(abi=b["abi"], bytecode=b["bytecode"])
    gas = ct.constructor().estimate_gas({"from": a.address})
    bal = w3.eth.get_balance(a.address)
    need = int(gas * 1.1) * gp
    print(f"gas~{gas} price={gp/1e9:.1f} gwei cost~{need/1e18:.4f} iKAS balance={bal/1e18:.4f}")
    if bal < need:
        raise SystemExit("insufficient iKAS for deploy")
    tx = ct.constructor().build_transaction({"from": a.address, "nonce": w3.eth.get_transaction_count(a.address),
        "gas": int(gas * 1.1), "gasPrice": gp, "chainId": C.CHAIN_ID})
    h = w3.eth.send_raw_transaction(a.sign_transaction(tx).raw_transaction)
    rc = w3.eth.wait_for_transaction_receipt(h, timeout=180)
    info = {"address": rc.contractAddress, "deploy_tx": h.hex(), "chainId": C.CHAIN_ID, "deployer": a.address}
    (C.ROOT / "data").mkdir(exist_ok=True)
    (C.ROOT / "data" / "token.json").write_text(json.dumps(info, indent=1))
    print(json.dumps(info, indent=1)); print(f"{C.EXPLORER}/tx/{h.hex()}")


def main(argv=None):
    a = parse_args(argv)
    if a.newkey: newkey()
    if a.build: C.compile_contract(); print("built")
    if a.faucet: faucet()
    if a.balance:
        w = C.w3(); print(w.eth.get_balance(C.acct().address) / 1e18, "iKAS")
    if a.deploy: deploy(a.gas_price_gwei)


if __name__ == "__main__":
    main()
