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

# ---------- provenance: Kaspa L1 <-> Igra L2 cross-anchor ----------
MAGIC = b"SKC1"
SOLC_FULL = "v0.8.20+commit.a1b79de6"
API_L1 = "https://api-tn10.kaspa.org"
PITCH = ROOT / "pitch" / "txids-tn10.txt"


def keccak(b: bytes) -> bytes:
    from eth_utils import keccak as k
    return k(b)


def provenance_payload(chain_id: int, address: str, code_hash: bytes) -> bytes:
    """'SKC1' + chain id (2 bytes BE) + contract address (20) + keccak(runtime bytecode) (32) = 58 bytes."""
    a = bytes.fromhex(address[2:] if address.startswith("0x") else address)
    if len(a) != 20 or len(code_hash) != 32 or not 0 < chain_id < 65536:
        raise ValueError("bad provenance fields")
    return MAGIC + chain_id.to_bytes(2, "big") + a + code_hash


def decode_provenance(payload: bytes) -> dict:
    if len(payload) != 58 or payload[:4] != MAGIC:
        raise ValueError("not an SKC1 payload")
    return {"chain_id": int.from_bytes(payload[4:6], "big"), "address": "0x" + payload[6:26].hex(),
            "code_hash": payload[26:].hex()}


def runtime_hash(w3, address: str) -> bytes:
    return keccak(bytes(w3.eth.get_code(address)))


def verify_request(address: str):
    """-> (url, data, files) for Blockscout POST .../verification/via/standard-input (flattened single source)."""
    src = SRC.read_text()
    std = {"language": "Solidity", "sources": {SRC.name: {"content": src}},
           "settings": {"optimizer": {"enabled": True, "runs": 200},
                        "outputSelection": {"*": {"*": ["abi", "evm.bytecode", "evm.deployedBytecode"]}}}}
    url = f"{EXPLORER}/api/v2/smart-contracts/{address}/verification/via/standard-input"
    data = {"compiler_version": SOLC_FULL, "license_type": "mit", "autodetect_constructor_args": "true"}
    files = {"files[0]": ("input.json", json.dumps(std), "application/json")}
    return url, data, files
