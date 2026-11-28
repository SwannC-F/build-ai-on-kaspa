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
