"""SESAME-K as an MCP server: any MCP client (Claude, Google ADK, ...) gets the agent as tools.

    python -m sesamek.mcp_server                      # stdio (default)
    python -m sesamek.mcp_server --http --port 8765   # streamable HTTP, 127.0.0.1 only, endpoint /mcp

How it connects to the app (one rule, see docs/MCP.md):
  * SESAMEK_URL (default http://127.0.0.1:8402) is probed at first use. If a SESAME-K server answers there AND runs in
    real testnet-10 mode, every tool talks to it over HTTP (state, steps, anchors, verification live in that server;
    x402 payments are signed by the wallet in this process' .env).
  * Otherwise (nothing there, a mock server there, or SESAMEK_URL=none) an in-process app runs in the MCP process
    (mock chain by default, fully offline, state lives as long as the MCP process). A mock server is NOT reused:
    its in-memory mock chain cannot be paid from another process.
Hard rules inherited from the app: TESTNET-10 only, paper trading only, `kaspa:` addresses refused, key never exposed.
Spending tools follow the app: budget cap MAX_KAS_PER_HOUR, and in testnet mode ADMIN_TOKEN must be configured (sent as
X-Admin-Token to the server, checked locally for payments).
Never print to stdout here (stdio transport): logging goes to stderr.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from typing import Any, Literal

import httpx
from mcp.server.fastmcp import FastMCP

DEFAULT_URL = "http://127.0.0.1:8402"
SignalName = Literal["orderbook", "volatility", "sentiment", "brief", "funding"]


def _log(msg: str) -> None:
    print(f"[sesamek-mcp] {msg}", file=sys.stderr, flush=True)


class Backend:
    """Everything the tools need: an httpx client onto the SESAME-K HTTP API, the Agent (x402 buyer), settings."""

    def __init__(self, s, client, agent, sk, remote: bool, url: str | None):
        self.s, self.client, self.agent, self.sk, self.remote, self.url = s, client, agent, sk, remote, url

    @property
    def mode(self) -> str:
        return "real" if self.s.mode == "testnet" else "mock"

    def spend_guard(self) -> dict | None:
        """Same rule as the app's admin_denied, for payments signed in this process."""
        if self.s.mode == "testnet" and not self.s.admin_token:
            return {"error": "admin_token_not_configured",
                    "hint": "set ADMIN_TOKEN in .env to use spending tools in testnet mode"}
        return None

    async def call(self, method: str, path: str, **kw) -> tuple[int, Any]:
        try:
            r = await self.client.request(method, path, **kw)
        except httpx.HTTPError as e:
            return 0, {"error": "server_unreachable", "detail": str(e)[:200]}
        try:
            body = r.json()
        except ValueError:
            body = {"error": "non_json_response", "status": r.status_code}
        return r.status_code, body

    async def close(self) -> None:
        await self.client.aclose()
        await self.sk.chain.close()


def _settings(environ: dict | None = None):
    from .config import load_settings
    env = dict(os.environ if environ is None else environ)
    # Mock mode has no business calling Gemini/Ollama or live market feeds unless the operator set them in the env.
    if env.get("KASPA_MODE", "mock").lower() == "mock":
        env.setdefault("LLM", "rules")
        env.setdefault("MARKET", "synthetic")
        env.setdefault("ANCHOR_EVERY", "0")      # anchoring is an explicit tool (anchor_now)
    return load_settings(environ=env)


async def _probe(url: str) -> str | None:
    """Returns the remote server's mode ('real'|'mock') or None if no SESAME-K answers."""
    try:
        async with httpx.AsyncClient(base_url=url, timeout=1.5) as c:
            r = await c.get("/api/mode")
            if r.status_code == 200:
                return r.json().get("mode")
    except (httpx.HTTPError, ValueError):
        pass
    return None


