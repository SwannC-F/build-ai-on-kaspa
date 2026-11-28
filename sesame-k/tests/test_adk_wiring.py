"""ADK wiring: no network, no LLM. Skips if google-adk is not installed."""
import asyncio
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("google.adk")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

EXPECTED = {"get_price_menu", "buy_signal", "get_market_brief", "run_trading_step",
            "verify_decision", "anchor_now", "get_portfolio", "wallet_status",
            "get_track_record", "get_kaspa_network"}


def test_root_agent_builds():
    os.environ["SESAMEK_URL"] = "none"
    from adk_agent.agent import root_agent
    assert root_agent.name == "sesame_k_trader"
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        assert root_agent.model == "gemini-2.5-flash"
    else:  # no key: local Ollama model class (adk_agent/ollama_llm.py)
        assert root_agent.model.model.startswith("ollama/")
    assert "TESTNET-10" in root_agent.instruction and "PAPER" in root_agent.instruction
    assert len(root_agent.tools) == 1


def test_mcp_toolset_exposes_sesamek_tools():
    os.environ["SESAMEK_URL"] = "none"
    from adk_agent.agent import sesame_k_mcp

    async def go():
        try:
            return {t.name for t in await sesame_k_mcp.get_tools()}
        finally:
            await sesame_k_mcp.close()

    assert asyncio.run(go()) == EXPECTED
