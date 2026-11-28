#!/usr/bin/env python3
"""Deploy SKC (SESAME-K Signal Credit) on Igra Galleon testnet (chain 38836). TESTNET ONLY.

  --newkey   create L2_PRIVKEY / L2_ADDRESS in .env (chmod 600), never printed
  --faucet   request 0.1 iKAS from the public Igra faucet (sign challenge, no captcha)
  --build    compile contracts/SignalCredit.sol (py-solc-x)
  --deploy   full chain: deploy -> mint -> transfer -> buySignal -> L1 anchor (testnet-10) -> setKaspaAnchor
             -> explorer source verification -> append all txids to pitch/txids-tn10.txt
  --verify   (re)submit flattened source to Igra's Blockscout (standard-input, solc 0.8.20)
  --balance  print L2 iKAS balance
"""
import argparse, asyncio, json, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import token_common as C


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for f in ("--newkey", "--faucet", "--build", "--deploy", "--balance", "--verify"):
        p.add_argument(f, action="store_true")
    p.add_argument("--resume", metavar="CONTRACT", default=None,
                   help="continue on an existing contract: skip deploy, skip mint if the owner already holds SKC")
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
    return info


def anchor_l1(w3, info):
    """ONE Kaspa testnet-10 tx from the agent wallet: SKC1 + chain + contract + runtime code hash."""
    from sesamek.config import load_settings
    from sesamek.chain import make_chain
    s = load_settings()
    if s.mode == "mock":
        raise SystemExit("Kaspa mode is mock: set the real TN10 config before --deploy")
    payload = C.provenance_payload(C.CHAIN_ID, info["address"], C.runtime_hash(w3, info["address"]))
    async def go():
        ch = make_chain(s)
        try:
            return await ch.anchor(payload, 50_000_000)  # 0.5 KAS output: KIP-9 storage-mass safe
        finally:
            await ch.close()
    return asyncio.run(go())


def verify(address=None, retries=4):
    import httpx
    address = address or json.loads((C.ROOT / "data" / "token.json").read_text())["address"]
    url, data, files = C.verify_request(address)
    for i in range(retries):
        r = httpx.post(url, data=data, files=files, timeout=60)
        print("verify", r.status_code, r.text[:200])
        if r.status_code < 300:
            return True
        time.sleep(10 * (i + 1))
    return False


def already_minted(c, owner):
    return c.functions.balanceOf(owner).call() > 0 or c.functions.totalSupply().call() > 0


def full_run(override=None, resume=None):
    sys.path.insert(0, str(C.ROOT))
    sys.path.insert(0, os.path.dirname(__file__))
    import token_demo as T
    w3 = C.w3(); a = C.acct()
    if resume:
        tj = C.ROOT / "data" / "token.json"
        info = json.loads(tj.read_text()) if tj.exists() else {}
        if info.get("address", "").lower() != resume.lower():
            info = {"address": resume, "deploy_tx": info.get("deploy_tx", "?"), "chainId": C.CHAIN_ID, "deployer": a.address}
        if len(w3.eth.get_code(resume)) == 0:
            raise SystemExit("no contract code at --resume address")
    else:
        info = deploy(override)
    c = w3.eth.contract(address=info["address"], abi=C.load_build()["abi"])
    lines = ["# --- L2 token: SKC on Igra Galleon testnet (chain 38836) ---" + (" (resumed)" if resume else ""),
             f"contract {info['address']}  {C.EXPLORER}/address/{info['address']}",
             f"deploy {info['deploy_tx']}  {C.EXPLORER}/tx/{info['deploy_tx']}"]
    from eth_account import Account
    to = Account.create().address   # throwaway recipient, key discarded, never stored or printed
    for label, fn in T.steps(w3, c, a, 10.0, to):
        if resume and label == "mint" and already_minted(c, a.address):
            print("mint skipped (owner already holds SKC)"); continue
        h = T.send(w3, a, fn); lines.append(f"{label} {h}  {C.EXPLORER}/tx/{h}"); print(lines[-1])
    anchored = c.functions.kaspaAnchorTx().call().hex()
    if resume and anchored != "00" * 32:
        txid = anchored; print("L1 anchor already set:", txid)
    else:
        txid = anchor_l1(w3, info)
        lines.append(f"L1 anchor SKC1 (payload = chain+contract+code hash)  {txid}  https://explorer-tn10.kaspa.org/txs/{txid}")
        print(lines[-1])
        h = T.send(w3, a, c.functions.setKaspaAnchor(bytes.fromhex(txid)))
        lines.append(f"setKaspaAnchor {h}  {C.EXPLORER}/tx/{h}"); print(lines[-1])
    ok = verify(info["address"])
    lines.append(f"explorer source verification: {'submitted' if ok else 'FAILED, rerun --verify'}")
    with open(C.PITCH, "a") as f:
        f.write("\n" + "\n".join(lines) + "\n")
    print("done; check: python scripts/token_demo.py --provenance")


def main(argv=None):
    a = parse_args(argv)
    if a.newkey: newkey()
    if a.build: C.compile_contract(); print("built")
    if a.faucet: faucet()
    if a.balance:
        w = C.w3(); print(w.eth.get_balance(C.acct().address) / 1e18, "iKAS")
    if a.deploy or a.resume: full_run(a.gas_price_gwei, a.resume)
    elif a.verify: verify()


if __name__ == "__main__":
    main()
