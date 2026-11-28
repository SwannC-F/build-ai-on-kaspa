"""FastAPI wiring. create_app() is used by uvicorn (module-level `app`) and tests."""
import asyncio
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse

from . import server as srv
from .agent import Agent, anchor_root, verify_decision
from .chain import make_chain
from .config import SOMPI, load_settings
from .intel.collectors import Collectors
from .intel.fusion import FusedStrategy
from .llm import LLM
from .market import Market, synthetic_candles
from .paper import PaperBroker
from .ratelimit import RateLimiter
from .store import Store
from . import trackrecord as tr
from . import vault as vlt
from .intel.kaspa_features import kaspa_features
from .strategy import MACross

STATIC = Path(__file__).parent / "static"
WEB = Path(__file__).resolve().parent.parent / "web"
PITCH = Path(__file__).resolve().parent.parent / "pitch"
N_SLIDES = 10                                           # deck v3.1 renders pitch/v3-render/s-1..s-10
SITE_MEDIA = {"SESAME-K-explainer-20s.webm": ("SESAME-K-explainer-20s.webm", "video/webm"),
              "explainer-storyboard.png": ("explainer-storyboard.png", "image/png"),
              **{f"s-{i}.png": (f"v3-render/s-{i}.png", "image/png") for i in range(1, N_SLIDES + 1)}}
LOOPBACK = ("127.0.0.1", "::1", "localhost")


def _same_machine_browser(request) -> bool:
    """True only for a request from this machine, addressed to a loopback host name, not proxied and not
    cross-site (blocks DNS rebinding: Host must be localhost/127.0.0.1/[::1]; Origin, if sent, must match)."""
    if not (request.client and request.client.host in LOOPBACK):
        return False
    if any(h in request.headers for h in ("x-forwarded-for", "forwarded", "x-real-ip")):
        return False
    host = request.headers.get("host", "").rsplit(":", 1)[0].strip("[]").lower()
    if host not in LOOPBACK and host != "::1":
        return False
    origin = request.headers.get("origin")
    if origin:
        o = origin.split("://", 1)[-1].split("/", 1)[0].rsplit(":", 1)[0].strip("[]").lower()
        if o not in LOOPBACK and o != "::1":
            return False
    return True
DAA_MOCK_START = 604_396_941                           # fixture DAA, advanced at the nominal 10 blocks/s in mock mode
T_START = time.time()
FAUCET_URL = "https://faucet-tn10.kaspanet.io/"      # to confirm
MCP_TOOLS = ["get_price_menu", "buy_signal", "get_market_brief", "run_trading_step", "verify_decision", "anchor_now",
             "get_portfolio", "wallet_status", "get_track_record", "get_kaspa_network"]


class CollectorMarket:
    """Mock mode: ONE price feed. The paid signals, paper broker, dashboard and brief all read the collectors'
    offline fixture candles (no network, no second synthetic series)."""
    def __init__(self, collectors):
        self.col = collectors

    async def candles(self):
        await self.col.ensure()
        return self.col.candles(), "mock-fixture"


class SWCache:
    """Stale-while-revalidate cache, single-flight: ONE background refresh at a time, never blocks on a slow network.
    peek() returns the last known value immediately (None while cold) and kicks a refresh if older than ttl."""
    def __init__(self, fn, ttl=12.0):
        self.fn, self.ttl = fn, ttl
        self.value, self.ts, self.task, self.calls = None, 0.0, None, 0

    @property
    def fresh(self):
        return self.ts > 0 and time.monotonic() - self.ts < self.ttl

    def kick(self):
        if self.task is None or self.task.done():
            self.task = asyncio.ensure_future(self._run())
        return self.task

    async def _run(self):
        self.calls += 1
        try:
            self.value, self.ts = await self.fn(), time.monotonic()
        except Exception:  # noqa: BLE001  (keep the last good value; next kick retries)
            pass

    async def peek(self, wait=0.0):
        """(value, stale). Cold start: wait at most `wait` s for the first value, then (None, True)."""
        if not self.fresh:
            new = self.task is None or self.task.done()
            t = self.kick()
            if new and self.ts == 0 and wait > 0:      # only the call that starts the first refresh waits (briefly)
                await asyncio.wait({t}, timeout=wait)
        return self.value, not self.fresh


