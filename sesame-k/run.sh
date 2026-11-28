#!/usr/bin/env bash
# SESAME-K runner. Usage: ./run.sh setup | init-env | preflight | warmup | proof-video | demo-day | run-server | run-agent | demo [secs] | killer-demo | stage | stage-replay | site | trackrecord | frugal | measure-tx | mcp | hello | multi-provider | mcp-http | adk-demo | adk-live | adk-web | test | stop | clean
set -euo pipefail
cd "$(dirname "$0")"
export TMPDIR="$PWD/.tmp"; mkdir -p "$TMPDIR"
PY=.venv/bin/python
PYL=$PY; [ -x "$PY" ] || PYL=python3   # init-env/preflight also work before setup (preflight then reports what is missing)
PORT="${PORT:-8402}"
HOST="${HOST:-127.0.0.1}"
# the server reads ADMIN_TOKEN from .env; read it the same way (never echoed) so the curl helpers can authenticate
if [ -z "${ADMIN_TOKEN:-}" ] && [ -f .env ]; then ADMIN_TOKEN="$(sed -n 's/^ADMIN_TOKEN=\([^ #]*\).*/\1/p' .env | head -1)"; ADMIN_TOKEN="${ADMIN_TOKEN//[\"\']/}"; fi
# curl wrapper: the token goes through a process-substitution config (never on argv, so not visible in ps //proc/PID/cmdline)
admcurl() { if [ -n "${ADMIN_TOKEN:-}" ]; then curl -K <(printf 'header = "X-Admin-Token: %s"\n' "$ADMIN_TOKEN") "$@"; else curl "$@"; fi; }
# Spending/state-changing endpoints are unauthenticated unless ADMIN_TOKEN is set: keep the bind on loopback.
case "$HOST" in 127.0.0.1|localhost|::1) ;; *) [ -n "${ADMIN_TOKEN:-}" ] || { echo "refusing non-loopback HOST=$HOST without ADMIN_TOKEN" >&2; exit 2; };; esac
start_server() {  # $1 = log file; env already set by caller. Fails fast if the port is busy or the server dies.
  if curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1; then echo "port $PORT busy (a server is already running): ./run.sh stop first" >&2; exit 3; fi
  $PY -m uvicorn sesamek.app:app --host "$HOST" --port "$PORT" >"$1" 2>&1 &
  PID=$!; echo "$PID" > .tmp/server.pid
  trap 'kill $PID 2>/dev/null || true; wait $PID 2>/dev/null || true' EXIT
  for i in $(seq 1 60); do
    kill -0 $PID 2>/dev/null || { echo "server exited early, see $1" >&2; exit 4; }
    curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null && return 0; sleep 0.5
  done
  echo "server not ready after 30 s, see $1" >&2; exit 4
}
# Vault: the agent enforces the human mandate as soon as data/vault.json exists (site, demo-day, run-server). VAULT_STATE= (empty) disables it.
vault_env() { if [ -z "${VAULT_STATE+x}" ] && [ -s "$PWD/data/vault.json" ]; then export VAULT_STATE="$PWD/data/vault.json"; echo "vault: mandat applique ($VAULT_STATE)" >&2; fi; }
cmd="${1:-help}"
case "$cmd" in
  setup)        # fresh Ubuntu laptop: venv + everything the site and the demo need (google-adk stays optional: requirements-adk.txt)
    command -v python3 >/dev/null || { echo "python3 absent : sudo apt install -y python3 python3-venv python3-pip curl" >&2; exit 2; }
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' || { echo "Python >= 3.10 requis" >&2; exit 2; }
    if [ ! -x .venv/bin/python ]; then
      rm -rf .venv
      python3 -m venv .venv || { echo "venv impossible : sudo apt install -y python3-venv python3-pip" >&2; exit 2; }
    fi
    .venv/bin/pip install -q ${PIP_OPTS:---no-cache-dir} -r requirements.txt
    .venv/bin/python -c "import kaspa, fastapi, uvicorn, httpx, mcp" || { echo "setup incomplet : une dependance ne s'importe pas" >&2; exit 2; }
    command -v curl >/dev/null || echo "!! curl absent (utilise par demo-day/stage) : sudo apt install -y curl" >&2
    echo "setup ok (kaspa, fastapi, uvicorn, httpx, mcp). Suite : ./run.sh init-env";;
  init-env)     # fresh testnet-10 keys + .env (chmod 600, never overwrites). Prints only the public agent address.
    exec "$PYL" scripts/laptop.py init-env;;
  preflight)    # T-30 checklist (green/red lines in French, non-zero exit on blockers)
    exec "$PYL" scripts/laptop.py preflight;;
  proof-video)  # real testnet-10 browser capture (CDP, page only) -> pitch/SESAME-K-proof-real-testnet.webm (< 2 KAS)
    exec "$PYL" scripts/record_proof_video.py;;
  warmup)       # testnet: one agent step + one anchor, wait for indexation, verify track record VALID (< 1 KAS)
    exec "$PYL" scripts/laptop.py warmup;;
  token-copy)   # copy the admin token to the clipboard (never printed)
    exec "$PYL" scripts/laptop.py token-copy;;
  demo-day)     # preflight -> site on testnet (LLM=rules unless a Gemini key, ECON_MARGIN=0) -> browser tabs -> stage clicks. Ctrl-C stops.
    "$PYL" scripts/laptop.py preflight || { echo "demo-day annule : corrige les points rouges (ou Plan B : ./run.sh stage-replay)" >&2; exit 1; }
    GEM=""; grep -Eq '^GEMINI_API_KEY=.+' .env 2>/dev/null && GEM=1
    export KASPA_MODE=testnet ECON_MARGIN=0 ANCHOR_EVERY=0 LLM="${LLM:-$([ -n "$GEM" ] && echo auto || echo rules)}"
    vault_env
    start_server .tmp/demo-day.log
    trap 'echo; echo "arret du serveur..."; kill $PID 2>/dev/null || true; wait $PID 2>/dev/null || true; exit 0' INT TERM
    URL="http://127.0.0.1:$PORT/site/"
    PDF="$PWD/pitch/SESAME-K-Pitch-v3.pdf"
    if command -v xdg-open >/dev/null 2>&1; then
      xdg-open "$URL" >/dev/null 2>&1 || true; sleep 1; xdg-open "$PDF" >/dev/null 2>&1 || true
    else echo "xdg-open absent : ouvre $URL et $PDF a la main"; fi
    "$PYL" scripts/laptop.py token-copy || echo "(pas de xclip/wl-copy : sudo apt install -y xclip ; sinon le jeton est la ligne ADMIN_TOKEN= de .env, a copier HORS ecran partage)"
    cat <<EOM

