"""Shared helpers for the SKC token on Igra Galleon testnet (chain 38836). TESTNET ONLY."""
import json, os, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
RPC = os.environ.get("L2_RPC", "https://galleon-testnet.igralabs.com:8545")
CHAIN_ID = 38836
EXPLORER = "https://explorer.galleon-testnet.igralabs.com"
FAUCET = "https://faucet.igralabs.com/api/testnet"
SOLC = "0.8.20"
BUILD = ROOT / "contracts" / "build" / "SignalCredit.json"
SRC = ROOT / "contracts" / "SignalCredit.sol"

def load_env():
    """Read L2_* keys from .env without exporting anything else."""
    out = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip().startswith("L2_"):
                out[k.strip()] = v.strip()
    return out

def compile_contract():
    import solcx
    solcx.install_solc(SOLC)
    out = solcx.compile_files([str(SRC)], output_values=["abi", "bin"], solc_version=SOLC,
                              optimize=True, optimize_runs=200)
    _, c = next(iter(out.items()))
    BUILD.parent.mkdir(exist_ok=True)
    BUILD.write_text(json.dumps({"abi": c["abi"], "bytecode": c["bin"]}))
    return c

def load_build():
    if not BUILD.exists():
        compile_contract()
    return json.loads(BUILD.read_text())

def w3():
    from web3 import Web3
    return Web3(Web3.HTTPProvider(RPC, request_kwargs={"timeout": 30}))

def acct():
    from eth_account import Account
    k = load_env().get("L2_PRIVKEY")
    if not k:
        raise SystemExit("L2_PRIVKEY missing in .env (run scripts/token_deploy.py --newkey)")
    return Account.from_key(k)
