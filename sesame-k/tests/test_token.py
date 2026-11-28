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


def test_abi_has_provenance_fields():
    names = {x.get("name") for x in C.compile_contract()["abi"]}
    assert {"project", "repo", "kaspaAnchorTx", "setKaspaAnchor", "transferOwnership", "owner"} <= names
    src = C.SRC.read_text()
    assert "SwannC-F/build-ai-on-kaspa" in src and "GDG EPITA" in src


def test_provenance_payload_roundtrip():
    addr = "0xf16B4064f8B7Dbfa6461C75cceB625a02839CB7b"
    h = C.keccak(b"runtime")
    p = C.provenance_payload(C.CHAIN_ID, addr, h)
    assert len(p) == 58 and p[:4] == b"SKC1" and p[4:6] == (38836).to_bytes(2, "big")
    d = C.decode_provenance(p)
    assert d == {"chain_id": 38836, "address": addr.lower(), "code_hash": h.hex()}


def test_provenance_rejects_garbage():
    import pytest
    with pytest.raises(ValueError):
        C.decode_provenance(b"SK1" + b"\0" * 55)
    with pytest.raises(ValueError):
        C.provenance_payload(38836, "0x" + "11" * 19, b"\0" * 32)


def test_verify_request_build():
    import json
    addr = "0x" + "ab" * 20
    url, data, files = C.verify_request(addr)
    assert url == f"{C.EXPLORER}/api/v2/smart-contracts/{addr}/verification/via/standard-input"
    assert data["compiler_version"].startswith("v0.8.20+commit.")
    std = json.loads(files["files[0]"][1])
    assert std["language"] == "Solidity" and std["settings"]["optimizer"] == {"enabled": True, "runs": 200}
    assert std["sources"]["SignalCredit.sol"]["content"] == C.SRC.read_text()


def test_new_flags():
    assert D.parse_args(["--verify"]).verify and T.parse_args(["--provenance"]).provenance