=== SESAME-K en ligne (testnet-10 REEL, LLM=$LLM, ECON_MARGIN=0) : $URL ===
Jeton admin : colle-le DES MAINTENANT dans le champ "jeton admin" du site (Ctrl+V), avant la scene.
Les 3 clics sur scene :
  1. onglet "Réseau Kaspa"   -> le WASM lit le reseau en direct
  2. onglet "Agent IA"       -> "Démo killer (brief 0,25 KAS)" (~10 s, ouvrir le txid)
  3. onglet "Track record"   -> VALID, puis "Démo de falsification" -> TAMPERED
Plan B (autre terminal, apres Ctrl-C ici) : ./run.sh stage-replay   + video pitch/SESAME-K-explainer-20s.webm
Ctrl-C ici = arret propre du serveur.
EOM
    wait $PID || true;;
  run-server)   # KASPA_MODE=mock (default) or testnet
    vault_env
    echo $$ > .tmp/server.pid
    exec $PY -m uvicorn sesamek.app:app --host "$HOST" --port "$PORT";;
  run-agent)    # start auto loop on a running server
    admcurl -s -X POST "http://127.0.0.1:$PORT/api/agent/auto" -H 'content-type: application/json' -d '{"on":true}'; echo;;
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
  killer-demo)  # headline -> /v1/brief 402 (0.25 KAS) -> pay -> verify -> fused signal -> paper rebalance -> explorer link
    export KASPA_MODE="${KASPA_MODE:-mock}" CYCLE_SECONDS=4 ANCHOR_EVERY=0 LLM="${LLM:-rules}"
    start_server .tmp/killer.log
    echo "== 1. agent asks /v1/brief without paying"; curl -s -i "http://127.0.0.1:$PORT/v1/brief" | sed -n '1p;/^{/p' | cut -c1-260
    echo "== 2. killer demo (fresh headline -> pay -> signal -> paper rebalance)"
    admcurl -s -X POST "http://127.0.0.1:$PORT/api/demo/killer" | $PY -c "
