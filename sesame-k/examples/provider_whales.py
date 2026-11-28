"""Second provider for the multi-provider demo: sells "whale alerts" at 0.2 KAS through kaspa402's paywall.
Separate FastAPI app (own port 8403, own anti-replay store), paid to SERVER_ADDR. TESTNET-10 only.
  KASPA_MODE=mock (default): mock chain, no key, no network.   KASPA_MODE=testnet: SERVER_ADDR from .env (never printed).
Run: .venv/bin/python -m uvicorn examples.provider_whales:app --port 8403   (or ./run.sh multi-provider)"""
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi import FastAPI  # noqa: E402

from kaspa402 import Paywall  # noqa: E402
from sesamek.config import ROOT, read_env_file  # noqa: E402
from sesamek.intel import onchain  # noqa: E402

PRICE_KAS = 0.2
env = {**read_env_file(), **os.environ}
MODE = env.get("KASPA_MODE", "mock").lower()

app = FastAPI(title="whale-alerts provider (kaspa402 example)")
if MODE == "testnet":
    pay = Paywall(app, mode="testnet", pay_to=env["SERVER_ADDR"], rest=env.get("KASPA_REST"),
                  db_path=env.get("PROVIDER_DB", str(ROOT / ".tmp" / "provider_whales.db")))
else:
    pay = Paywall(app, mode="mock")


@app.get("/whales")
@pay(price_kas=PRICE_KAS, description="Whale alerts: large KAS movements on watched addresses")
async def whales():
    """Whale alerts from sesamek.intel.onchain (mock fixture offline, mainnet public REST read-only live)."""
    ev = await asyncio.to_thread(onchain.watch_whales, None, 100000, MODE == "mock")
    return {"provider": "whale-alerts", "ts": int(time.time()), "mock": MODE == "mock", "count": len(ev),
            "alerts": ev[:5], "note": None if ev else "no whale event above threshold on the watchlist right now"}
