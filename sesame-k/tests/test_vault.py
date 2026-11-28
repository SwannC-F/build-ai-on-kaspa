"""examples/vault_paywall.py: paid downloads identified by SHA-256. Offline, mock chain, no .env."""
import asyncio
import hashlib
import importlib
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kaspa402 import Kaspa402Client  # noqa: E402


def load_vault(monkeypatch, tmp_path, files):
    monkeypatch.delenv("KASPA402_MODE", raising=False)
    monkeypatch.delenv("KASPA402_PAY_TO", raising=False)
    monkeypatch.setenv("VAULT_DIR", str(tmp_path))
    hashes = []
    for content in files:
        h = hashlib.sha256(content).hexdigest()
        (tmp_path / h).write_bytes(content)
        hashes.append(h)
    (tmp_path / "notes.txt").write_text("not a hash name, never listed")
    sys.modules.pop("examples.vault_paywall", None)
    vault = importlib.import_module("examples.vault_paywall")
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=vault.app), base_url="http://t")
    return vault, http, hashes


def test_catalogue_lists_only_hash_named_files(monkeypatch, tmp_path):
    async def go():
        _, http, hashes = load_vault(monkeypatch, tmp_path, [b"alpha", b"beta"])
        cat = (await http.get("/vault")).json()
        assert sorted(i["sha256"] for i in cat) == sorted(hashes)
        assert all(i["price_kas"] == 0.2 and i["bytes"] in (4, 5) for i in cat)
    asyncio.run(go())


def test_pay_then_download_matches_catalogue_hash(monkeypatch, tmp_path):
    async def go():
        vault, http, (h,) = load_vault(monkeypatch, tmp_path, [b'{"whales": 3}'])
        assert (await http.get(f"/vault/{h}")).status_code == 402
        async with Kaspa402Client.mock(wallet=vault.pay.chain, http=http) as c:
            r = await c.get(f"/vault/{h}")
        assert r.status_code == 200
        assert hashlib.sha256(r.content).hexdigest() == h == r.headers["x-content-sha256"]
        assert c.payments[0]["sompi"] == int(0.2 * 100_000_000)
    asyncio.run(go())


def test_unknown_or_malformed_hash_is_404_before_any_402(monkeypatch, tmp_path):
    async def go():
        _, http, _ = load_vault(monkeypatch, tmp_path, [b"alpha"])
        for path in ("/vault/" + "0" * 64, "/vault/notes.txt", "/vault/..%2F..%2Fetc%2Fpasswd", "/vault/ABC"):
            assert (await http.get(path)).status_code == 404, path
    asyncio.run(go())
