"""Local explorer: offline (mock fixtures), validation, payload decoding, proofs parsing, static checks."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from sesamek import explorer as ex
from tests.conftest import make

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def get(run, path):
    sk, c = make()
    return run(c.get(path))


def test_router_included_and_endpoints(run):
    sk, c = make()
    paths = set(c._transport.app.openapi()["paths"])
    assert {"/api/explorer/tx/{txid}", "/api/explorer/address/{addr}", "/api/explorer/proofs", "/api/explorer/dag"} <= paths


@pytest.mark.parametrize("bad", ["abc", "A" * 64, "g" * 64, "a" * 63, "a" * 65, "..%2f..", "a" * 64 + "x"])
def test_bad_txid_rejected(run, bad):
    assert get(run, f"/api/explorer/tx/{bad}").status_code in (404, 422)
    assert get(run, f"/api/explorer/tx/{bad}").status_code != 200


def test_mainnet_and_bad_address_refused(run):
    assert get(run, "/api/explorer/address/kaspa:qqz7435sv4xla5d7xn23mhqghz4eelpl77t4uw0vgx6wqctvds5rzpn2phhka").status_code == 400
    assert get(run, "/api/explorer/address/kaspatest:..").status_code == 422
    assert get(run, "/api/explorer/address/foo").status_code == 422


def test_decode_each_prefix():
    root = "ab" * 32
    d = ex.decode_payload((b"SK1" + bytes.fromhex(root)).hex())
    assert d["kind"] == "sk1" and d["label"] == "ancrage track record" and d["detail"]["merkle_root"] == root
    for magic, act in ((b"SKV1", "grant"), (b"SKV0", "revoke"), (b"SKV2", "sweep")):
        d = ex.decode_payload((magic + bytes.fromhex("cd" * 32)).hex())
        assert d["kind"] == "skv_" + act and "mandat vault" in d["label"] and d["detail"]["policy_hash"] == "cd" * 32
    pl = b"SKC1" + (38836).to_bytes(2, "big") + bytes.fromhex("11" * 20) + bytes.fromhex("22" * 32)
    d = ex.decode_payload(pl.hex())
    assert d["kind"] == "skc1" and d["detail"] == {"chain_id": 38836, "contract": "0x" + "11" * 20, "code_hash": "22" * 32}
    d = ex.decode_payload(b"sk_f9aafe9e5611d1ba".hex())
    assert d["kind"] == "x402" and d["detail"]["request_id"] == "sk_f9aafe9e5611d1ba"
    d = ex.decode_payload(b"hello".hex())
    assert d["kind"] == "raw" and d["ascii"] == "hello"
    assert ex.decode_payload("")["kind"] == "none" and ex.decode_payload("zz")["kind"] == "none"
    assert ex.decode_payload(b"SK1short".hex())["kind"] == "raw"


def test_tx_endpoint_mock_roles(run):
    r = get(run, f"/api/explorer/tx/{ex.MOCK_ANCHOR}")
    d = r.json()
    assert r.status_code == 200 and d["mock"] and d["accepted"] and d["payload"]["kind"] == "sk1"
    assert any(o["role"] == "agent SESAME-K" for o in d["outputs"])
    r = get(run, f"/api/explorer/tx/{ex.MOCK_TX}").json()
    assert r["payload"]["kind"] == "x402" and any(o["role"] == "serveur SESAME-K (payTo)" for o in r["outputs"])
    assert get(run, f"/api/explorer/tx/{'9' * 64}").status_code == 404


def test_address_role_tagging(run):
    d = get(run, f"/api/explorer/address/{ex.MOCK_AGENT}").json()
    assert d["role"] == "agent SESAME-K" and d["balance_kas"] == 1000 and len(d["txs"]) == 3
    assert {t["payload"]["kind"] for t in d["txs"]} == {"x402", "sk1", "skv_grant"}


def test_dag(run):
    d = get(run, "/api/explorer/dag").json()
    assert d["daa_score"] == 604396941 and d["mock"]


def test_proofs_parsing(tmp_path):
    f = tmp_path / "t.txt"
    t1, t2, t3 = "1" * 64, "2" * 64, "3" * 64
    f.write_text(f"""# header
x402 pay 0.25 KAS  {t1}  https://explorer-tn10.kaspa.org/txs/{t1}
anchor SK1 root {'9' * 64}  {t2}  https://explorer-tn10.kaspa.org/txs/{t2}
# --- Vault humain TN10 ---
vault address  kaspatest:qq{'a' * 58}  https://explorer-tn10.kaspa.org/addresses/kaspatest:qq{'a' * 58}
GRANT 2 KAS  {t3}  https://explorer-tn10.kaspa.org/txs/{t3}
# --- L2 token SKC ---
L2 address  0x{'b' * 40}  https://explorer.galleon-testnet.igralabs.com/address/0x{'b' * 40}
faucet iKAS  0x{'c' * 64}  https://explorer.galleon-testnet.igralabs.com/tx/0x{'c' * 64}
# comment only
""")
    items = ex.parse_proofs(f)
    assert [i["kind"] for i in items] == ["l1_tx", "l1_tx", "l1_addr", "l1_tx", "l2_addr", "l2_tx"]
    assert items[0]["id"] == t1 and items[0]["group"] == "x402"
    assert items[1]["id"] == t2 and items[1]["group"] == "anchor"
    assert items[2]["group"] == "vault" and items[3]["group"] == "vault"
    assert items[4]["external"] and items[5]["group"] == "skc" and items[5]["url"].startswith("https://explorer.galleon")


def test_real_proofs_file_and_endpoint(run):
    items = ex.parse_proofs()
    assert len(items) >= 10 and all(i["kind"] in ("l1_tx", "l1_addr", "l2_tx", "l2_addr") for i in items)
    assert any(i["group"] == "vault" for i in items) and any(i["group"] == "anchor" for i in items)
    d = get(run, "/api/explorer/proofs").json()
    assert d["count"] == len(items) and all(g["items"] for g in d["groups"])


def test_only_validated_ids_reach_upstream(monkeypatch, run):
    seen = []

    async def fake(path):
        seen.append(path)
        return None
    monkeypatch.setattr(ex, "_upstream", fake)
    sk, c = make()
    sk.s.mode = "testnet"
    run(c.get("/api/explorer/tx/" + "a" * 64))
    run(c.get("/api/explorer/tx/../../etc/passwd"))
    run(c.get("/api/explorer/address/kaspa:qq"))
    assert seen == ["/transactions/" + "a" * 64]


def test_static_files():
    js, html = (WEB / "explorer.js").read_text(), (WEB / "explorer.html").read_text()
    assert 'lang="fr"' in html and 'href="style.css"' in html and 'href="/site/"' in html
    for i in re.findall(r'\$\("([A-Za-z0-9_]+)"\)', js):
        assert f'id="{i}"' in html or i in ("xVerify", "xVerifyOut"), i   # these two are rendered dynamically
    assert "#tx=" in js and "#addr=" in js and "lien public, non vérifié" in js
    allowed = ("explorer-tn10.kaspa.org", "explorer.galleon-testnet.igralabs.com")
    for f, t in (("js", js), ("html", html)):
        for m in re.findall(r"""(?:https?:)?//[^\s"'<>)`]+""", t):
            if m.startswith("http"):
                assert m.split("//")[1].split("/")[0] in allowed, (f, m)
    assert "privkey" not in js.lower() and "privkey" not in html.lower()


@pytest.mark.skipif(not shutil.which("node"), reason="node absent")
def test_node_check():
    assert subprocess.run(["node", "--check", str(WEB / "explorer.js")], capture_output=True).returncode == 0
