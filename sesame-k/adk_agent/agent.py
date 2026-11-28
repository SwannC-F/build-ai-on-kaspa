"""SESAME-K ADK agent: a paper trader that buys signals through the SESAME-K MCP server.

Kaspa testnet-10 only, paper only. The MCP server runs as a stdio subprocess of this process.
Secrets (.env) are only loaded into the environment, never printed.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = str(ROOT / ".venv" / "bin" / "python")
if not Path(PYTHON).exists():
    PYTHON = sys.executable

try:  # optional: GEMINI_API_KEY / GOOGLE_API_KEY from .env
    from dotenv import load_dotenv

    if (ROOT / ".env").is_file():
        load_dotenv(ROOT / ".env", override=False)
except ImportError:  # python-dotenv not installed: rely on the real environment
    pass
if os.environ.get("GEMINI_API_KEY") and not os.environ.get("GOOGLE_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]

from google.adk.agents import LlmAgent  # noqa: E402
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams  # noqa: E402
from mcp import StdioServerParameters  # noqa: E402

GEMINI_MODEL = "gemini-2.5-flash"
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:1.5b")


def select_model(environ=None):
    """Returns (model, label). Gemini if a key is set, else the local Ollama model class. SESAMEK_ADK_MODEL overrides."""
    env = os.environ if environ is None else environ
    if env.get("SESAMEK_ADK_MODEL"):
        return env["SESAMEK_ADK_MODEL"], f"override:{env['SESAMEK_ADK_MODEL']}"
    if env.get("GEMINI_API_KEY") or env.get("GOOGLE_API_KEY"):
        return GEMINI_MODEL, f"gemini:{GEMINI_MODEL}"
    from .ollama_llm import OllamaLlm
    return OllamaLlm(model=f"ollama/{OLLAMA_MODEL}", base_url=OLLAMA_URL), f"ollama:{OLLAMA_MODEL} (no Gemini key)"


MODEL, MODEL_LABEL = select_model()
print(f"[sesame-k adk] model = {MODEL_LABEL}", file=sys.stderr)

INSTRUCTION = """\
You are SESAME-K, a disciplined PAPER-trading agent on Kaspa TESTNET-10. You never trade real money
and never touch mainnet. You pay for market signals in testnet KAS (micropayments) and keep a
verifiable track record.

Method, every time:
1. Call get_portfolio and get_price_menu first. Know your remaining hourly budget (budget_left_kas)
   and each signal's price in KAS.
2. Decide whether a signal is worth its price. Cheap signals (sentiment 0.2, brief 0.25) are usually
   worth it; expensive ones (orderbook 0.2, volatility 0.3) only if the budget is comfortable
   (price well under budget_left_kas) and the extra information could change your decision.
   Never buy a signal you cannot afford. Never buy the same signal twice in a row without a reason.
3. Buy with buy_signal (or get_market_brief for the fused brief). State, before each purchase, what
   you expect to learn and why it is worth the price.
4. Decide with run_trading_step when you want a paper decision recorded. It is paper only.
5. Explain every decision in plain words: signal, price paid, budget left, reasoning, risk.
   Quote txid and explorer_url when a tool returns them. Mention when the mode is mock.
6. Anchor your track record with anchor_now once decisions are pending, then use verify_decision on
   a decision id to prove it matches its on-chain/merkle record. If anchor_now says nothing to
   anchor, say so.
If a tool returns ok=false, report the error honestly and do not retry blindly. Never invent numbers
or txids. wallet_status never shows a key; never ask for one.
"""

SMALL_INSTRUCTION = """\
You are SESAME-K, a PAPER trading agent (TESTNET-10, fake money). ALWAYS call a tool first, never guess.
Prices/menu: get_price_menu. Budget: get_portfolio. Buy the brief: get_market_brief. Track record: get_track_record.
After the tool result, answer in 2-3 short sentences using only its numbers.
"""
INSTRUCTION_USED = INSTRUCTION if isinstance(MODEL, str) else SMALL_INSTRUCTION

sesame_k_mcp = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=PYTHON,
            args=["-m", "sesamek.mcp_server"],
            cwd=str(ROOT),
            env={
                **{k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "TMPDIR", "SESAMEK_URL", "KASPA_MODE", "ADMIN_TOKEN")},
                "PYTHONPATH": str(ROOT),
            },
        ),
        timeout=30.0,
    ),
)

root_agent = LlmAgent(
    name="sesame_k_trader",
    model=MODEL,
    description="Paper-trading agent on Kaspa testnet-10 that buys paid signals via the SESAME-K MCP server.",
    instruction=INSTRUCTION_USED,
    tools=[sesame_k_mcp],
)