import sys,json;r=json.load(sys.stdin);p=r['pay'];s=r['brief_summary'];d=r['decision']
print('headline :',s['headline'])
print('paid     :',p['sompi']/1e8,'KAS  txid',p['txid'],' unlock',p['unlock_ms'],'ms  total',r['total_ms'],'ms')
print('explorer :',p['url'] or '(mock txid, no explorer link; use KASPA_MODE=testnet)')
print('sentiment:',s['sentiment'],s['score'],'-> fused',s['signal'],s['confidence'],'-> paper',d['action'])
print('explain  :',d['llm']['explanation'][:200])"
    echo "== 3. anchor + verify the decision"
    admcurl -s -X POST "http://127.0.0.1:$PORT/api/anchor" | cut -c1-200; echo
    D=$(curl -s "http://127.0.0.1:$PORT/api/decisions" | $PY -c "import sys,json;d=json.load(sys.stdin);print(d[0]['id'] if d else '')")
    [ -n "$D" ] && curl -s "http://127.0.0.1:$PORT/api/verify/$D" | cut -c1-240; echo
    echo "dashboard: http://127.0.0.1:$PORT/ (stopping now)";;
  frugal)       # economic gate demo (mock, in-process): SKIP in a flat market, BUY in a volatile one, SKIP redundant/budget, all anchored
    exec $PY scripts/frugal_demo.py;;
  stage)        # ONE-COMMAND STAGE DEMO on Kaspa testnet-10 (real payments, <5 KAS spent); falls back to stage-replay if testnet is unreachable
    rc=0; $PY scripts/stage_demo.py live || rc=$?
    if [ "$rc" -ne 0 ]; then echo; echo "!! stage live indisponible (code $rc) : repli automatique sur ./run.sh stage-replay"; ./run.sh stop >/dev/null 2>&1 || true; exec ./run.sh stage-replay; fi;;
  stage-replay) # plan B: recorded real proofs (pitch/txids-tn10.txt) + the same flow on the mock chain, clearly labelled REPLAY / MOCK
    exec $PY scripts/stage_demo.py replay;;
  site)         # local website: server in the foreground, Ctrl-C stops it (KASPA_MODE=mock by default via .env)
    export MOCK_LOOPBACK_OPEN="${MOCK_LOOPBACK_OPEN:-1}"   # mock + loopback: no admin token to paste (ignored in testnet mode)
    export LLM="${LLM:-rules}"        # local Ollama is too slow here; override with LLM=auto|ollama|gemini
    vault_env
    echo "SESAME-K site: http://$HOST:$PORT/site/   (dashboard: http://$HOST:$PORT/)"
    echo $$ > .tmp/server.pid
    exec $PY -m uvicorn sesamek.app:app --host "$HOST" --port "$PORT";;
  trackrecord)  # mock: one agent step + anchor, then verify the track record (VALID) and run the tamper demo (TAMPERED)
    export KASPA_MODE="${KASPA_MODE:-mock}" ANCHOR_EVERY=0 LLM="${LLM:-rules}"
    start_server .tmp/trackrecord.log
    admcurl -s -X POST "http://127.0.0.1:$PORT/api/agent/step" >/dev/null
    admcurl -s -X POST "http://127.0.0.1:$PORT/api/anchor" >/dev/null
    echo "== track record"; curl -s "http://127.0.0.1:$PORT/api/trackrecord" | $PY -c "
import sys,json;r=json.load(sys.stdin);print('summary',r['summary']);[print(b['batch_id'],b['status'],b['txid'][:16]) for b in r['batches']]"
    echo "== tamper demo (in-memory copy, real log untouched)"; curl -s "http://127.0.0.1:$PORT/api/trackrecord/tamper-demo" | $PY -c "
