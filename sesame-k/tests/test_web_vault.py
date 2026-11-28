"""Vault tab: read-only GET /api/vault (no vault, mock vault, altered, revoked), static ids, no grant/revoke control, SKC card."""
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sesamek import vault as V
from sesamek.app import create_app
from sesamek.config import load_settings

WEB = Path(__file__).resolve().parent.parent / "web"
VAULT = "kaspatest:qmockvault00000000000000000000000000000000000000000000000vault"
AGENT = "kaspatest:qmockagent0000000000000000000000000000000000000000000000agent"
SKC = "0xA5cDf2f6e168B06521de2305a77954698be52377"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULT_STATE", str(tmp_path / "vault.json"))
    s = load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "mock", "LLM": "rules", "MARKET": "synthetic",
                                                        "DB_PATH": str(tmp_path / "l.db"), "COLLECT": "0", "ADMIN_TOKEN": "t0k"})
    with TestClient(create_app(s)) as c:
        yield c


def write_vault(tmp_path, **extra):
    now = int(time.time())
    p = V.build_policy(VAULT, AGENT, 2, 1, 0.25, "self", 7200, now, "n1")
    ph = V.policy_hash(p)
    st = {"policy": p, "policy_hash": ph, "grant_txid": "mock_grant", "revoked": False,
          "spent": [{"sompi": 20_000_000, "ts": now, "txid": "mock_b1", "name": "orderbook"}] * 2, "sweeps": [],
          "mock_txs": {"mock_grant": V.grant_payload(ph).hex()}}
    st.update(extra)
    V.Store(tmp_path / "vault.json").save(st)
    return p, ph


def test_no_vault_is_200_no_grant(client):
    r = client.get("/api/vault")
    assert r.status_code == 200 and r.json()["state"] == "NO_GRANT" and r.json()["active"] is False


def test_mock_vault_verified(client, tmp_path):
    p, ph = write_vault(tmp_path)
    d = client.get("/api/vault").json()
    assert d["state"] == "VERIFIED" and d["badge"] == "MANDAT VÉRIFIÉ" and d["policy_hash"] == ph
    assert d["granted_kas"] == 2 and d["used_kas"] == 0.4 and d["remaining_kas"] == 1.6 and d["policy"]["max_price_sompi"] == 25_000_000
    assert d["active"] is True and d["n_buys"] == 2 and d["onchain_hash"] == ph


def test_altered_and_revoked(client, tmp_path):
    p, ph = write_vault(tmp_path)
    st = V.Store(tmp_path / "vault.json").load()
    st["policy"]["max_price_sompi"] = 90_000_000                       # human-visible tampering of the local policy
    V.Store(tmp_path / "vault.json").save(st)
    assert client.get("/api/vault").json()["badge"] == "MANDAT ALTÉRÉ"
    write_vault(tmp_path, revoked=True, revoke_txid="mock_rev")
    d = client.get("/api/vault").json()
    assert d["revoked"] is True and d["active"] is False and d["badge"] == "MANDAT RÉVOQUÉ"


def test_readonly_no_writes(client, tmp_path):
    for m in (client.post, client.put, client.delete):
        assert m("/api/vault").status_code in (404, 405)
    write_vault(tmp_path)
    before = (tmp_path / "vault.json").read_text()
    client.get("/api/vault")
    assert (tmp_path / "vault.json").read_text() == before
    assert "privkey" not in client.get("/api/vault").text.lower()


def test_static_ids_and_no_spend_control():
    h, js = (WEB / "index.html").read_text(), (WEB / "app.js").read_text()
    for i in ("tab-vault", "vaultFlow", "vBadge", "vState", "vNums", "vPolicy", "vLinks", "skcCard", "goExplorer"):
        assert f'id="{i}"' in h, i
    assert 'data-tab="vault"' in h and 'href="/site/explorer.html"' in h and ">Explorateur<" in h
    sec = h[h.index('id="tab-vault"'):h.index("</main>")]
    assert "<button" not in sec                                         # no grant/revoke button in the Vault tab
    assert "vault_cli.py revoke" in sec and "vault_cli.py grant" in sec and SKC in sec and "explorer.galleon-testnet.igralabs.com/address/" + SKC in sec
    assert "SKV1" in sec and "SKV0" in sec and "SKV2" in sec and "animateMotion" in sec
    assert "/api/vault" in js and "/site/explorer.html#tx=" in js
    assert not re.search(r"/api/vault[\"'`],\s*\{[^}]*method", js)      # the page only GETs it


def test_vault_decision_hash_shown_in_agent_list():
    assert "vaultTag" in (WEB / "app.js").read_text() and "policy_hash" in (WEB / "app.js").read_text()
