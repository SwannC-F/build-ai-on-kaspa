# SESAME-K on Google ADK

`adk_agent/` is an ADK app: agent `sesame_k_trader` (gemini-2.5-flash) whose toolset is the SESAME-K MCP server
(`.venv/bin/python -m sesamek.mcp_server`, launched over stdio by `McpToolset`). Testnet-10 only, paper only.

Tested with google-adk 2.11.0 (Python 3.10). Install (kept out of requirements.txt):

    .venv/bin/pip install --no-cache-dir -r requirements-adk.txt

Note: it downgrades fastapi (0.162 -> 0.141); the 148 existing tests and the MCP tests still pass.

## Run (from sesame-k/)

    .venv/bin/python -m adk_agent.run_demo     # 3-turn scripted demo; without a key, lists the 8 MCP tools and exits 0
    .venv/bin/adk run adk_agent                # terminal chat
    .venv/bin/adk web .                        # dev UI, pick "adk_agent"

## Configuration
- Key: `GEMINI_API_KEY` or `GOOGLE_API_KEY` in the environment, or in `sesame-k/.env` (gitignored, loaded by python-dotenv, never printed).
  GEMINI_API_KEY is mirrored to GOOGLE_API_KEY, which ADK reads.
- `SESAMEK_ADK_MODEL` overrides the model. `SESAMEK_URL`, `KASPA_MODE`, `ADMIN_TOKEN` are passed through to the MCP subprocess
  (default: offline in-process mock backend; see docs/MCP.md). Real testnet spending needs the wallet in `.env` and `ADMIN_TOKEN`.

## API notes (inspected, 2.11.0)
`Agent` is an alias of `LlmAgent`; `McpToolset` (alias `MCPToolset`) takes `connection_params=StdioConnectionParams(server_params=StdioServerParameters(...), timeout=)`;
`InMemoryRunner(agent=, app_name=)` with `.session_service.create_session` and `.run_async(user_id, session_id, new_message)`.
The stdio subprocess gets a restricted env, so the wrapper passes PATH/HOME/TMPDIR/PYTHONPATH and the SESAMEK vars explicitly.

## Tests
`tests/test_adk_wiring.py` (no network, no LLM, skipped if google-adk is missing): root_agent builds, toolset exposes exactly the 8 tools.

## Real run: `./run.sh adk-live` (FR + EN)

**EN.** Scripted 3-turn conversation through ADK's `Runner`, real LLM-driven MCP tool calls, `KASPA_MODE=mock` by default
(in-process mock chain, no server to start). Model selection (`adk_agent/agent.py: select_model`, logged at start):
- `GEMINI_API_KEY` or `GOOGLE_API_KEY` set (env or `.env`) -> `gemini-2.5-flash`, full instruction. Nothing else to change: `export GEMINI_API_KEY=... ; ./run.sh adk-live`.
- No key -> `adk_agent/ollama_llm.py` (`OllamaLlm`, a `BaseLlm` subclass, httpx only) on local Ollama `qwen2.5:1.5b`
  (`OLLAMA_URL`, `OLLAMA_MODEL` to change; `SESAMEK_ADK_MODEL` overrides everything). Short system prompt, compact tool schemas,
  `num_ctx 4096`, `num_predict 256`, CPU only (`num_gpu 0`: the iGPU Vulkan backend produced degenerate text on long prompts), 90 s timeout per turn
  (`ADK_TURN_TIMEOUT`). A small model sometimes writes the call as JSON text: it is repaired, and if no tool is called one stricter retry is made.
  A timeout or HTTP error is recorded in the trace and the run continues. CPU prompt evaluation is slow (about 60-80 s per turn on this PC).
- Trace: `pitch/adk-trace-<HHMM>.log` (user text, tool calls + args, short results, final text, summary; secrets scrubbed).
- Tests: `tests/test_adk_live.py` (fake HTTP transport, model selection, scrubbing; offline).

**FR.** Conversation scriptée de 3 tours via le `Runner` d'ADK, vrais appels d'outils MCP décidés par le LLM, `KASPA_MODE=mock` par défaut
(chaîne mock en processus, aucun serveur à lancer). Choix du modèle (journalisé au démarrage) :
- Clé `GEMINI_API_KEY` ou `GOOGLE_API_KEY` -> `gemini-2.5-flash` : `export GEMINI_API_KEY=... ; ./run.sh adk-live`.
- Sans clé -> `OllamaLlm` (`adk_agent/ollama_llm.py`) sur Ollama local `qwen2.5:1.5b`, CPU seul, prompt court, schémas d'outils compacts,
  réparation des appels JSON écrits en texte, un retry plus strict si aucun outil appelé, timeout 90 s par tour (enregistré, la suite continue).
- Trace : `pitch/adk-trace-<HHMM>.log` (sans secret). Tests : `tests/test_adk_live.py` (hors ligne).
