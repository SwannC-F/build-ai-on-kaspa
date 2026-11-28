"""FastAPI wiring. create_app() is used by uvicorn (module-level `app`) and tests."""
import asyncio
import json
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

from . import server as srv
from .agent import Agent, anchor_root, verify_decision
from .chain import make_chain
from .config import SOMPI, load_settings
from .intel.collectors import Collectors
from .intel.fusion import FusedStrategy
from .llm import LLM
from .market import Market
from .paper import PaperBroker
from .ratelimit import RateLimiter
from .store import Store
from .strategy import MACross

STATIC = Path(__file__).parent / "static"


class CollectorMarket:
    """Mock mode: ONE price feed. The paid signals, paper broker, dashboard and brief all read the collectors'
    offline fixture candles (no network, no second synthetic series)."""
    def __init__(self, collectors):
        self.col = collectors

    async def candles(self):
        await self.col.ensure()
        return self.col.candles(), "mock-fixture"


class SK:
    """Shared state."""
    def __init__(self, s, chain=None, market=None):
        self.s = s
        self.chain = chain or make_chain(s)
        self.store = Store(s.db_path)
        self.collectors = Collectors(s.symbol, mock=(s.mode == "mock"), scale=s.collect_scale)
        self.market = market or (CollectorMarket(self.collectors) if s.mode == "mock" else Market(s.symbol, s.market))
        self.llm = LLM(s)
        self.broker = PaperBroker()
        self.strategy = FusedStrategy() if s.strategy == "fused" else MACross()
        self.agent = None
        self.limiter = RateLimiter()
        self.demo_last = 0.0


def create_app(settings=None, chain=None, market=None, agent_client=None):
    s = settings or load_settings()
    sk = SK(s, chain, market)

    @asynccontextmanager
    async def lifespan(app):
        client = agent_client or httpx.AsyncClient(base_url=s.base_url, timeout=30)
        sk.agent = Agent(sk, client)
        if s.collect:
            sk.collectors.start()
        yield
        sk.agent.set_auto(False)
        await sk.collectors.stop()
        if agent_client is None:
            await client.aclose()
        await sk.chain.close()

    app = FastAPI(title="SESAME-K", lifespan=lifespan)
    app.state.sk = sk
    if agent_client is not None:           # tests using TestClient without lifespan
        sk.agent = Agent(sk, agent_client)
    app.include_router(srv.router)

    def admin_denied(request: Request):
        """State-changing / spending endpoints. X-Admin-Token (env ADMIN_TOKEN) is enforced whenever set, and is
        mandatory in testnet mode (no token configured -> refuse). Mock mode without a token is open (spends nothing)."""
        if s.admin_token:
            if not secrets.compare_digest(request.headers.get("x-admin-token", ""), s.admin_token):
                return JSONResponse({"error": "admin_token_required"}, status_code=401)
            return None
        if s.mode == "testnet":
            return JSONResponse({"error": "admin_token_not_configured",
                                 "hint": "set ADMIN_TOKEN in .env to use spending endpoints in testnet mode"},
                                status_code=403)
        return None

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.get("/api/mode")
    async def mode():
        return {"mode": "real" if s.mode == "testnet" else "mock", "network": "kaspa-testnet-10"}

    @app.get("/api/state")
    async def state():
        bal = await sk.chain.balance()
        candles, src = await sk.market.candles()
        price = candles[-1]["c"]
        return {"mode": "real" if s.mode == "testnet" else "mock", "network": "kaspa-testnet-10",
                "agent_addr": s.agent_addr, "server_addr": s.server_addr, "balance_kas": bal / SOMPI,
                "spent_kas": sk.broker.kas_spent, "spent_hour_kas": sk.store.spent_last_hour() / SOMPI,
                "prices": s.prices, "price": price, "market_source": src, "auto": bool(sk.agent and sk.agent.auto),
                "llm_provider": sk.llm.last_provider, "pnl": sk.broker.snapshot(price, price),
                "curve": sk.broker.curve[-200:], "payments": sk.store.payments(30),
                "decisions": [{**json.loads(d["json"]), "hash": d["hash"], "batch_id": d["batch_id"]}
                              for d in sk.store.decisions(20)],
                "batches": [{**b, "url": s.explorer_tx(b["txid"])} for b in sk.store.batches(10)],
                "events": len(sk.store.events)}

    @app.get("/api/stream")
    async def stream(request: Request, since: int = 0):
        async def gen():
            i = since
            while not await request.is_disconnected():
                while i < len(sk.store.events):
                    e = sk.store.events[i]
                    yield f"data: {json.dumps(e)}\n\n"
                    i += 1
                await asyncio.sleep(0.3)
        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.get("/api/decisions")
    async def decisions():
        return [{**json.loads(d["json"]), "hash": d["hash"], "batch_id": d["batch_id"]} for d in sk.store.decisions(100)]

    @app.get("/api/verify/{did}")
    async def verify(did: str):
        return await verify_decision(sk, did)

    @app.post("/api/agent/step")
    async def step(request: Request):
        if (d := admin_denied(request)):
            return d
        return await sk.agent.cycle()

    @app.post("/api/agent/auto")
    async def auto(request: Request, body: dict):
        if (d := admin_denied(request)):
            return d
        return {"auto": sk.agent.set_auto(body.get("on", False))}

    @app.post("/api/agent/burst")
    async def burst(request: Request, body: dict | None = None):
        if (d := admin_denied(request)):
            return d
        n = max(1, min(int((body or {}).get("n", 5)), 10))
        return await sk.agent.burst(n)

    @app.post("/api/anchor")
    async def anchor(request: Request):
        if (d := admin_denied(request)):
            return d
        try:
            return await anchor_root(sk)
        except RuntimeError as e:
            return JSONResponse({"error": str(e)}, status_code=409)

    @app.get("/api/intel")
    async def intel():
        await sk.collectors.ensure()
        return sk.collectors.intel()

    @app.get("/api/backtest")
    async def backtest_view():
        return await asyncio.to_thread(sk.collectors.get_backtest)

    @app.post("/api/demo/killer")
    async def killer(request: Request):
        """Fresh headline -> agent buys /v1/brief over 402 -> fused signal -> paper rebalance -> explorer link."""
        if (d := admin_denied(request)):
            return d
        now = time.monotonic()
        if sk.demo_last and now - sk.demo_last < s.demo_cooldown_s:
            return JSONResponse({"error": "cooldown", "retry_after_s": round(s.demo_cooldown_s - (now - sk.demo_last), 1)},
                                status_code=429)
        sk.demo_last = now
        col = sk.collectors
        if col.mock:
            col.inject_headline("Kaspa core developers ship major upgrade, exchange listing announced; analysts bullish",
                                "Mock demo headline: upgrade and listing, strong adoption.")
        else:
            await col.run_once("news")
        return await sk.agent.brief_cycle()

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return (STATIC / "dashboard.html").read_text()

    return app


app = create_app()   # SystemExit if the network guard refuses the configuration