async def open_backend(environ: dict | None = None, url: str | None = None) -> Backend:
    from .agent import Agent
    env = dict(os.environ if environ is None else environ)
    url = url if url is not None else env.get("SESAMEK_URL", DEFAULT_URL)
    s = _settings(env)
    headers = {"X-Admin-Token": s.admin_token} if s.admin_token else {}
    if url and url.lower() not in ("none", "inprocess", "in-process"):
        rmode = await _probe(url)
        if rmode == "real" and s.mode == "testnet":
            from .app import SK
            s.db_path = ":memory:"                     # local spend bookkeeping only; the server keeps the ledger
            client = httpx.AsyncClient(base_url=url, timeout=90, headers=headers)
            sk = SK(s)
            sk.agent = Agent(sk, client)
            _log(f"connected to SESAME-K server {url} (testnet-10)")
            return Backend(s, client, sk.agent, sk, True, url)
        if rmode is not None:
            _log(f"server at {url} is {rmode} while this process is {s.mode}: using in-process app instead")
    from .app import create_app
    app = create_app(s, agent_client=None)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://sesamek.local",
                               timeout=90, headers=headers)
    sk = app.state.sk
    sk.agent = Agent(sk, client)
    _log(f"in-process SESAME-K app ({'testnet-10' if s.mode == 'testnet' else 'mock'})")
    return Backend(s, client, sk.agent, sk, False, None)


