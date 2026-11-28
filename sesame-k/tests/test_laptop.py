"""scripts/laptop.py: init-env (no overwrite, mode 600, no secret printed), preflight parsing, run.sh wiring. No network, no server."""
import importlib.util
import json
import os
import re
import shutil
import stat
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("laptop", ROOT / "scripts" / "laptop.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def sandbox(tmp_path):
    shutil.copy(ROOT / ".env.example", tmp_path / ".env.example")
    return tmp_path


def test_init_env_creates_600_testnet_env_and_prints_only_public_address(sandbox, capsys):
    m = _load()
    assert m.init_env(sandbox) == 0
    p = sandbox / ".env"
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    e = m.load_env(p)
    assert e["KASPA_MODE"] == "testnet" and e["KASPA_NETWORK"] == "testnet-10"
    assert e["KASPA_ADDRESS"].startswith("kaspatest:") and e["SERVER_ADDR"].startswith("kaspatest:")
    assert e["KASPA_ADDRESS"] != e["SERVER_ADDR"]
    assert re.fullmatch(r"[0-9a-f]{64}", e["KASPA_PRIVKEY"]) and e["KASPA_PRIVKEY"] != e["SERVER_PRIVKEY"]
    assert len(e["ADMIN_TOKEN"]) >= 24
    o = capsys.readouterr().out
    for k in ("KASPA_PRIVKEY", "SERVER_PRIVKEY", "ADMIN_TOKEN"):
        assert e[k] not in o
    assert e["KASPA_ADDRESS"] in o and "envoie cette adresse pour être financé" in o and "5 KAS" in o


def test_init_env_values_have_no_inline_comment_and_settings_load(sandbox):
    m = _load()
    m.init_env(sandbox)
    for ln in (sandbox / ".env").read_text().splitlines():
        if re.match(r"^(KASPA_MODE|KASPA_PRIVKEY|KASPA_ADDRESS|SERVER_ADDR|ADMIN_TOKEN|SERVER_PRIVKEY)=", ln):
            assert "#" not in ln
    from sesamek.config import load_settings
    s = load_settings(env_path=sandbox / ".env", environ={})
    assert s.mode == "testnet" and s.agent_addr.startswith("kaspatest:") and s.admin_token


def test_init_env_never_overwrites(sandbox, capsys):
    m = _load()
    (sandbox / ".env").write_text("KASPA_PRIVKEY=keepme\n")
    assert m.init_env(sandbox) == 2
    assert (sandbox / ".env").read_text() == "KASPA_PRIVKEY=keepme\n"
    assert "keepme" not in capsys.readouterr().out


def test_fresh_keys_differ_each_run(sandbox, tmp_path):
    m = _load()
    a, b = m.fresh_keypair(), m.fresh_keypair()
    assert a[0] != b[0] and a[1] != b[1]


def test_parse_balance_and_utxos():
    m = _load()
    assert m.parse_balance('{"address":"x","balance":500000000}') == 5.0
    assert m.parse_balance({"balance": 250000000}) == 2.5
    assert m.parse_balance(b"not json") == 0.0 and m.parse_balance({}) == 0.0
    u = [{"utxoEntry": {"amount": "100000000"}}, {"utxoEntry": {"amount": 400000000}}, {"x": 1}]
    assert m.parse_utxos(json.dumps(u)) == [4.0, 1.0, 0.0]
    assert m.parse_utxos("garbage") == []


def test_env_issues_flags_mode_and_missing_keys(sandbox):
    m = _load()
    p = sandbox / ".env"
    assert m.env_issues(p)[0][0] == m.RED                                  # absent
    p.write_text("KASPA_MODE=testnet\n")
    os.chmod(p, 0o644)
    msgs = " | ".join(f"{lv}:{t}" for lv, t, _ in m.env_issues(p))
    assert "644" in msgs and "ADMIN_TOKEN" in msgs and "cle ou adresse" in msgs
    p.unlink()
    m.init_env(sandbox)
    assert all(lv != m.RED for lv, _, _ in m.env_issues(p))


def _fetch(balance_sompi, utxos, up=True):
    def f(url, timeout=12):
        if not up:
            raise OSError("down")
        if url.endswith("/info/network"):
            return 200, b"{}"
        if url.endswith("/balance"):
            return 200, json.dumps({"balance": balance_sompi}).encode()
        if url.endswith("/utxos"):
            return 200, json.dumps([{"utxoEntry": {"amount": a}} for a in utxos]).encode()
        raise OSError(url)
    return f


def _root(sandbox):
    m = _load()
    m.init_env(sandbox)
    (sandbox / "pitch").mkdir()
    for f in ("SESAME-K-Pitch-v3.pdf", "SESAME-K-explainer-20s.webm", "PROOFS.md"):
        (sandbox / "pitch" / f).write_text("x")
    (sandbox / "web" / "vendor" / "kaspa").mkdir(parents=True)
    for f in ("kaspa_bg.wasm", "kaspa.js"):
        (sandbox / "web" / "vendor" / "kaspa" / f).write_text("x")
    m.port_free = lambda *a, **k: True   # machine-independent: a demo server may be running on 8402
    return m


def test_preflight_balance_is_the_only_blocker_when_unfunded(sandbox, capsys):
    m = _root(sandbox)
    assert m.preflight(sandbox, fetch=_fetch(0, [])) == 1
    o = capsys.readouterr().out
    reds = [ln for ln in o.splitlines() if ln.startswith("[KO]")]
    assert len(reds) == 1 and "solde agent" in reds[0]
    assert "envoie l'adresse agent" in o and "5 KAS" in o


def test_preflight_all_green_when_funded(sandbox, capsys):
    m = _root(sandbox)
    assert m.preflight(sandbox, fetch=_fetch(500_000_000, [100_000_000] * 5)) == 0
    o = capsys.readouterr().out
    assert "[KO]" not in o and "tout est vert" in o


def test_preflight_network_down_and_missing_files(sandbox, capsys):
    m = _root(sandbox)
    (sandbox / "pitch" / "PROOFS.md").unlink()
    assert m.preflight(sandbox, fetch=_fetch(0, [], up=False)) == 1
    o = capsys.readouterr().out
    assert "injoignable" in o and "stage-replay" in o and "PROOFS.md manquant" in o


def test_preflight_never_prints_secrets(sandbox, capsys):
    m = _root(sandbox)
    e = m.load_env(sandbox / ".env")
    m.preflight(sandbox, fetch=_fetch(500_000_000, [1] * 4))
    o = capsys.readouterr().out
    assert e["KASPA_PRIVKEY"] not in o and e["ADMIN_TOKEN"] not in o and e["SERVER_PRIVKEY"] not in o


def test_run_sh_wiring():
    s = (ROOT / "run.sh").read_text()
    for c in ("  init-env)", "  preflight)", "  warmup)", "  demo-day)", "  setup)"):
        assert c in s
    d = s[s.index("  demo-day)"):s.index("  run-server)")]
    assert "ECON_MARGIN=0" in d and "KASPA_MODE=testnet" in d and "xdg-open" in d and "SESAME-K-Pitch-v3.pdf" in d and "stage-replay" in d
    r = (ROOT / "requirements.txt").read_text()
    for dep in ("kaspa", "fastapi", "uvicorn", "httpx", "mcp"):
        assert dep in r
    assert "google-adk" not in r and "google-adk" in (ROOT / "requirements-adk.txt").read_text()
