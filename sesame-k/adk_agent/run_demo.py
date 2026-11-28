"""Scripted 3-turn demo. Without an API key: lists the MCP tools loaded by ADK and exits 0 (no LLM call).

Run from sesame-k/:  .venv/bin/python -m adk_agent.run_demo
"""
from __future__ import annotations

import asyncio
import os
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SESAMEK_URL", "none")  # demo: in-process mock backend, fully offline

from adk_agent.agent import root_agent, sesame_k_mcp  # noqa: E402

TURNS = [
    "Show your portfolio and the price menu. Which signals are worth buying on your budget, and why?",
    "Buy the signals you chose, then run one paper trading step and explain the decision.",
    "Anchor your track record and verify the decision you just made.",
]


def has_key() -> bool:
    return bool(os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY"))


async def list_tools() -> list[str]:
    tools = await sesame_k_mcp.get_tools()
    return [t.name for t in tools]


async def converse() -> None:
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    runner = InMemoryRunner(agent=root_agent, app_name="sesame_k")
    session = await runner.session_service.create_session(app_name="sesame_k", user_id="demo")
    for i, text in enumerate(TURNS, 1):
        print(f"\n--- turn {i} --- user: {text}")
        msg = types.Content(role="user", parts=[types.Part(text=text)])
        async for ev in runner.run_async(user_id="demo", session_id=session.id, new_message=msg):
            for p in (ev.content.parts if ev.content and ev.content.parts else []):
                if p.function_call:
                    print(f"[tool call] {p.function_call.name}({dict(p.function_call.args or {})})")
                elif p.function_response:
                    print(f"[tool result] {p.function_response.name}")
                elif p.text and ev.is_final_response():
                    print(f"agent: {p.text}")


async def main() -> int:
    try:
        names = await list_tools()
        print(f"ADK loaded {len(names)} MCP tools from sesamek.mcp_server: {', '.join(names)}")
        if not has_key():
            print("\nNo GEMINI_API_KEY / GOOGLE_API_KEY set: skipping the LLM conversation (wiring proven above).")
            print("Set one in the environment or in sesame-k/.env (gitignored), then rerun for the 3-turn demo.")
            return 0
        await converse()
        return 0
    finally:
        await sesame_k_mcp.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