class SK:
    """Shared state."""
    def __init__(self, s, chain=None, market=None):
        self.s = s
        self.chain = chain or make_chain(s)
        self.bal_cache = SWCache(lambda: self.chain.balance(), 12.0)      # polled endpoints never wait on the REST host
        self.utxo_cache = SWCache(lambda: self.chain.utxo_list(50), 12.0)
        self.store = Store(s.db_path)
        self.collectors = Collectors(s.symbol, mock=(s.mode == "mock"), scale=s.collect_scale)
        self.market = market or (CollectorMarket(self.collectors) if s.mode == "mock" else Market(s.symbol, s.market))
        self.mkt_cache = SWCache(lambda: self.market.candles(), 5.0)
        self.llm = LLM(s)
        self.broker = PaperBroker()
        self.strategy = FusedStrategy() if s.strategy == "fused" else MACross()
        self.agent = None
        self.limiter = RateLimiter()
        self.demo_last = 0.0
        self.tr_tx = {}                    # confirmed anchor payloads by txid (immutable once accepted)
        self.tr_resp = (None, None, 0.0)   # (store.seq at compute time, response, monotonic time)
        self.tr_lock = asyncio.Lock()      # single-flight: concurrent viewers share one verification


def econ_state(sk):
    """Aggregate of the economic gate over the recent decisions (the frugality proof shown on the site)."""
    rows = [json.loads(d["json"]).get("econ") for d in sk.store.decisions(100)]
    rows = [e for e in rows if e]
    s = sk.s
    return {"margin": s.econ_margin, "fee_kas": s.econ_fee_kas, "redundant_min": s.econ_redundant_min, "flat_vol": s.econ_flat_vol,
            "n_buy": sum(e["n_buy"] for e in rows), "n_skip": sum(e["n_skip"] for e in rows),
            "saved_kas": round(sum(e["saved_kas"] for e in rows), 6), "last": rows[0] if rows else None}


