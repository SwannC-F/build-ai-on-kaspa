"""Site fixes found in a real browser: per-item Acheter binding, fictive-address label, admin-token notice, burst name."""
import re
from pathlib import Path

from conftest import make

APP_JS = (Path(__file__).resolve().parent.parent / "web" / "app.js").read_text(encoding="utf-8")


# a) every Acheter button is bound to its own item name
def test_buy_buttons_bound_per_item():
    assert "b.dataset.buy" not in APP_JS                          # no shared/positional lookup any more
    assert 'id="buy-${esc(it.name)}"' in APP_JS
    assert 'MENU.items.forEach(it =>' in APP_JS and 'buy(it.name)' in APP_JS
    assert "incohérence" in APP_JS                                # a mismatching server answer is refused, not displayed


def test_menu_names_match_buy_endpoint(run):
    sk, c = make(MOCK_LOOPBACK_OPEN="1")
    items = run(c.get("/api/x402/menu")).json()["items"]
    for it in items:
        if not it["kas"]:
            continue
        r = run(c.post("/api/x402/buy", json={"name": it["name"]})).json()
        assert r["name"] == it["name"] and r["challenge"]["resource"] == it["path"]
        assert abs(r["kas"] - it["kas"]) < 1e-9


# b) "adresse fictive" only for the mock placeholder
def test_fictive_label_only_for_placeholder(run):
    sk, c = make(SERVER_ADDR="kaspatest:qreal0server0address")
    w = run(c.get("/api/wallet")).json()
    assert w["server_addr_fictive"] is False and w["agent_addr_fictive"] is True
    assert 'startsWith("kaspatest:qmock")' in APP_JS
    assert "w.mock ? \" (adresse fictive" not in APP_JS
    sk2, c2 = make()
    w2 = run(c2.get("/api/wallet")).json()
    assert w2["server_addr_fictive"] and w2["agent_addr_fictive"]


# c) admin token notice follows /api/mode
def test_mode_exposes_admin_token_required(run):
    _, c = make(MOCK_LOOPBACK_OPEN="1", ADMIN_TOKEN="s3")
    assert run(c.get("/api/mode")).json()["admin_token_required"] is False
    _, c = make(ADMIN_TOKEN="s3")
    assert run(c.get("/api/mode")).json()["admin_token_required"] is True
    _, c = make()                                                  # mock, no token configured: open
    assert run(c.get("/api/mode")).json()["admin_token_required"] is False
    _, c = make(KASPA_MODE="mock", MOCK_LOOPBACK_OPEN="1", ADMIN_TOKEN="s3")
    r = run(c.get("/api/mode", headers={"x-forwarded-for": "1.2.3.4"})).json()
    assert r["admin_token_required"] is True                       # proxied request: loopback bypass does not apply


def test_site_hides_notice_when_not_required():
    assert "admin_token_required" in APP_JS and "TOKREQ" in APP_JS
    assert re.search(r"function showTokHint\(on\) \{ on = !!on && TOKREQ", APP_JS)


# stage: burst can target a named paid signal
def test_burst_named_signal(run):
    sk, c = make(MOCK_LOOPBACK_OPEN="1")
    r = run(c.post("/api/agent/burst", json={"n": 3, "name": "sentiment"})).json()
    assert len(r["calls"]) == 3 and all(x["name"] == "sentiment" for x in r["calls"])
    assert run(c.post("/api/agent/burst", json={"n": 1, "name": "ticker"})).status_code == 400
