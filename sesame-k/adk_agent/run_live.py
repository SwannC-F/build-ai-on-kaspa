"""Real ADK run: scripted 3-turn conversation through ADK's Runner with real MCP tool execution (KASPA_MODE=mock default).

Model: Gemini if GEMINI_API_KEY/GOOGLE_API_KEY is set, else local Ollama (qwen2.5:1.5b). Trace -> pitch/adk-trace-<HHMM>.log.
Run from sesame-k/:  ./run.sh adk-live
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("KASPA_MODE", "mock")
os.environ.setdefault("SESAMEK_URL", "none")  # in-process mock backend, offline, no server to start

TURNS = [
    "Quel est le menu des signaux et leurs prix ?",
    "Achète le brief si ça vaut le coût, sinon explique pourquoi.",
    "Vérifie le track record.",
]
TURN_TIMEOUT = float(os.environ.get("ADK_TURN_TIMEOUT", "90"))


def scrub(text: str, extra: list[str] | None = None) -> str:
    """Remove secrets: env secret values, key-like tokens, long hex (private keys)."""
    for k, v in os.environ.items():
        if v and len(v) >= 8 and re.search(r"KEY|TOKEN|SECRET|PASS|MNEMONIC|PRIVATE", k, re.I):
            text = text.replace(v, "[REDACTED]")
    text = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[REDACTED]", text)
    text = re.sub(r"(?i)(private[_ ]?key|secret|token|api[_ ]?key)(\"?\s*[:=]\s*\"?)[^\s\",}]{8,}", r"\1\2[REDACTED]", text)
    return text


def short(x, n=300) -> str:
    s = json.dumps(x, ensure_ascii=False, default=str) if not isinstance(x, str) else x
    return s if len(s) <= n else s[:n] + f"... (+{len(s) - n} chars)"


async def main() -> int:
    from adk_agent.agent import MODEL_LABEL, root_agent, sesame_k_mcp
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    lines: list[str] = []

    def out(s: str = "") -> None:
        print(s, flush=True)
        lines.append(s)

    out(f"# SESAME-K ADK live run  {time.strftime('%Y-%m-%d %H:%M:%S')}  KASPA_MODE={os.environ['KASPA_MODE']}")
    out(f"# model: {MODEL_LABEL}")
    runner = InMemoryRunner(agent=root_agent, app_name="sesame_k")
    session = await runner.session_service.create_session(app_name="sesame_k", user_id="live")
    stats = []
    try:
        for i, text in enumerate(TURNS, 1):
            out(f"\n=== turn {i} ===\nuser: {text}")
            calls, final, err = [], "", None
            t0 = time.time()

            async def run_turn():
                nonlocal final, err
                msg = types.Content(role="user", parts=[types.Part(text=text)])
                async for ev in runner.run_async(user_id="live", session_id=session.id, new_message=msg):
                    if ev.error_message:
                        err = f"{ev.error_code}: {ev.error_message}"
                    for p in (ev.content.parts if ev.content and ev.content.parts else []):
                        if p.function_call:
                            calls.append(p.function_call.name)
                            out(f"  [tool call] {p.function_call.name}({short(dict(p.function_call.args or {}), 200)})")
                        elif p.function_response:
                            out(f"  [tool result] {p.function_response.name} -> {short(p.function_response.response)}")
                        elif p.text and ev.is_final_response():
                            final += p.text
            try:
                await asyncio.wait_for(run_turn(), TURN_TIMEOUT)
            except asyncio.TimeoutError:
                err = f"TIMEOUT after {TURN_TIMEOUT:.0f}s"
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
            out(f"  agent: {final.strip() or '(no final text)'}")
            if err:
                out(f"  ERROR: {err}")
            dt = time.time() - t0
            out(f"  ({dt:.1f}s, {len(calls)} tool call(s))")
            stats.append({"turn": i, "tools": calls, "final": bool(final.strip()), "error": err, "s": round(dt, 1)})
    finally:
        await sesame_k_mcp.close()

    called = sum(1 for s in stats if s["tools"])
    out(f"\n# summary: {called}/{len(TURNS)} turns called a tool; {sum(1 for s in stats if s['final'])}/{len(TURNS)} produced a final text; "
        f"errors: {sum(1 for s in stats if s['error'])}")
    for s in stats:
        out(f"#  turn {s['turn']}: tools={s['tools']} final={s['final']} {s['s']}s" + (f" ERROR={s['error']}" if s["error"] else ""))
    path = ROOT / "pitch" / f"adk-trace-{time.strftime('%H%M')}.log"
    path.write_text(scrub("\n".join(lines)) + "\n")
    print(f"trace saved: {path.relative_to(ROOT)}")
    return 0 if called else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
