"""Static checks of the local website (web/): files, no external URLs, no private key strings."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
FIRST_PARTY = ["index.html", "style.css", "app.js"]
ALLOWED_HOSTS = ("explorer-tn10.kaspa.org", "faucet-tn10.kaspanet.io", "explorer.galleon-testnet.igralabs.com")
URL = re.compile(r"""(?:https?:)?//[^\s"'<>)`]+""")


def _text(p):
    return (WEB / p).read_text(encoding="utf-8")


def test_files_exist():
    for f in FIRST_PARTY + ["vendor/kaspa/kaspa.js", "vendor/kaspa/kaspa_bg.wasm", "vendor/kaspa/LICENSE"]:
        assert (WEB / f).is_file() and (WEB / f).stat().st_size > 0, f
    assert (WEB.parent / "docs" / "WEB.md").is_file()


def test_html_wiring_and_french():
    h = _text("index.html")
    assert 'lang="fr"' in h and "style.css" in h and 'type="module" src="app.js"' in h
    for tab in ("home", "network", "wallet", "market", "agent", "track"):
        assert f'id="tab-{tab}"' in h and f'data-tab="{tab}"' in h
    for ids in re.findall(r'\$\("([A-Za-z0-9_]+)"\)', _text("app.js")):
        assert f'id="{ids}"' in h, f"app.js uses missing element #{ids}"


def test_no_external_urls_except_kaspa_links():
    for f in FIRST_PARTY:
        for m in URL.findall(_text(f)):
            if not m.startswith(("http", "//")):
                continue
            host = re.sub(r"^(?:https?:)?//", "", m).split("/")[0]
            assert host in ALLOWED_HOSTS, f"{f}: external URL {m}"
    assert "<script src=" not in _text("index.html").replace('type="module" src', "")


def test_no_private_key_anywhere():
    for p in WEB.rglob("*"):
        if p.is_file() and p.suffix in (".html", ".js", ".css", ".md", ""):
            t = p.read_text(encoding="utf-8", errors="ignore").lower()
            assert "privkey" not in t and "private_key" not in t and "privatekey" not in t, p
    assert not any("kaspa_privkey" in _text(f).lower() for f in FIRST_PARTY)


def test_admin_token_session_storage_only():
    js = _text("app.js")
    assert "sessionStorage" in js and "localStorage" not in js and "document.cookie" not in js
    assert "X-Admin-Token" in js


def test_expected_endpoints_documented_and_used():
    doc, js = (WEB.parent / "docs" / "WEB.md").read_text(), _text("app.js")
    for ep in ("/api/kaspa/features", "/api/wallet", "/api/trackrecord", "/api/trackrecord/tamper-demo", "/api/x402/menu",
               "/api/x402/buy", "/.well-known/agent.json"):
        assert ep in doc and ep in js, ep