def create_server(backend: Backend | None = None, *, host: str = "127.0.0.1", port: int = 8765) -> FastMCP:
    """Build the MCP server. `backend` is injectable (tests); otherwise opened lazily on the first tool call."""
    mcp = FastMCP("sesame-k", host=host, port=port, instructions=(
        "SESAME-K: an AI trading agent that buys market signals with Kaspa TESTNET-10 micropayments (HTTP 402 / x402) "
        "and paper trades them; every decision is hashed and its merkle root anchored on-chain. Paper only, never mainnet. "
        "Start with get_price_menu, wallet_status and get_portfolio; buy_signal / get_market_brief / run_trading_step spend KAS "
        "(within the hourly budget cap)."))
    holder: dict[str, Any] = {"b": backend}
    lock = asyncio.Lock()

    async def be() -> Backend:
        async with lock:
            if holder["b"] is None:
                holder["b"] = await open_backend()
            return holder["b"]

    def err(code: str, **kw) -> dict:
        return {"ok": False, "error": code, **kw}

    def http_err(status: int, body: Any) -> dict:
        b = body if isinstance(body, dict) else {"detail": body}
        return err(b.get("error", f"http_{status}"), status=status, **{k: v for k, v in b.items() if k != "error"})

    async def pay_checks(b: Backend, price_kas: float) -> dict | None:
        if (g := b.spend_guard()):
            return {"ok": False, **g}
        if b.remote:                                       # budget lives in the server's ledger: check it too
            st, body = await b.call("GET", "/api/state")
            if st != 200:
                return http_err(st, body)
            left = b.s.max_kas_per_hour - body.get("spent_hour_kas", 0.0)
            if price_kas > left + 1e-9:
                return err("budget exhausted", budget_left_kas=round(max(left, 0.0), 6))
        return None

    @mcp.tool()
    async def get_price_menu() -> dict[str, Any]:
        """List every paid SESAME-K signal and its price in KAS (testnet-10): /signal/orderbook, /signal/volatility,
        /v1/sentiment (0.2 KAS), /v1/brief (0.25 KAS, dynamic with PRICE_MODE=dynamic) and /v1/funding (0.3 KAS). The ticker is free. Costs nothing."""
        b = await be()
        st, q = await b.call("GET", "/signal/quote")
        if st != 200:
            return http_err(st, q)
        paid = [{"name": n, "path": f"/signal/{n}", "price_kas": v["kas"]} for n, v in q["signals"].items() if v["kas"] > 0]
        paid += [{"name": n, "path": v["path"], "price_kas": v["kas"]} for n, v in q["v1"].items()]
        return {"ok": True, "network": q["network"], "currency": "KAS", "pay_to": q["payTo"],
                "free": [n for n, v in q["signals"].items() if v["kas"] == 0], "paid": paid, "mode": b.mode}

    @mcp.tool()
    async def buy_signal(name: SignalName) -> dict[str, Any]:
        """Buy one paid signal as the agent: GET -> 402 -> pay KAS on testnet-10 (or the mock chain) -> retry with the
        txid -> signal. `name` is one of orderbook (0.2 KAS), volatility (0.3), sentiment (0.2), brief (0.25), funding (0.3: KAS perp funding rate + open interest); see
        get_price_menu. Spends KAS within the hourly budget cap. Returns the signal, txid, latency and explorer url."""
        b = await be()
        from .server import price_sompi
        from .config import SOMPI
        if (e := await pay_checks(b, price_sompi(b.s, name, getattr(b.sk, "collectors", None)) / SOMPI)):
            return e
        try:
            sig, info = await b.agent.buy(name)
        except Exception as ex:       # budget exhausted, payment rejected, network guard ...
            return err(str(ex)[:300])
        return {"ok": True, "name": name, "signal": sig.get("data", sig), "txid": info["txid"],
                "price_kas": info["sompi"] / SOMPI, "latency_ms": info["total_ms"], "unlock_ms": info["unlock_ms"],
                "explorer_url": info["url"], "mode": b.mode,
                "note": "mock txid, no explorer page" if info["url"] is None else None}

    @mcp.tool()
    async def get_market_brief() -> dict[str, Any]:
        """Buy /v1/brief (0.25 KAS) and return the whole brief: headlines, sentiment, market, chain pulse, whale events,
        the fused BUY/SELL/HOLD signal and its explanation. Does not trade (use run_trading_step for that)."""
        from .server import price_kas as srv_price_kas
        b = await be()
        if (e := await pay_checks(b, srv_price_kas(b.s, "brief", getattr(b.sk, "collectors", None)))):
            return e
        try:
            sig, info = await b.agent.buy("brief")
        except Exception as ex:
            return err(str(ex)[:300])
        data = sig.get("data", sig)
        expl = data.get("explanation")
        return {"ok": True, "brief": data, "fused_signal": data.get("signal"),
                "explanation": expl.get("text") if isinstance(expl, dict) else expl,
                "payment": {"txid": info["txid"], "price_kas": info["sompi"] / 1e8, "latency_ms": info["total_ms"],
                            "explorer_url": info["url"]}, "mode": b.mode}

    @mcp.tool()
    async def run_trading_step() -> dict[str, Any]:
        """Run ONE agent cycle: read the free ticker, let the LLM/rules choose which paid signals to buy within budget,
        pay for them, decide BUY/SELL/HOLD, execute a PAPER trade and log the hashed decision. Spends KAS.
        Before every paid buy an economic gate compares expected value to price + fee (x1.5 margin) and the hourly budget;
        the output has an `econ` block (verdict BUY/SKIP/NONE, reason codes skip_ev_below_cost / skip_redundant / skip_budget /
        skip_flat_market, numbers, French message). Skipped buys are hashed into the decision too.
        Returns the decision (with its id, usable in verify_decision), hash, paper PnL and econ."""
        b = await be()
        if (g := b.spend_guard()):
            return {"ok": False, **g}
        st, body = await b.call("POST", "/api/agent/step")
        return {"ok": True, **body} if st == 200 else http_err(st, body)

    @mcp.tool()
    async def verify_decision(decision_id: str) -> dict[str, Any]:
        """Verify a logged decision: recompute its sha256, check the merkle proof against its anchored batch and compare
        with the 32-byte root in the on-chain anchor tx payload. `match` is true only when everything lines up;
        `anchored` false / reason `not_anchored_yet` means call anchor_now first. Free, read-only."""
        b = await be()
        if not decision_id or "/" in decision_id or len(decision_id) > 80:
            return err("invalid_decision_id")
        st, body = await b.call("GET", f"/api/verify/{decision_id}")
        return {"ok": True, **body} if st == 200 else http_err(st, body)

    @mcp.tool()
    async def anchor_now() -> dict[str, Any]:
        """Anchor all pending (not yet anchored) decisions: merkle root of their hashes sent in a tx payload on
        testnet-10 (or the mock chain). Returns batch id, root, txid, count and explorer url. Costs a tiny network fee;
        error `nothing to anchor` if there is no pending decision."""
        b = await be()
        if (g := b.spend_guard()):
            return {"ok": False, **g}
        st, body = await b.call("POST", "/api/anchor")
        return {"ok": True, **body} if st == 200 else http_err(st, body)

    @mcp.tool()
    async def get_portfolio() -> dict[str, Any]:
        """Paper portfolio: cash/position/equity/PnL vs the current price, KAS spent (total and last hour), the hourly
        budget cap and what is left, and the most recent decisions (id, action, anchored?). Free, read-only."""
        b = await be()
        st, s = await b.call("GET", "/api/state")
        if st != 200:
            return http_err(st, s)
        cap = b.s.max_kas_per_hour
        return {"ok": True, "mode": s["mode"], "symbol": b.s.symbol, "price": s["price"], "pnl": s["pnl"],
                "spent_kas_total": s["spent_kas"], "spent_kas_last_hour": s["spent_hour_kas"],
                "budget_cap_kas_per_hour": cap, "budget_left_kas": round(max(cap - s["spent_hour_kas"], 0.0), 8),
                "paper_only": True,
                "recent_decisions": [{"id": d["id"], "action": d["action"], "price": d["price"],
                                      "anchored": d.get("batch_id") is not None} for d in s["decisions"][:5]],
                "anchored_batches": len(s["batches"])}

    @mcp.tool()
    async def wallet_status() -> dict[str, Any]:
        """Agent wallet: network (always kaspa-testnet-10), mode (real/mock), the agent's PUBLIC address and its balance
        in KAS, plus the address that receives payments. The private key is never exposed."""
        b = await be()
        st, s = await b.call("GET", "/api/state")
        if st != 200:
            return http_err(st, s)
        return {"ok": True, "network": s["network"], "mode": s["mode"], "address": s["agent_addr"],
                "balance_kas": s["balance_kas"], "pay_to_address": s["server_addr"],
                "server": b.url or "in-process"}

    @mcp.tool()
    async def get_track_record() -> dict[str, Any]:
        """Verify the agent's track record against Kaspa: for each anchored batch recompute the merkle root from the
        decision log and compare it with the root in the on-chain anchor tx payload. Status VALID / TAMPERED /
        MISSING_ON_CHAIN per batch plus a summary (decisions verified, % verified, paper PnL). Free, read-only."""
        b = await be()
        st, body = await b.call("GET", "/api/trackrecord")
        if st != 200:
            return http_err(st, body)
        s = body.get("summary", {})
        return {"ok": True, "mode": body.get("mode", b.mode), "summary": s,
                "batches": [{k: x.get(k) for k in ("batch_id", "txid", "url", "n_decisions", "status", "reason")}
                            for x in body.get("batches", [])[:20]],
                "paper_only": True}

    @mcp.tool()
    async def get_kaspa_network() -> dict[str, Any]:
        """Kaspa network features with plain-language explanations: blocks per second, fee pressure, hashrate trend,
        tx rate and an overall health score. Mock fixture offline; read-only mainnet REST in live mode. Free."""
        b = await be()
        st, body = await b.call("GET", "/api/kaspa/features")
        if st != 200:
            return http_err(st, body)
        return {"ok": True, **{k: body.get(k) for k in ("mode", "network", "values", "explanations", "health", "stale")}}

    return mcp


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m sesamek.mcp_server", description="SESAME-K MCP server")
    p.add_argument("--http", action="store_true", help="streamable HTTP on 127.0.0.1 (default transport: stdio)")
    p.add_argument("--port", type=int, default=8765, help="HTTP port (with --http), default 8765")
    a = p.parse_args(argv)
    server = create_server(port=a.port)           # host is always 127.0.0.1
    server.run("streamable-http" if a.http else "stdio")


if __name__ == "__main__":
    main()
