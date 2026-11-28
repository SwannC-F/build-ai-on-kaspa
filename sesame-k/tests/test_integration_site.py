"""Integrator tests: site mount, new API routes, agent card, x402 v2 header, PAYMENT-SIGNATURE, fusion network line."""
import json
import pytest
from fastapi.testclient import TestClient
from sesamek.app import create_app
from sesamek.config import load_settings
from sesamek.server import resolve_payment


@pytest.fixture()
def client(tmp_path):
    s = load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "mock", "LLM": "rules", "MARKET": "synthetic", "DB_PATH": str(tmp_path / "l.db"),
                               "COLLECT": "0", "ADMIN_TOKEN": "t0k"})
    app = create_app(s)
    with TestClient(app) as c:
        c.headers.update({"X-Admin-Token": "t0k"})
        yield c


def test_site_and_dashboard_link(client):
    assert client.get("/site/").status_code == 200
    assert "Kaspa" in client.get("/site/").text
    assert client.get("/site/style.css").status_code == 200
    assert client.get("/site/vendor/kaspa/kaspa_bg.wasm").status_code == 200
    assert "/site/" in client.get("/").text


def test_features_wallet_menu(client):
    f = client.get("/api/kaspa/features").json()
    assert f["mock"] and f["bps"] and "health" in f["explanations"]
    w = client.get("/api/wallet").json()
    assert w["agent_addr"].startswith("kaspatest:") and w["utxo_count"] >= 1 and "priv" not in json.dumps(w).lower()
    m = client.get("/api/x402/menu").json()
    assert {i["name"] for i in m["items"]} == {"ticker", "orderbook", "volatility", "sentiment", "brief", "funding"}


def test_buy_trackrecord_and_tamper(run):
    from conftest import make

    async def go():
        sk, c = make(ADMIN_TOKEN="t0k")
        H = {"X-Admin-Token": "t0k"}
        assert (await c.post("/api/x402/buy", json={"name": "ticker"}, headers=H)).status_code == 400
        assert (await c.post("/api/x402/buy", json={"name": "sentiment"})).status_code == 401
        b = await c.post("/api/x402/buy", json={"name": "sentiment"}, headers=H)
        assert b.status_code == 200 and b.json()["ok"] and b.json()["txid"]
        assert (await c.get("/api/trackrecord")).json()["summary"]["decisions_total"] == 0
        assert (await c.post("/api/agent/step", headers=H)).status_code == 200
        assert (await c.post("/api/anchor", headers=H)).status_code == 200
        tr = (await c.get("/api/trackrecord")).json()
        assert tr["batches"] and tr["batches"][0]["status"] == "VALID"
        td = (await c.get("/api/trackrecord/tamper-demo")).json()
        assert td["after"] == "TAMPERED" and td["real_log_modified"] is False
        assert (await c.get("/api/trackrecord")).json()["batches"][0]["status"] == "VALID"
    run(go())


def test_agent_card_and_integrations(client):
    c = client.get("/.well-known/agent.json").json()
    assert c["address"].startswith("kaspatest:") and c["payment"]["endpoints"] and "get_track_record" in c["mcp"]["tools"]
    assert client.get("/api/integrations").json()["mcp"]["tools"] == 10


def test_challenge_v2_header_and_payment_signature(client):
    r = client.get("/v1/brief")
    assert r.status_code == 402 and "payment-required-v2" in r.headers
    v1 = json.loads(__import__("base64").b64decode(r.headers["payment-required"]))
    assert v1["x402Version"] == 1
    r2 = client.get("/v1/brief", headers={"PAYMENT-SIGNATURE": "bad!"})
    assert r2.status_code == 402


def test_resolve_payment():
    assert resolve_payment("abc", "zzz") == ("abc", None)
    assert resolve_payment(None, None) == (None, None)
    h, e = resolve_payment(None, "0" * 64)
    assert e is None and h


def test_fusion_network_line():
    from sesamek.intel.fusion import fuse
    from sesamek.intel.kaspa_features import kaspa_features
    sig = fuse([], None, None, None, kaspa_features(mock=True))
    assert "reseau Kaspa:" in sig["explanation"]
    assert "reseau Kaspa" not in fuse([], None, None, None)["explanation"]