def create_app(settings=None, chain=None, market=None, agent_client=None):
    s = settings or load_settings()
    sk = SK(s, chain, market)

    @asynccontextmanager
    async def lifespan(app):
        client = agent_client or httpx.AsyncClient(base_url=s.base_url, timeout=90)
        sk.agent = Agent(sk, client)
        if s.collect:
            sk.collectors.start()
        yield
        sk.agent.set_auto(False)
        await sk.collectors.stop()
        if agent_client is None:
            await client.aclose()
        await sk.chain.close()

    def is_mock_addr(a):
        """Only the built-in placeholders (kaspatest:qmock...) are fictive: a real SERVER_ADDR in mock mode is real."""
        return str(a or "").startswith("kaspatest:qmock")

    app = FastAPI(title="SESAME-K", lifespan=lifespan)
    app.state.sk = sk
    if agent_client is not None:           # tests using TestClient without lifespan
        sk.agent = Agent(sk, agent_client)
    app.include_router(srv.router)
    from . import explorer as _explorer          # local read-only block explorer (/api/explorer/*)
    app.include_router(_explorer.router)

    def admin_denied(request: Request):
        """State-changing / spending endpoints. X-Admin-Token (env ADMIN_TOKEN) is enforced whenever set, and is
        mandatory in testnet mode (no token configured -> refuse). Mock mode without a token is open (spends nothing)."""
        if (s.mock_loopback_open and s.mode == "mock" and request.client and request.client.host in LOOPBACK
                and not any(h in request.headers for h in ("x-forwarded-for", "forwarded", "x-real-ip"))):
            return None      # local mock site: nothing real is spent, so the jury does not need to paste a token
        if getattr(s, "demo_trust_loopback", False) and _same_machine_browser(request):
            return None      # demo laptop: browser on the same machine (testnet; hourly budget + vault mandate still enforced)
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
    async def mode(request: Request):
        # admin_token_required: would a spending call WITHOUT a token be refused for this client? (False in mock with
        # MOCK_LOOPBACK_OPEN=1 on loopback, or mock without ADMIN_TOKEN: the site then hides the "jeton admin requis" notice)
        return {"mode": "real" if s.mode == "testnet" else "mock", "network": "kaspa-testnet-10",
                "admin_token_required": admin_denied(request) is not None}

    @app.get("/api/state")
    async def state():
        bal, stale = await sk.bal_cache.peek(wait=0.3)       # never blocks on the network: last known balance
        mc, _ = await sk.mkt_cache.peek(wait=0.3)
        candles, src = mc if mc else (synthetic_candles(s.symbol), "synthetic")   # cold + slow feed: offline candles
        stale = stale or not mc
        price = candles[-1]["c"]
        return {"stale": stale, "mode": "real" if s.mode == "testnet" else "mock", "network": "kaspa-testnet-10",
                "agent_addr": s.agent_addr, "server_addr": s.server_addr, "balance_kas": None if bal is None else bal / SOMPI,
                "spent_kas": sk.broker.kas_spent, "spent_hour_kas": sk.store.spent_last_hour() / SOMPI,
                "prices": s.prices, "price": price, "market_source": src, "auto": bool(sk.agent and sk.agent.auto),
                "llm_provider": sk.llm.last_provider, "pnl": sk.broker.snapshot(price, price),
                "curve": list(sk.broker.curve)[-200:], "payments": sk.store.payments(30),
                "decisions": [{**json.loads(d["json"]), "hash": d["hash"], "batch_id": d["batch_id"]}
                              for d in sk.store.decisions(20)],
                "batches": [{**b, "url": s.explorer_tx(b["txid"])} for b in sk.store.batches(10)],
                "events": len(sk.store.events), "econ": econ_state(sk)}

    @app.get("/api/econ/preview/{name}")
    async def econ_preview(name: str):
        """Free, read-only: what the economic gate would decide right now for this paid signal."""
        if name not in {**s.prices, **s.v1_prices}:
            return JSONResponse({"error": "unknown_signal"}, status_code=404)
        candles, _ = await sk.market.candles()
        return sk.agent.gate(name, candles, {"price": candles[-1]["c"], "change_20": candles[-1]["c"] / candles[-21]["c"] - 1})

    @app.get("/api/stream")
    async def stream(request: Request, since: int = 0):
        async def gen():
            i = since                      # next event id wanted (ids are monotonic, see Store.seq)
            while not await request.is_disconnected():
                for e in sk.store.events_since(i):
                    yield f"data: {json.dumps(e)}\n\n"
                    i = e["i"] + 1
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
        on = (body or {}).get("on", False)
        if not isinstance(on, bool):
            return JSONResponse({"error": "invalid_on", "hint": "'on' must be a JSON boolean"}, status_code=400)
        return {"auto": sk.agent.set_auto(on)}

    @app.post("/api/agent/burst")
    async def burst(request: Request, body: dict | None = None):
        if (d := admin_denied(request)):
            return d
        try:
            n = max(1, min(int((body or {}).get("n", 5)), 10))
        except (TypeError, ValueError):
            return JSONResponse({"error": "invalid_n", "hint": "'n' must be an integer 1..10"}, status_code=400)
        name = (body or {}).get("name", "orderbook")
        if name not in srv.PAID_ALL:
            return JSONResponse({"error": "unknown_or_free_signal", "paid": list(srv.PAID_ALL)}, status_code=400)
        return await sk.agent.burst(n, name)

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

    @app.get("/api/providers")
    async def providers_view():
        return {"providers": s.providers}

    @app.post("/api/agent/buy-external")
    async def buy_external(request: Request, body: dict):
        """Buy from an external kaspa402 provider listed in PROVIDERS (e.g. examples/provider_whales.py /whales)."""
        if (d := admin_denied(request)):
            return d
        url = (body or {}).get("url") or ""
        if not s.providers or not any(url.startswith(p + "/") for p in s.providers):
            return JSONResponse({"error": "provider_not_allowed", "providers": s.providers}, status_code=400)
        try:
            data, info = await sk.agent.buy_external(url)
        except Exception as e:  # budget, payment rejected, guard
            return JSONResponse({"error": str(e)[:200]}, status_code=402)
        return {"data": data, "pay": info}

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

    def menu_items():
        items = [{"name": "ticker", "path": "/signal/ticker", "kas": 0, "description": "Prix et tendance (gratuit)"}]
        descr = {"orderbook": "Signal carnet d'ordres", "volatility": "Signal volatilite",
                 "sentiment": "Sentiment des titres crypto", "brief": "Brief complet: marche, chaine, sentiment, signal fusionne",
                 "funding": "Funding rate + open interest du perpetuel KAS (Bybit/Binance), explique en francais"}
        for n in srv.PAID_ALL:
            pi = srv.price_info(s, n, sk.collectors)
            it = {"name": n, "path": srv.route(n), "kas": pi["kas"], "description": descr[n]}
            if pi["mode"] == "dynamic":
                it.update(price_mode="dynamic", base_kas=pi["base_kas"], fresh=pi["fresh"])
            items.append(it)
        return items

    async def price_now():
        candles, _ = await sk.market.candles()
        return candles[-1]["c"]

    TR_TTL_S = 30.0

    async def track_record():
        """Cached view: reused for 30 s while nothing changed (store.seq); confirmed anchor txs are never re-fetched."""
        async with sk.tr_lock:
            seq, resp, t0 = sk.tr_resp
            if resp is not None and seq == sk.store.seq and time.monotonic() - t0 < TR_TTL_S:
                return resp
            seq = sk.store.seq
            p = await price_now()
            resp = await tr.verify_track_record(sk.store, sk.chain, pnl=sk.broker.snapshot(p, p), tx_cache=sk.tr_tx)
            sk.tr_resp = (seq, resp, time.monotonic())
            return resp

    @app.get("/api/kaspa/features")
    async def kaspa_feat():
        """Free, read-only Kaspa network features (mock fixture offline; mainnet REST read-only in live mode)."""
        f = await asyncio.to_thread(kaspa_features, s.mode == "mock")
        v = f.get("values", {})
        mock = f.get("mode") != "live"
        daa = f.get("daa")
        if daa is None and mock:        # mock/fixture: a counter at the nominal 10 blocks/s (clearly labelled mock)
            daa = DAA_MOCK_START + int((time.time() - T_START) * 10)
        return {**f, "mock": mock, "ts": int(f.get("timestamp") or time.time()), "daa": daa,
                "bps": v.get("bps"), "fee_sompi_per_gram": {"priority": v.get("fee_priority_sompi_per_gram"),
                                                             "normal": v.get("fee_normal_sompi_per_gram")},
                "hashrate_hs": v.get("hashrate_hs")}

    @app.get("/api/wallet")
    async def wallet():
        """PUBLIC wallet data only: addresses, balances, UTXOs. Never a key."""
        bal, st1 = await sk.bal_cache.peek(wait=1.5)
        utxos, st2 = await sk.utxo_cache.peek(wait=1.5)
        utxos = utxos or []
        return {"stale": st1 or st2, "mock": s.mode != "testnet", "network": "kaspa-testnet-10", "agent_addr": s.agent_addr,
                "server_addr": s.server_addr, "balance_kas": None if bal is None else bal / SOMPI, "server_balance_kas": None,
                "agent_addr_fictive": is_mock_addr(s.agent_addr), "server_addr_fictive": is_mock_addr(s.server_addr),
                "utxo_count": len(utxos), "utxos": utxos, "faucet_url": FAUCET_URL, "faucet_url_status": "to-confirm"}

    @app.get("/api/vault")
    async def vault_view():
        """READ-ONLY human<->AI mandate: summary + on-chain check. No grant/revoke here (the vault key stays in the CLI)."""
        store = vlt.Store()
        out = vlt.summary(store)
        if not out.get("policy"):
            return {"state": "NO_GRANT", "label": "AUCUN MANDAT", "badge": "AUCUN MANDAT", "active": False}
        try:
            v = await vlt.verify(sk.chain, store)
        except Exception as e:  # noqa: BLE001  (indexer down: the summary is still useful)
            v = {"state": "PENDING", "label": "EN ATTENTE d'indexation", "error": str(e)[:120]}
        badge = ("MANDAT ALTÉRÉ" if v.get("state") == "ALTERED" else "MANDAT RÉVOQUÉ" if out.get("revoked")
                 else v.get("label") or "EN ATTENTE")
        return {**out, **v, "badge": badge, "mock": s.mode != "testnet"}

    @app.get("/api/trackrecord")
    async def trackrecord_view():
        return await track_record()

    @app.get("/api/trackrecord/tamper-demo")
    async def trackrecord_tamper():
        """Read-only: tampers an in-memory COPY of a decision and shows VALID -> TAMPERED. The real log is untouched."""
        return await tr.tamper_demo(sk.store, sk.chain)

    @app.get("/api/x402/menu")
    async def x402_menu():
        items = menu_items()
        return {"network": "kaspa-testnet-10", "payTo": s.server_addr, "items": items,
                "headers": {"ours": "X-PAYMENT (txid or base64 {txid,request_id})",
                            "upstream_v2": "PAYMENT-SIGNATURE accepted in legacy shape only; native settlement not implemented"},
                "challenge_headers": ["payment-required (x402 v1 body)", "payment-required-v2 (kaspa-x402 shape)"]}

    @app.post("/api/x402/buy")
    async def x402_buy(request: Request, body: dict):
        if (d := admin_denied(request)):
            return d
        name = (body or {}).get("name")
        if name not in srv.PAID_ALL:
            return JSONResponse({"error": "unknown_or_free_signal", "paid": list(srv.PAID_ALL)}, status_code=400)
        try:
            sig, info = await sk.agent.buy(name)
        except Exception as e:  # budget, payment rejected, network guard
            msg = str(e)[:200]
            return JSONResponse({"ok": False, "error": msg}, status_code=409 if "budget" in msg else 502)
        return {"ok": True, "name": name, "txid": info["txid"], "request_id": info["request_id"],
                "kas": info["sompi"] / SOMPI, "mode": "real" if s.mode == "testnet" else "mock",
                "total_ms": info["total_ms"], "unlock_ms": info["unlock_ms"], "url": info["url"], "signal": sig,
                "challenge": {"status": 402, "request_id": info["request_id"], "price_kas": info["sompi"] / SOMPI,
                              "payTo": info.get("payTo"), "resource": srv.route(name),
                              "challenge_ms": info.get("challenge_ms")},
                "pay_ms": info.get("pay_ms")}

    @app.get("/api/integrations")
    async def integrations():
        return {"mcp": {"tools": len(MCP_TOOLS), "names": MCP_TOOLS, "transport": "stdio|streamable-http",
                        "command": "./run.sh mcp"},
                "adk": {"agent": "sesame_k_trader", "model": "gemini-2.5-flash", "command": "./run.sh adk-demo",
                        "key_present": bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))}}

    @app.get("/.well-known/agent.json")
    async def agent_card(request: Request):
        """Agent card: identity = Kaspa testnet address; x402 endpoints and prices; MCP; verifiable track-record stats."""
        try:
            stats = (await track_record())["summary"]
        except Exception:  # noqa: BLE001
            stats = None
        base = str(request.base_url).rstrip("/")
        return {"name": "SESAME-K", "version": "0.1.0", "network": "kaspa-testnet-10", "paper_only": True,
                "description": "Agent de trading papier qui achete ses signaux en micropaiements Kaspa (x402) et dont chaque decision est ancree on-chain.",
                "address": s.agent_addr, "mock": s.mode != "testnet",
                "payment": {"scheme": "x402", "network": "kaspa-testnet-10", "asset": "KAS", "payTo": s.server_addr,
                            "menu": "/api/x402/menu", "headers": ["X-PAYMENT", "PAYMENT-SIGNATURE (legacy shape)"],
                            "endpoints": [{"path": i["path"], "kas": i["kas"]} for i in menu_items()]},
                "mcp": {"tools": MCP_TOOLS, "transport": "stdio|streamable-http", "command": "./run.sh mcp"},
                "skills": [{"name": n} for n in ("get_price_menu", "buy_signal", "get_track_record", "get_kaspa_network")],
                "trackrecord": {"endpoint": "/api/trackrecord", "summary": stats},
                "site": f"{base}/site/"}

    @app.get("/site-media/{name}", include_in_schema=False)
    async def site_media(name: str):
        """Read-only media for the site: exact whitelist, no path is ever built from user input."""
        from fastapi.responses import FileResponse
        ent = SITE_MEDIA.get(name)
        f = PITCH / ent[0] if ent else None
        if not ent or not f.is_file():
            return JSONResponse({"error": "not_found"}, status_code=404)
        return FileResponse(f, media_type=ent[1], headers={"Cache-Control": "public, max-age=300"})

    @app.get("/site", include_in_schema=False)
    async def site_redirect():
        return RedirectResponse("/site/")

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return (STATIC / "dashboard.html").read_text()

    from fastapi.staticfiles import StaticFiles      # mounted last: API routes win
    if WEB.is_dir():
        app.mount("/site", StaticFiles(directory=WEB, html=True), name="site")
    return app


app = create_app()   # SystemExit if the network guard refuses the configuration
