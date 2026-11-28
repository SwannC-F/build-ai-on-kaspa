"""MCP server tests: official SDK in-memory client, mock mode, no network, in-process app."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mcp.shared.memory import create_connected_server_and_client_session as connect  # noqa: E402

from sesamek import mcp_server as M  # noqa: E402

ENV = {"KASPA_MODE": "mock", "SESAMEK_URL": "none", "DB_PATH": ":memory:", "KASPA_PRIVKEY": "", "COLLECT": "0"}
TOOLS = {"get_price_menu", "buy_signal", "get_market_brief", "run_trading_step", "verify_decision",
         "anchor_now", "get_portfolio", "wallet_status", "get_track_record", "get_kaspa_network"}


def run_session(fn, **over):
    """Open a fresh in-process backend (isolated env, no .env) and an in-memory MCP client, run fn(client, backend)."""
    async def go():
        env = {**ENV, **over}
        import sesamek.config as C
        orig = C.read_env_file
        C.read_env_file = lambda path=None: {}            # never read the real .env in tests
        try:
            b = await M.open_backend(env)
            try:
                async with connect(M.create_server(b)._mcp_server) as client:
                    return await fn(client, b)
            finally:
                await b.close()
        finally:
            C.read_env_file = orig
    return asyncio.run(go())


async def call(client, tool, **args):
    r = await client.call_tool(tool, args)
    assert r.content and r.content[0].type == "text"
    data = json.loads(r.content[0].text)
    if r.structuredContent is not None:
        assert r.structuredContent == data or r.structuredContent.get("result") == data
    return data, r.isError


def test_list_tools_and_schemas():
    async def fn(client, b):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert set(tools) == TOOLS
        for t in tools.values():
            assert t.description and len(t.description) > 40
            assert t.inputSchema["type"] == "object"
        assert tools["buy_signal"].inputSchema["required"] == ["name"]
        assert set(tools["buy_signal"].inputSchema["properties"]["name"]["enum"]) == {
            "orderbook", "volatility", "sentiment", "brief", "funding"}
        assert tools["verify_decision"].inputSchema["required"] == ["decision_id"]
        for n in TOOLS - {"buy_signal", "verify_decision"}:
            assert not tools[n].inputSchema.get("required")
    run_session(fn)


def test_price_menu():
    async def fn(client, b):
        d, err = await call(client, "get_price_menu")
        assert not err and d["ok"] and d["mode"] == "mock"
        prices = {p["name"]: p["price_kas"] for p in d["paid"]}
        assert prices["sentiment"] == 0.2 and prices["brief"] == 0.25
        assert prices["orderbook"] == 0.2 and prices["volatility"] == 0.3
        assert "ticker" in d["free"] and d["pay_to"].startswith("kaspatest:")
    run_session(fn)


@pytest.mark.parametrize("name,price", [("orderbook", 0.2), ("volatility", 0.3), ("sentiment", 0.2), ("brief", 0.25)])
def test_buy_signal_full_flow(name, price):
    async def fn(client, b):
        d, err = await call(client, "buy_signal", name=name)
        assert not err and d["ok"], d
        assert d["txid"].startswith("mock_") and d["explorer_url"] is None
        assert d["price_kas"] == pytest.approx(price) and d["latency_ms"] >= 0 and d["signal"]
        p, _ = await call(client, "get_portfolio")
        assert p["spent_kas_total"] == pytest.approx(price)
    run_session(fn)


def test_buy_signal_rejects_unknown_name():
    async def fn(client, b):
        r = await client.call_tool("buy_signal", {"name": "mainnet_secrets"})
        assert r.isError
    run_session(fn)


def test_market_brief():
    async def fn(client, b):
        d, err = await call(client, "get_market_brief")
        assert not err and d["ok"], d
        assert d["fused_signal"]["action"] in ("BUY", "SELL", "HOLD")
        assert isinstance(d["explanation"], str) and d["explanation"]
        assert d["payment"]["txid"].startswith("mock_") and d["payment"]["price_kas"] == pytest.approx(0.25)
        assert "news" in d["brief"]
    run_session(fn)


def test_trading_step_verify_anchor():
    async def fn(client, b):
        d, err = await call(client, "run_trading_step")
        assert not err and d["ok"], d
        did = d["decision"]["id"]
        assert d["decision"]["action"] in ("BUY", "SELL", "HOLD") and len(d["hash"]) == 64
        v, _ = await call(client, "verify_decision", decision_id=did)
        assert v["ok"] and v["match"] is False and v["reason"] == "not_anchored_yet"
        a, _ = await call(client, "anchor_now")
        assert a["ok"] and a["n"] == 1 and len(a["root"]) == 64 and a["txid"].startswith("mock_")
        v, _ = await call(client, "verify_decision", decision_id=did)
        assert v["match"] is True and v["anchored"] is True and v["reason"] is None
        p, _ = await call(client, "get_portfolio")
        assert p["recent_decisions"][0] == {"id": did, "action": d["decision"]["action"],
                                            "price": d["decision"]["price"], "anchored": True}
        assert p["anchored_batches"] == 1
    run_session(fn)


def test_anchor_nothing_pending_and_unknown_decision():
    async def fn(client, b):
        a, _ = await call(client, "anchor_now")
        assert a["ok"] is False and "nothing to anchor" in a["error"]
        v, _ = await call(client, "verify_decision", decision_id="d_0_0")
        assert v["match"] is False and v["reason"] == "unknown_decision"
        bad, _ = await call(client, "verify_decision", decision_id="../x")
        assert bad["ok"] is False and bad["error"] == "invalid_decision_id"
    run_session(fn)


def test_portfolio_and_wallet_never_leak_key():
    async def fn(client, b):
        p, _ = await call(client, "get_portfolio")
        assert p["ok"] and p["paper_only"] and p["mode"] == "mock"
        assert p["budget_cap_kas_per_hour"] == 20.0 and p["budget_left_kas"] == 20.0
        assert {"cash", "qty"} <= set(p["pnl"]) or p["pnl"]
        w, _ = await call(client, "wallet_status")
        assert w["ok"] and w["network"] == "kaspa-testnet-10" and w["mode"] == "mock"
        assert w["address"].startswith("kaspatest:") and w["balance_kas"] > 0 and w["server"] == "in-process"
        assert not any("priv" in k.lower() or "secret" in k.lower() for k in w)
    run_session(fn, KASPA_PRIVKEY="deadbeef" * 8)


def test_budget_cap_respected():
    async def fn(client, b):
        d, _ = await call(client, "buy_signal", name="orderbook")          # 0.2 KAS
        assert d["ok"]
        d, err = await call(client, "buy_signal", name="volatility")        # 0.3 KAS > 0.25 left
        assert d["ok"] is False and "budget" in d["error"]
        p, _ = await call(client, "get_portfolio")
        assert p["spent_kas_total"] == pytest.approx(0.2) and p["budget_left_kas"] == pytest.approx(0.05)
    run_session(fn, MAX_KAS_PER_HOUR="0.25")


def test_admin_token_header_is_sent_in_process():
    async def fn(client, b):
        assert b.client.headers["x-admin-token"] == "s3cret"
        d, _ = await call(client, "run_trading_step")
        assert d["ok"], d
    run_session(fn, ADMIN_TOKEN="s3cret")


def test_spend_guard_testnet_requires_admin_token():
    class Dummy(M.Backend):
        pass
    from sesamek.config import Settings
    s = Settings(); s.mode = "testnet"; s.admin_token = ""
    b = Dummy(s, None, None, None, False, None)
    assert b.spend_guard()["error"] == "admin_token_not_configured"
    s.admin_token = "x"
    assert b.spend_guard() is None


def test_unreachable_url_falls_back_in_process():
    async def go():
        import sesamek.config as C
        C.read_env_file, orig = (lambda path=None: {}), C.read_env_file
        try:
            b = await M.open_backend({**ENV, "SESAMEK_URL": "http://127.0.0.1:9"})
            assert not b.remote and b.mode == "mock"
            await b.close()
        finally:
            C.read_env_file = orig
    asyncio.run(go())


def test_http_binds_loopback_only():
    s = M.create_server(None)
    assert s.settings.host == "127.0.0.1" and s.settings.port == 8765
