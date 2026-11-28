import sys
from pathlib import Path

import httpx
import pytest

from conftest import make

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def test_provider_whales_paywalled_and_priced(run):
    from examples.provider_whales import app, pay, PRICE_KAS
    async def go():
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://p")
        r = await c.get("/whales")
        assert r.status_code == 402 and PRICE_KAS == 0.2
        acc = r.json()["accepts"][0]
        assert int(acc["maxAmountRequired"]) == 20_000_000 and acc["payTo"] == pay.s.server_addr
        txid = await pay.chain.pay(acc["payTo"], 20_000_000, bytes.fromhex(acc["extra"]["payload_hex"]))
        r2 = await c.get("/whales", headers={"X-PAYMENT": txid})
        assert r2.status_code == 200 and r2.json()["provider"] == "whale-alerts" and "alerts" in r2.json()
        assert (await c.get("/whales", headers={"X-PAYMENT": txid})).status_code == 402      # replay refused
    run(go())


def test_providers_setting_and_endpoint_guard(run):
    async def go():
        sk, c = make(PROVIDERS="http://127.0.0.1:8403/, http://x:1")
        assert sk.s.providers == ["http://127.0.0.1:8403", "http://x:1"]
        assert (await c.get("/api/providers")).json()["providers"] == sk.s.providers
        r = await c.post("/api/agent/buy-external", json={"url": "http://evil:9/whales"})
        assert r.status_code == 400 and r.json()["error"] == "provider_not_allowed"
        sk2, c2 = make()
        assert (await c2.post("/api/agent/buy-external", json={"url": "http://127.0.0.1:8403/whales"})).status_code == 400
    run(go())


def test_buy_external_rejects_unlisted_provider(run):
    async def go():
        sk, c = make(PROVIDERS="http://127.0.0.1:8403")
        with pytest.raises(RuntimeError):
            await sk.agent.buy_external("http://other:1/whales")
    run(go())