import sys,json;d=json.load(sys.stdin);print(d.get('before'),'->',d.get('after'),'|',d.get('result'),'| real_log_modified',d.get('real_log_modified'))";;
  measure-tx)   # tx mass / fee at the current rate (offline SDK; --submit sends for real on TN10, needs funds). Args pass through.
    exec $PY scripts/measure_tx.py "${@:2}";;
  mcp)          # MCP server over stdio (10 tools); mock/offline unless a testnet server + .env wallet exist
    exec $PY -m sesamek.mcp_server;;
  mcp-http)     # MCP streamable HTTP on 127.0.0.1 only, /mcp (MCP_PORT, default 8765)
    exec $PY -m sesamek.mcp_server --http --port "${MCP_PORT:-8765}";;
  adk-demo)     # Google ADK agent wired to the MCP server (skips the LLM turns if no GEMINI_API_KEY/GOOGLE_API_KEY)
    exec $PY -m adk_agent.run_demo;;
  adk-live)     # REAL ADK run, 3 turns, real MCP tool calls (mock chain). Gemini if a key is set, else local Ollama. Trace in pitch/adk-trace-HHMM.log
    export KASPA_MODE="${KASPA_MODE:-mock}"
    exec $PY -m adk_agent.run_live;;
  adk-web)      # ADK dev UI, loopback only (ADK_PORT, default 8000). Needs a Gemini key to chat.
    exec .venv/bin/adk web --host 127.0.0.1 --port "${ADK_PORT:-8000}" .;;
  hello)        # kaspa402 quickstart: ~10-line paywalled app (mock) -> 402 -> pay -> 200, then stops
    HP="${HELLO_PORT:-8403}"
    $PY -m uvicorn examples.hello_paywall:app --host 127.0.0.1 --port "$HP" >.tmp/hello.log 2>&1 &
    HPID=$!; trap 'kill $HPID 2>/dev/null || true; wait $HPID 2>/dev/null || true' EXIT
    for i in $(seq 1 40); do curl -sf "http://127.0.0.1:$HP/.well-known/kaspa402" >/dev/null && break; kill -0 $HPID 2>/dev/null || { echo "hello server died, see .tmp/hello.log" >&2; exit 4; }; sleep 0.5; done
    echo "== raw curl: HTTP/1.1 402"; curl -s -i "http://127.0.0.1:$HP/joke" | sed -n '1p;/^{/p' | cut -c1-240
    echo "== client: 402 -> pay -> 200"; $PY examples/hello_client.py "http://127.0.0.1:$HP";;
  multi-provider)  # 2-provider economy: whale-alerts seller (examples/provider_whales.py, kaspa402) + SESAME-K; the agent buys one external alert + one internal brief
    PP="${PROVIDER_PORT:-8403}"
    export KASPA_MODE="${KASPA_MODE:-mock}" CYCLE_SECONDS=4 ANCHOR_EVERY=0 LLM="${LLM:-rules}" PROVIDERS="http://127.0.0.1:$PP"
    if curl -sf "http://127.0.0.1:$PP/.well-known/kaspa402" >/dev/null 2>&1; then echo "provider port $PP busy: set PROVIDER_PORT" >&2; exit 3; fi
    $PY -m uvicorn examples.provider_whales:app --host 127.0.0.1 --port "$PP" >.tmp/provider.log 2>&1 &
    PPID_W=$!
    start_server .tmp/multi.log
    trap 'kill $PID $PPID_W 2>/dev/null || true; wait $PID $PPID_W 2>/dev/null || true' EXIT
    for i in $(seq 1 40); do curl -sf "http://127.0.0.1:$PP/.well-known/kaspa402" >/dev/null && break; kill -0 $PPID_W 2>/dev/null || { echo "provider died, see .tmp/provider.log" >&2; exit 4; }; sleep 0.5; done
    echo "== provider B (whales, port $PP) 402:"; curl -s -i "http://127.0.0.1:$PP/whales" | sed -n '1p;/^{/p' | cut -c1-200
    echo "== 1. agent buys an EXTERNAL whale alert from provider B"
    admcurl -s -X POST "http://127.0.0.1:$PORT/api/agent/buy-external" -H 'content-type: application/json' -d "{\"url\":\"http://127.0.0.1:$PP/whales\"}" | $PY -c "
import sys,json;r=json.load(sys.stdin)
if 'error' in r: print('FAILED:',r); sys.exit(1)
p=r['pay'];d=r['data'];print('provider :',p['provider']);print('paid     :',p['sompi']/1e8,'KAS  txid',p['txid'],' unlock',p['unlock_ms'],'ms');print('explorer :',p['url'] or '(mock txid)');print('alerts   :',d['count'],'whale events;',(d['alerts'][0] if d['alerts'] else d['note']))"
    echo "== 2. agent buys the INTERNAL brief from provider A (SESAME-K)"
    admcurl -s -X POST "http://127.0.0.1:$PORT/api/demo/killer" | $PY -c "
import sys,json;r=json.load(sys.stdin)
if 'error' in r: print('FAILED:',r); sys.exit(1)
p=r['pay'];print('paid     :',p['sompi']/1e8,'KAS  txid',p['txid']);print('explorer :',p['url'] or '(mock txid)');print('decision :',r['decision']['action'])"
    echo "done, stopping both servers";;
  proofs)       # verify pitch/txids-tn10.txt on api-tn10.kaspa.org (1 req/s, read-only) -> pitch/PROOFS.md
    exec $PY scripts/proofs_verify.py;;
  test) $PY -m pytest -q tests;;
  stop)         # kill only the server (pidfile, else the owner of $PORT): pkill -f can match and kill the calling shell
    PIDF=.tmp/server.pid; P=""
    [ -f "$PIDF" ] && P="$(cat "$PIDF" 2>/dev/null || true)"
    if [ -z "$P" ] || ! kill -0 "$P" 2>/dev/null; then P="$( (ss -ltnp "sport = :$PORT" 2>/dev/null || true) | sed -n 's/.*pid=\([0-9]\+\).*/\1/p' | head -1)"; fi
    if [ -n "$P" ] && tr '\0' ' ' </proc/$P/cmdline 2>/dev/null | grep -q "uvicorn sesamek.app"; then kill "$P" 2>/dev/null || true; echo "stopped server pid $P"; else echo "no sesamek server found"; fi
    rm -f "$PIDF";;
  clean) rm -rf .tmp ledger.db; find . -name __pycache__ -not -path './.venv/*' -prune -exec rm -rf {} +;;
  *) sed -n 2p "$0";;
esac
