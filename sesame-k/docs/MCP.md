# SESAME-K as an MCP server

Any MCP client (Claude Code, Claude Desktop, Google ADK, ...) can use the SESAME-K agent as tools.
Official Python SDK (`mcp` 1.x, FastMCP; pinned `<2` because 2.x renamed FastMCP). TESTNET-10 only, paper trading only, never mainnet.

```
.venv/bin/python -m sesamek.mcp_server                       # stdio (default)
.venv/bin/python -m sesamek.mcp_server --http --port 8765    # streamable HTTP, bound to 127.0.0.1 only, endpoint http://127.0.0.1:8765/mcp
```

## Tools (JSON results, `ok: false` + `error` on failure)

| Tool | Params | Spends | Does |
|---|---|---|---|
| `get_price_menu()` | - | no | prices of every paid signal (`/signal/orderbook` 0.2, `/signal/volatility` 0.3, `/v1/sentiment` 0.01, `/v1/brief` 0.05 KAS), free ones, pay-to address |
| `buy_signal(name)` | `name`: orderbook / volatility / sentiment / brief | yes | full x402 flow as the agent: 402, pay KAS, retry with txid, signal; returns signal, txid, latency_ms, unlock_ms, explorer_url |
| `get_market_brief()` | - | 0.05 KAS | buys `/v1/brief`; returns brief, fused signal, explanation, payment |
| `run_trading_step()` | - | yes | one agent cycle (choose, pay, decide, paper trade, hash); returns the decision |
| `verify_decision(decision_id)` | `decision_id`: str | no | re-hash + merkle proof + on-chain payload check; `not_anchored_yet` until `anchor_now` |
| `anchor_now()` | - | tiny fee | anchors the merkle root of pending decisions |
| `get_portfolio()` | - | no | paper PnL, KAS spent (total / last hour), budget cap and left, recent decisions |
| `wallet_status()` | - | no | network, mode, public address, balance; never the key |

## How it connects to the app

`SESAMEK_URL` (default `http://127.0.0.1:8402`) is probed on first tool call:

1. A SESAME-K server answers there **in real testnet-10 mode** and this process has the wallet in `.env`: all tools use that server over HTTP
   (decisions, anchors, verification live there). Payments for `buy_signal` / `get_market_brief` are signed here with the `.env` wallet.
2. Otherwise (nothing there, a mock server, or `SESAMEK_URL=none`): an **in-process app** runs inside the MCP process, mock chain,
   fully offline, rules LLM, synthetic/fixture market. State lives as long as the MCP process. A mock server is deliberately not reused:
   its in-memory chain cannot be paid from another process.

Why: in-process mock needs no setup and is deterministic for demos and tests; real mode needs the shared ledger of the running server.
Everything goes through the app's own code (`Agent.buy/cycle`, `/api/state`, `/api/verify`, `/api/anchor`), no logic is duplicated.

## Safety

- Budget cap `MAX_KAS_PER_HOUR` (default 20) is enforced by `Agent.buy`; in remote mode the server's spend is checked too.
- Testnet mode: spending tools refuse unless `ADMIN_TOKEN` is set; it is sent as `X-Admin-Token` to the server. Mock mode is open (spends nothing).
- `kaspa:` (mainnet) addresses are refused by the app guard. The key is never returned by any tool and never logged.
- HTTP transport binds 127.0.0.1 only and has no auth: do not expose it (no port forward, no reverse proxy).
- Stdout is reserved for the protocol; logs go to stderr.

## Claude Code

```
claude mcp add sesame-k -- /home/mikael/Documents/build-ai-on-kaspa/sesame-k/.venv/bin/python -m sesamek.mcp_server
```
Run it from `sesame-k/` or add `--env`/cwd as needed (the package is found from the working directory; for another cwd use
`claude mcp add sesame-k -e PYTHONPATH=/home/mikael/Documents/build-ai-on-kaspa/sesame-k -- <same command>`).
Then `/mcp` lists 8 tools. HTTP variant: start `--http --port 8765`, then `claude mcp add --transport http sesame-k http://127.0.0.1:8765/mcp`.

## Google ADK

```python
from google.adk.agents import LlmAgent
from google.adk.tools.mcp_tool.mcp_toolset import MCPToolset, StdioConnectionParams
from mcp import StdioServerParameters

ROOT = "/home/mikael/Documents/build-ai-on-kaspa/sesame-k"
sesame = MCPToolset(connection_params=StdioConnectionParams(
    server_params=StdioServerParameters(
        command=f"{ROOT}/.venv/bin/python", args=["-m", "sesamek.mcp_server"],
        env={"PYTHONPATH": ROOT, "SESAMEK_URL": "none"}),   # none = in-process mock
    timeout=30))
agent = LlmAgent(model="gemini-2.5-flash", name="trader", instruction="Use the SESAME-K tools. Paper only.", tools=[sesame])
```
(ADK API shown from its documented shape; ADK is not installed in this venv, so this snippet is untested here.)
Streamable HTTP: `StreamableHTTPConnectionParams(url="http://127.0.0.1:8765/mcp")`.

## Tests

`.venv/bin/python -m pytest -q tests/test_mcp.py`: in-memory MCP client, mock mode, no network: tool list and schemas, every tool,
budget cap, admin-token header, mock-server/unreachable fallback, loopback bind.
