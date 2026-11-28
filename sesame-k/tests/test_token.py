"""SKC token: offline tests (no network, no secrets)."""
import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import token_common as C  # noqa: E402
import token_deploy as D  # noqa: E402
import token_demo as T  # noqa: E402


def test_build_abi_and_bytecode():
    c = C.compile_contract()
    names = {x.get("name") for x in c["abi"]}
    assert {"mint", "transfer", "approve", "transferFrom", "buySignal", "totalSupply", "balanceOf"} <= names
    assert len(c["bin"]) > 1000 and int(c["bin"], 16) > 0


def test_chain_is_galleon_testnet_only():
    assert C.CHAIN_ID == 38836 and "galleon-testnet" in C.RPC and "galleon-testnet" in C.EXPLORER


def test_arg_parsing():
    a = D.parse_args(["--build", "--deploy", "--gas-price-gwei", "2000"])
    assert a.build and a.deploy and not a.faucet and a.gas_price_gwei == 2000
    b = T.parse_args(["--status"])
    assert b.status and not b.run and b.amount == 10.0


def test_no_secrets_in_sources():
    for p in [ROOT / "scripts" / n for n in ("token_common.py", "token_deploy.py", "token_demo.py")] + [ROOT / "docs" / "TOKEN.md"]:
        t = p.read_text()
        assert not re.search(r"0x[0-9a-fA-F]{64}", t), p
        assert "KASPA_PRIVKEY" not in t and "SERVER_PRIVKEY" not in t, p


def test_env_loader_only_l2_keys(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("KASPA_PRIVKEY=x\nL2_ADDRESS=0xabc\n")
    monkeypatch.setattr(C, "ROOT", tmp_path)
    assert C.load_env() == {"L2_ADDRESS": "0xabc"}
