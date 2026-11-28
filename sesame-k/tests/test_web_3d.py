"""BlockDAG 3D tab, home visuals and the read-only /site-media route."""
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sesamek.app import create_app
from sesamek.config import load_settings

WEB = Path(__file__).resolve().parent.parent / "web"
PITCH = WEB.parent / "pitch"
JS = ["app.js", "dag3d.js", "home.js"]
ALLOWED_HOSTS = ("explorer-tn10.kaspa.org", "faucet-tn10.kaspanet.io", "explorer.galleon-testnet.igralabs.com")
URL = re.compile(r"""(?:https?:)?//[^\s"'<>)`]+""")
MEDIA = {"SESAME-K-explainer-20s.webm": "video/webm", "explainer-storyboard.png": "image/png", **{f"s-{i}.png": "image/png" for i in range(1, 11)}}


@pytest.fixture()
def client(tmp_path):
    s = load_settings(env_path="/nonexistent", environ={"KASPA_MODE": "mock", "LLM": "rules", "MARKET": "synthetic",
                                                        "DB_PATH": str(tmp_path / "l.db"), "COLLECT": "0", "ADMIN_TOKEN": "t0k"})
    with TestClient(create_app(s)) as c:
        yield c


def test_new_ids_and_tab_order():
    h = (WEB / "index.html").read_text()
    for i in ("tab-dag", "dagCanvas", "dagBps", "dagDaa", "dagOurs", "dagSim", "dagInfo", "dagMsg", "dagSrc", "homeVideo", "carousel", "slideStage",
              "slidePrev", "slideNext", "slideDots", "archStrip", "goDag"):
        assert f'id="{i}"' in h, i
    tabs = re.findall(r'data-tab="(\w+)"', h)
    assert tabs[:3] == ["home", "network", "dag"] and tabs[3:] == ["wallet", "market", "agent", "track", "vault"]
    assert "Pourquoi Kaspa est indispensable" in h and "Voir en 3D" in h and "BlockDAG 3D" in h
    for f in JS:                      # every element a script looks up must exist
        for i in re.findall(r'\$\("([A-Za-z0-9_]+)"\)', (WEB / f).read_text()):
            assert f'id="{i}"' in h or f'id="{i}"' in (WEB / "dag3d.js").read_text(), (f, i)


@pytest.mark.parametrize("f", JS)
def test_js_syntax(f):
    node = subprocess.run(["which", "node"], capture_output=True, text=True).stdout.strip()
    if not node:
        pytest.skip("node missing")
    args = [node, "--check", str(WEB / f)] if f == "app.js" else [node, "--input-type=module", "--check"]
    r = subprocess.run(args, input=None if f == "app.js" else (WEB / f).read_text(), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_no_external_urls_no_privkey_no_library():
    for f in JS + ["index.html", "style.css"]:
        t = (WEB / f).read_text()
        for m in URL.findall(t):
            host = re.sub(r"^(?:https?:)?//", "", m).split("/")[0]
            if host.startswith("www.w3.org") or not m.startswith(("http", "//")):
                continue
            assert host in ALLOWED_HOSTS, f"{f}: {m}"
        assert "privkey" not in t.lower() and "three" not in re.findall(r"import\s*\(?\s*[\"']([^\"']+)", t)
    for f in JS:
        assert "localStorage" not in (WEB / f).read_text()
    assert not list(WEB.glob("*.webm")) and not any(p.stat().st_size > 2_000_000 for p in WEB.iterdir() if p.is_file())


@pytest.mark.parametrize("name,ctype", sorted(MEDIA.items()))
def test_media_whitelisted(client, name, ctype):
    r = client.get(f"/site-media/{name}")
    assert r.status_code == 200 and r.headers["content-type"].startswith(ctype)
    assert len(r.content) > 1000


def test_media_refuses_everything_else(client):
    for bad in ("../app.py", "..%2Fapp.py", "%2e%2e%2fsesamek%2fapp.py", "v3-render%2Fs-1.png", "onepager-1.png", "s-11.png", "s-0.png",
                "SESAME-K-explainer.gif", "txids-tn10.txt", "unknown", ".env", "s-1.png%00", "S-1.png"):
        assert client.get(f"/site-media/{bad}").status_code == 404, bad
    assert client.get("/site-media/..%2F..%2F.env").status_code in (404, 400)
    assert client.post("/site-media/s-1.png").status_code in (404, 405)
    assert client.get("/site-media/").status_code == 404


def test_media_files_exist():
    assert (PITCH / "SESAME-K-explainer-20s.webm").is_file() and (PITCH / "explainer-storyboard.png").is_file()
    assert all((PITCH / "v3-render" / f"s-{i}.png").is_file() for i in range(1, 10))
