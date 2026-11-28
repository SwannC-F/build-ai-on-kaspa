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


# ---------- receipt wait + resume (fake w3, no network) ----------
class _Fn:
    def build_transaction(self, d):
        return dict(d)


class _Acct:
    address = "0x" + "11" * 20

    def sign_transaction(self, tx):
        class S:
            raw_transaction = b"raw"
        return S()


class _Eth:
    def __init__(self, status=1, est_fail=2):
        self.status, self.est_fail, self.calls = status, est_fail, []
        self.gas_price = 1

    def get_transaction_count(self, addr, block=None):
        return 7

    def estimate_gas(self, tx):
        self.calls.append("estimate")
        if self.est_fail > 0:
            self.est_fail -= 1
            raise RuntimeError("execution reverted: balance")
        return 100

    def send_raw_transaction(self, raw):
        self.calls.append("send")
        class H(bytes):
            def hex(self):
                return "ab" * 32
        return H(b"x")

    def wait_for_transaction_receipt(self, h, timeout):
        self.calls.append(f"wait{timeout}")
        class R:
            pass
        r = R(); r.status = self.status
        return r


class _W3:
    def __init__(self, **kw):
        self.eth = _Eth(**kw)


def test_send_waits_for_receipt_and_retries_estimate():
    w = _W3(est_fail=2)
    assert T.send(w, _Acct(), _Fn(), sleep=0) == "ab" * 32
    assert w.eth.calls == ["estimate"] * 3 + ["send", "wait120"]


def test_send_raises_on_reverted_receipt():
    import pytest
    with pytest.raises(RuntimeError):
        T.send(_W3(status=0, est_fail=0), _Acct(), _Fn(), sleep=0)


def test_resume_arg_and_already_minted():
    assert D.parse_args(["--resume", "0xabc"]).resume == "0xabc"
    class Call:
        def __init__(self, v): self.v = v
        def call(self): return self.v
    class F:
        def __init__(self, bal, sup): self.b, self.s = bal, sup
        def balanceOf(self, o): return Call(self.b)
        def totalSupply(self): return Call(self.s)
    class Ct:
        def __init__(self, *a): self.functions = F(*a)
    assert D.already_minted(Ct(5, 5), "0x1") and not D.already_minted(Ct(0, 0), "0x1")
