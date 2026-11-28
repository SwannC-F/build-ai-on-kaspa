#!/usr/bin/env bash
# SESAME-K runner. Usage: ./run.sh setup | run-server | run-agent | demo [secs] | killer-demo | mcp | mcp-http | adk-demo | adk-web | test | stop | clean
set -euo pipefail
cd "$(dirname "$0")"
export TMPDIR="$PWD/.tmp"; mkdir -p "$TMPDIR"
PY=.venv/bin/python
PORT="${PORT:-8402}"
HOST="${HOST:-127.0.0.1}"
ADM=(); [ -n "${ADMIN_TOKEN:-}" ] && ADM=(-H "X-Admin-Token: $ADMIN_TOKEN")   # never echoed
# Spending/state-changing endpoints are unauthenticated unless ADMIN_TOKEN is set: keep the bind on loopback.
case "$HOST" in 127.0.0.1|localhost|::1) ;; *) [ -n "${ADMIN_TOKEN:-}" ] || { echo "refusing non-loopback HOST=$HOST without ADMIN_TOKEN" >&2; exit 2; };; esac
start_server() {  # $1 = log file; env already set by caller. Fails fast if the port is busy or the server dies.
  if curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1; then echo "port $PORT busy (a server is already running): ./run.sh stop first" >&2; exit 3; fi
  $PY -m uvicorn sesamek.app:app --host "$HOST" --port "$PORT" >"$1" 2>&1 &
  PID=$!
  trap 'kill $PID 2>/dev/null || true; wait $PID 2>/dev/null || true' EXIT
  for i in $(seq 1 60); do
    kill -0 $PID 2>/dev/null || { echo "server exited early, see $1" >&2; exit 4; }
    curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null && return 0; sleep 0.5
  done
  echo "server not ready after 30 s, see $1" >&2; exit 4
}
cmd="${1:-help}"
case "$cmd" in
  setup)
    [ -d .venv ] || python3 -m venv .venv
    .venv/bin/pip install -q --no-cache-dir -r requirements.txt
    echo "setup ok (kaspa SDK only needed for KASPA_MODE=testnet; keys: see .env.example)";;
  run-server)   # KASPA_MODE=mock (default) or testnet
    exec $PY -m uvicorn sesamek.app:app --host "$HOST" --port "$PORT";;
  run-agent)    # start auto loop on a running server
    curl -s -X POST "http://127.0.0.1:$PORT/api/agent/auto" "${ADM[@]}" -H 'content-type: application/json' -d '{"on":true}'; echo;;
  demo)         # headless mock demo, default 20 s, then stops everything
    SECS="${2:-20}"
    export KASPA_MODE=mock CYCLE_SECONDS=4 ANCHOR_EVERY=3 LLM="${LLM:-rules}"
    start_server .tmp/demo.log
    echo "== 402 challenge"; curl -s -i "http://127.0.0.1:$PORT/signal/orderbook" | sed -n '1p;/^{/p' | cut -c1-300
    echo "== auto on"; ./run.sh run-agent
    sleep "$SECS"
    echo "== state"; curl -s "http://127.0.0.1:$PORT/api/state" | $PY -c "import sys,json;s=json.load(sys.stdin);print({k:s[k] for k in ('mode','balance_kas','spent_kas','pnl')});print('payments',len(s['payments']),'decisions',len(s['decisions']),'batches',len(s['batches']))"
    D=$(curl -s "http://127.0.0.1:$PORT/api/decisions" | $PY -c "import sys,json;d=[x for x in json.load(sys.stdin) if x['batch_id']];print(d[0]['id'] if d else '')")
    [ -n "$D" ] && { echo "== verify $D"; curl -s "http://127.0.0.1:$PORT/api/verify/$D"; echo; }
    echo "dashboard: http://127.0.0.1:$PORT/ (stopping now)";;
  killer-demo)  # headline -> /v1/brief 402 (0.05 KAS) -> pay -> verify -> fused signal -> paper rebalance -> explorer link
    export KASPA_MODE="${KASPA_MODE:-mock}" CYCLE_SECONDS=4 ANCHOR_EVERY=0 LLM="${LLM:-rules}"
    start_server .tmp/killer.log
    echo "== 1. agent asks /v1/brief without paying"; curl -s -i "http://127.0.0.1:$PORT/v1/brief" | sed -n '1p;/^{/p' | cut -c1-260
    echo "== 2. killer demo (fresh headline -> pay -> signal -> paper rebalance)"
    curl -s -X POST "${ADM[@]}" "http://127.0.0.1:$PORT/api/demo/killer" | $PY -c "
import sys,json;r=json.load(sys.stdin);p=r['pay'];s=r['brief_summary'];d=r['decision']
print('headline :',s['headline'])
print('paid     :',p['sompi']/1e8,'KAS  txid',p['txid'],' unlock',p['unlock_ms'],'ms  total',r['total_ms'],'ms')
print('explorer :',p['url'] or '(mock txid, no explorer link; use KASPA_MODE=testnet)')
print('sentiment:',s['sentiment'],s['score'],'-> fused',s['signal'],s['confidence'],'-> paper',d['action'])
print('explain  :',d['llm']['explanation'][:200])"
    echo "== 3. anchor + verify the decision"
    curl -s -X POST "${ADM[@]}" "http://127.0.0.1:$PORT/api/anchor" | cut -c1-200; echo
    D=$(curl -s "http://127.0.0.1:$PORT/api/decisions" | $PY -c "import sys,json;d=json.load(sys.stdin);print(d[0]['id'] if d else '')")
    [ -n "$D" ] && curl -s "http://127.0.0.1:$PORT/api/verify/$D" | cut -c1-240; echo
    echo "dashboard: http://127.0.0.1:$PORT/ (stopping now)";;
  mcp)          # MCP server over stdio (8 tools); mock/offline unless a testnet server + .env wallet exist
    exec $PY -m sesamek.mcp_server;;
  mcp-http)     # MCP streamable HTTP on 127.0.0.1 only, /mcp (MCP_PORT, default 8765)
    exec $PY -m sesamek.mcp_server --http --port "${MCP_PORT:-8765}";;
  adk-demo)     # Google ADK agent wired to the MCP server (skips the LLM turns if no GEMINI_API_KEY/GOOGLE_API_KEY)
    exec $PY -m adk_agent.run_demo;;
  adk-web)      # ADK dev UI, loopback only (ADK_PORT, default 8000). Needs a Gemini key to chat.
    exec .venv/bin/adk web --host 127.0.0.1 --port "${ADK_PORT:-8000}" .;;
  test) $PY -m pytest -q tests;;
  stop) pkill -f "uvicorn sesamek.app" || true;;
  clean) rm -rf .tmp ledger.db; find . -name __pycache__ -not -path './.venv/*' -prune -exec rm -rf {} +;;
  *) sed -n 2p "$0";;
esac
