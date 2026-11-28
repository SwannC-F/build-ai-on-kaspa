# SESAME-K — design (hackathon "Finance x AI on Kaspa", 9h-18h, 3 min pitch)

An AI trading agent that BUYS each market signal with a KAS micropayment (x402-style
HTTP 402 on Kaspa TESTNET-10), makes a PAPER trade decision, and ANCHORS a hash of
every decision on-chain (payload tx) = verifiable track record. Live dashboard.

HARD RULES: Kaspa TESTNET-10 only (`kaspatest:` addresses; refuse `kaspa:` at startup),
never mainnet, never real funds. Keys only in `/home/mikael/dev/kaspa-hack/.env`
(chmod 600, listed in .gitignore), never printed/logged/committed. No git commits.
No cargo/docker. Venv in `.venv`, `TMPDIR=/home/mikael/dev/kaspa-hack/.tmp` (delete after).

Reality check (this machine, 2026-11-28): python 3.10.12; fastapi/uvicorn/httpx NOT installed
system-wide, `requests` is. Decision: install `fastapi uvicorn httpx` into `.venv` (pure wheels, ~30 MB).
Fallback if pip fails: stdlib `http.server` + `urllib` (the code isolates HTTP in `app.py`/`util.py`).
Ollama live at 127.0.0.1:11434 with qwen2.5:1.5b (read-only /api/generate use only).

## 1. Architecture

```
                         ┌──────────────────────────── SESAME-K (one process, :8402) ────────────────────────────┐
 Binance/CoinGecko       │                                                                                         │
 public klines ──────┐   │  ┌────────────┐   GET /signal   ┌──────────────┐   verify    ┌────────────────────┐     │
 (no key, cached)    └──▶│  │ SIGNAL     │◀───────────────│  AGENT LOOP  │────────────▶│ CHAIN adapter      │     │
                         │  │ SERVER     │  402 + pay-req  │  (agent.py)  │  pay / anchor│  real: Kaspa TN10  │◀──▶ Kaspa testnet-10
                         │  │ (server.py)│────────────────▶│              │             │  mock: in-memory   │     (REST api-tn10 +
                         │  │            │  retry + X-PAY  │ 1 buy signal │             │  (chain.py)        │      signing lib)
                         │  │ verify tx  │◀───────────────│ 2 strategy   │             └────────────────────┘     │
                         │  │ on-chain   │  200 + signal   │ 3 paper trade│                                         │
                         │  └─────┬──────┘                 │ 4 LLM explain│──▶ llm.py: Gemini | Ollama | rules      │
                         │        │ events                 │ 5 anchor hash│                                         │
                         │        ▼                        └──────┬───────┘                                         │
                         │  ┌────────────┐  SSE /api/stream       │ sqlite (ledger.db)                              │
                         │  │ STORE      │◀───────────────────────┘                                                 │
                         │  │ sqlite+mem │───▶ GET /  dashboard.html (single file, vanilla JS, no build)            │
                         │  └────────────┘                                                                          │
                         └─────────────────────────────────────────────────────────────────────────────────────────┘
 Payment flow:  agent ─GET /signal──▶ 402{request_id,pay_to,amount} ─pay TN10 tx(payload=request_id)─▶
                agent ─GET /signal, X-PAYMENT: txid──▶ server checks tx on-chain ─▶ 200 signal
 Anchor flow:   decision JSON ─sha256─▶ tx to self, payload="SK1"+hash ─▶ txid stored; anyone re-hashes & compares
```

Server and agent run in the SAME process by default (demo simplicity) but talk over real HTTP
on localhost, so the 402 dance is genuine and can be curl'd live by the jury. Two wallets:
`SERVER_ADDR` (receives payments) and `AGENT_ADDR` (pays + anchors). Anchor can also go to self.

## 2. File layout

```
/home/mikael/dev/kaspa-hack/
  .env                  # secrets, chmod 600, gitignored (AGENT_PRIVKEY...)
  .env.example          # no secrets
  .gitignore            # .env .venv .tmp *.db __pycache__
  requirements.txt      # fastapi uvicorn httpx   (+ optional: kaspa python wheel, VERIFY)
  run.sh                # TMPDIR export, venv, uvicorn sesamek.app:app --port 8402
  sesamek/
    app.py              # FastAPI wiring: routes, SSE, startup checks (testnet guard)
    server.py           # signal endpoint + 402 logic + payment verification
    agent.py            # loop: buy -> decide -> paper trade -> explain -> anchor
    chain.py            # ChainAdapter: KaspaTN10 + MockChain (same interface)
    market.py           # price/klines fetch (Binance, CoinGecko fallback), cache, synthetic fallback
    strategy.py         # self-contained momentum/mean-reversion (SESAME-swappable interface)
    paper.py            # paper portfolio, fills at signal price, PnL
    llm.py              # explain(): Gemini | Ollama | rules
    store.py            # sqlite: payments, signals, decisions, anchors, equity
    anchor.py           # canonical JSON + sha256 + verify helper (also CLI: python -m sesamek.anchor verify <txid>)
    static/dashboard.html
  research/DESIGN.md
  tests/test_402.py test_strategy.py test_anchor.py   # run in MOCK mode, <5 s
  .tmp/                 # TMPDIR, deleted after
```

Interfaces to keep swappable:
- `chain.ChainAdapter`: `pay(to, sompi, payload:bytes)->txid`, `get_tx(txid)->{outputs:[{addr,sompi}],payload:bytes,accepted:bool,daa_score}`, `anchor(payload)->txid`, `balance()`.
- `strategy.Strategy.decide(candles:list[Candle], position:Position)->Decision{action: BUY|SELL|HOLD, size_frac, reason_code, features}`. SESAME later = new class with same signature, set `STRATEGY=sesame`.

## 3. HTTP API (exact routes)

| Route | Method | Notes |
|---|---|---|
| `/signal?symbol=KASUSDT&tf=1m` | GET | PAID. No `X-PAYMENT` -> 402. With valid payment -> 200 signal |
| `/signal/quote` | GET | free, returns price per call + pay_to (what 402 would say) |
| `/api/state` | GET | dashboard snapshot (balances, mode, PnL, last 50 events) |
| `/api/stream` | GET | SSE of events: `payment`, `signal`, `decision`, `anchor`, `equity` |
| `/api/decisions` | GET | decisions + anchor txids + hashes |
| `/api/verify/{decision_id}` | GET | recompute hash from stored canonical JSON, fetch anchor tx, compare -> `{match:true/false}` |
| `/api/agent/step` | POST | force one cycle (demo button); `/api/agent/auto` POST `{on:bool}` |
| `/api/mode` | GET | `{mode:"real"|"mock", network:"kaspa-testnet-10"}` |
| `/healthz` | GET | ok |
| `/` | GET | dashboard.html |

### 402 response (HTTP 402, also mirrored in header `payment-required` as base64 JSON, same shape as the AliceHub quickstart v2)

```json
{
  "x402Version": 1,
  "error": "payment_required",
  "accepts": [{
    "scheme": "exact",
    "network": "kaspa-testnet-10",
    "asset": "KAS",
    "maxAmountRequired": "20000000",
    "amountKAS": "0.2",
    "payTo": "kaspatest:q...SERVER_ADDR",
    "resource": "/signal?symbol=KASUSDT&tf=1m",
    "description": "One KAS/USDT trading signal",
    "mimeType": "application/json",
    "extra": {
      "request_id": "sk_01HX...",          
      "payload_hex": "736b5f30...",         
      "expires_at": 1764316800,
      "min_confirmations": 0
    }
  }]
}
```
Amounts in sompi (1 KAS = 1e8 sompi). Reuse of AliceHub shape: `accepts[]`, `scheme`, `network`, `maxAmountRequired`, `payTo`, 402 body + `payment-required` header. Differences: network/asset are Kaspa; `extra.request_id` is mandatory and must be in the tx payload. Client answers with header `X-PAYMENT: <txid>` (simple) or base64 JSON `{"txid":..,"request_id":..}`; both accepted. Server issues request_id = random 16 bytes, stored with {resource, amount, expires (120 s), used=false}.

### 200 signal
```json
{ "request_id":"sk_...", "symbol":"KASUSDT", "ts":1764316801, "price":0.1234,
  "signal":{"direction":"LONG","strength":0.62,"features":{"mom_20":0.011,"z_60":-1.4,"vol":0.004}},
  "source":"binance-klines-1m", "paid":{"txid":"...","amountKAS":"0.2","mode":"real"},
  "signature":"sha256(request_id|signal)" }
```
Errors: 402 again (`error: payment_invalid|payment_underpaid|payment_expired|payment_replayed|payment_wrong_payload`, with a fresh request_id), 503 `market_data_unavailable` (never happens in demo: synthetic fallback).

## 4. Payment verification rule (server, real mode)

Given `txid` and stored challenge `request_id`, accept iff ALL:
1. `request_id` exists, not expired, `used == false` (mark used atomically in sqlite -> no replay; txid also UNIQUE in payments table).
2. Tx fetched from TN10 (REST `GET /transactions/{txid}` on api-tn10.kaspa.org or our own node; poll up to 6 s with 300 ms steps — mempool/accepted both ok at 0 confirmations, because TN10 runs 10 BPS and blocks accept in ~1-2 s; `is_accepted` preferred, mempool visible tolerated for demo, flag configurable via `MIN_CONF`).
3. Sum of outputs paying `payTo` (SERVER_ADDR) >= `maxAmountRequired` sompi.
4. Tx `payload` bytes == `request_id` bytes (or contain `payload_hex` exactly). This binds the payment to this very call (anti-front-run, anti-replay across resources).
5. Network guard: addresses start with `kaspatest:`; any `kaspa:` address anywhere -> hard refuse.
Mock mode: MockChain keeps an in-memory tx table; same 5 checks run against it, so tests and demo exercise identical code. Mock txids are prefixed `mock_` and the dashboard shows an orange MOCK badge (honesty on stage).

Anchoring: `canonical = json.dumps(decision, sort_keys=True, separators=(",",":"))`; `h = sha256(canonical)`; tx from AGENT to itself, 1 output of minimal amount (dust-safe, e.g. 0.2 KAS back to self), payload = `b"SK1" + h` (35 bytes). Decision JSON includes: id, ts, symbol, price, signal request_id + payment txid, action, size, strategy name+params, LLM text hash. Verify = re-hash stored JSON, read anchor tx payload, compare. Each decision costs ~2 txs (pay + anchor) -> demo cadence one cycle every 20-30 s.

Chain implementation (real mode), by preference, decide in the first 45 min (timeboxed, else MOCK + read-only REST):
- A. Python `kaspa` bindings wheel (rusty-kaspa py SDK: PrivateKey, Address, create_transaction with payload, sign, RPC wRPC) — VERIFY a prebuilt wheel exists for py3.10 manylinux, else skip.
- B. Pure-python tx build/sign (schnorr secp256k1, blake2b-256 sighash) — ~250 lines, risky for 9 h; only if A fails and time remains.
- C. Pay/anchor via a funded wallet CLI/tooling run by a teammate on another machine; this machine only verifies via REST. Dashboard still real.
Funding: TN10 faucet (VERIFY URL on hackathon docs/Discord) -> send to AGENT_ADDR. Never reuse a mainnet key.
Keygen: `python -m sesamek.chain keygen` writes `AGENT_PRIVKEY` straight to `.env` (umask 077) and prints ONLY the public `kaspatest:` address.

## 5. Strategy (self-contained, SESAME-swappable)

Data: Binance public klines `GET https://api.binance.com/api/v3/klines?symbol=KASUSDT&interval=1m&limit=120` (no key); fallback CoinGecko `/api/v3/coins/kaspa/market_chart?vs_currency=usd&days=1`; last-resort: replay of a bundled CSV or synthetic random-walk (flag `source: synthetic`, shown on dashboard). Cache 5 s, so the server's signal costs no rate limit.
Signal (server side, what is sold): features `mom_20` (close/close[-20]-1), `z_60` (z-score of close vs 60-bar mean/std), `vol` (std of 1m returns).
Strategy (agent side): regime = `|mom_20| > 1.5*vol` -> momentum (follow mom sign); else mean reversion (`z_60 < -1.5` BUY, `> +1.5` SELL); else HOLD. Size = 0.25 of equity max, long-only/flat for simplicity (SELL = close). Stop 1.5% / take-profit 2%. Paper broker: start 10 000 USDT, fills at signal price, 0.1% fee, equity curve per cycle. Cost accounting: KAS paid per signal converted at current KAS price into PnL "net of signal cost" (the sellable insight: does a 0.2 KAS signal pay for itself?). Agent also has a spend policy: skip buying a signal when last strength < threshold or budget/hour exhausted (`MAX_KAS_PER_HOUR`).

## 6. LLM explanation (llm.py)
Order: `GEMINI_API_KEY` set -> Gemini REST (`gemini-2.0-flash`, 8 s timeout); else Ollama `POST http://127.0.0.1:11434/api/generate` model `qwen2.5:1.5b` (stream false, num_predict 80, 10 s timeout; weak box: 1 request at a time, never block the loop: run in a thread, fall back on timeout); else deterministic rule text from `reason_code` + features. Prompt: features + action -> 2 sentences, no financial advice. The LLM only EXPLAINS; the decision comes from strategy.py (deterministic, reproducible, hashable). Provider name stored with each decision.

## 7. Env vars (.env, loaded without printing)
```
MODE=mock|real                 # default mock; real requires keys + TN10 reachable, auto-falls back to mock with banner if RPC down
KASPA_NETWORK=testnet-10       # anything else -> exit
KASPA_REST=https://api-tn10.kaspa.org   # VERIFY host
KASPA_WRPC=                    # optional, ws://host:17210 own node (do not run kaspad here)
AGENT_PRIVKEY=                 # SECRET, written by keygen only
AGENT_ADDR=kaspatest:...       # public
SERVER_ADDR=kaspatest:...      # public (receive only; no key needed on server)
SIGNAL_PRICE_KAS=0.2
MIN_CONF=0                     # 0 = mempool/accepted ok
MAX_KAS_PER_HOUR=20
SYMBOL=KASUSDT   TF=1m   CYCLE_SECONDS=25
STRATEGY=builtin               # or sesame
GEMINI_API_KEY=                # optional
OLLAMA_URL=http://127.0.0.1:11434  OLLAMA_MODEL=qwen2.5:1.5b
PORT=8402  DB_PATH=./ledger.db  TMPDIR=/home/mikael/dev/kaspa-hack/.tmp
```

## 8. Dashboard (one HTML, vanilla JS, SSE, no build)
4 panels: (1) Payments feed: time, request_id, amount KAS, txid -> explorer link (TN10 explorer, VERIFY), confirmation latency ms; (2) Signals: direction/strength/features; (3) Decisions: action, size, LLM explanation, anchor txid + "Verify" button (calls `/api/verify`, shows green MATCH); (4) Paper PnL: equity curve (inline SVG/canvas, no lib), PnL gross vs net-of-signal-cost, win rate. Header: MODE badge (REAL TN10 / MOCK), balance KAS, spent KAS, tx count, avg pay->signal latency. Big "Step now" and "Auto" buttons for the stage. Dark theme, phone-width safe.

## 9. Demo script (3 min)
- 0:00-0:20 Problem: agents need paid data, API keys/subscriptions don't fit autonomous agents; HTTP 402 was reserved for this; Kaspa at 10 BPS makes a 0.2 KAS per-call payment settle in ~1-2 s.
- 0:20-0:50 Show `curl /signal` live -> 402 JSON on screen (request_id, payTo, 0.2 KAS). Explain payload=request_id binding.
- 0:50-1:30 Hit "Step now": dashboard lights up: payment tx appears (click explorer link, TN10), latency shown, signal returned, decision + LLM explanation (name the provider live).
- 1:30-2:10 Anchor: show decision hash, anchor txid, click Verify -> MATCH. Pitch: tamper-proof track record, no one can backdate a trade call.
- 2:10-2:40 Auto mode running (several cycles), equity curve, PnL net of signal cost. "SESAME, our existing paper bot, plugs in via the Strategy interface."
- 2:40-3:00 Ask: roadmap (sell signals to other agents, per-call pricing by strength, mainnet only after audit, multi-provider marketplace). Backup: if network dies, flip MOCK (badge visible, we say so).
Backup assets: pre-recorded 30 s screen capture, 3 real txids already on explorer, screenshot of Verify MATCH.

## 10. Judging angles
- Innovation: x402 (HTTP 402) ported to a BlockDAG; payload-bound payments; agent-to-agent paid data; on-chain decision commitments = verifiable AI track record; agent has a budget policy (spends only when worth it).
- Kaspa fit: 10 BPS and ~1 s visible confirmation make synchronous per-request payment viable (no session/channel); low fees make 0.2 KAS micro-calls and per-decision anchoring economical; payload field used for binding + anchoring; TN10 only.
- Finance: signals as a priced good, paper PnL net of data cost, auditable decisions (compliance/track-record use case: funds, signal sellers, DAOs).
- AI: autonomous buy-decide-explain loop, pluggable LLM (cloud/local/none), decision determinism separate from LLM text, explanations hashed into the anchor.
- Risks to state honestly: paper only, testnet only, signal is simple baseline, single-node verifier trust (mitigation: verify via own REST + public explorer).

## 11. Build plan (9 h, solo-feasible)
0:00-0:45 venv + keygen + faucet + chain spike (A/B/C decision). 0:45-2:00 MockChain + 402 server + verification + tests. 2:00-3:15 market/strategy/paper/store. 3:15-4:30 agent loop + anchor + verify. 4:30-5:30 dashboard + SSE. 5:30-6:30 real-chain integration, LLM adapters. 6:30-7:30 hardening, 20-cycle soak in both modes, record backup video. 7:30-8:30 pitch rehearsal x3. Cleanup: `rm -rf .tmp`, confirm `.env` mode 600 and gitignored, no commit.

---

## AGY REVIEW (2026-11-28 ~10:15) — MUST APPLY, overrides anything above

1. **Gemini decides whether to pay** (agentic ROI): Gemini tool-calling over 2–3 signal endpoints with different prices
   (e.g. free ticker, 0.01 KAS orderbook-imbalance, 0.02 KAS volatility) and a KAS budget. Use `google-genai` SDK,
   model `gemini-2.5-flash`, structured JSON output. Gemini is the on-stage path; Ollama/rules = silent fallback only
   (minimal effort on Ollama prompts; rules fallback ~10 lines).
2. **Show Kaspa speed**: dashboard shows payment→unlock latency timer per call, and a "Burst Mode" button
   (5–10 paid calls back-to-back).
3. **On-chain proof**: every payment txid and anchor txid = clickable link to the TN10 explorer
   (`https://explorer-tn10.kaspa.org/txs/<txid>`, verify the exact URL in research notes).
4. **UTXO contention**: pre-split the agent wallet into 20–50 small UTXOs at startup; pop from an in-memory queue.
5. **Payload risk**: if a tx payload is rejected or the Python bindings fight, fall back to unique-amount matching
   (last sompi digits encode request_id). Keep both behind one `pay()` interface.
6. **Unlock on acceptance**: unlock the 402 signal on mempool acceptance / first inclusion; show the badge
   Mempool → Confirmed asynchronously.
7. **Anchoring**: anchor only a 32-byte SHA-256 (not JSON). Do NOT anchor every trade: batch (Merkle/sha root of the
   last N decisions) + manual "Anchor Audit Root" button. Full JSON stays off-chain (SQLite/JSON), with a "Verify Hash" button.
8. **Resilience**: fallback list of TN10 public nodes; mock mode replays realistic TN10 tx shapes.
9. **Strategy**: keep it trivial (MA cross or 1m/5m delta). Judges score working x402 on TN10 + Gemini agency + UX.
10. **Timebox for V**: real TN10 tx from Python by 11:00, feature freeze 15:30, 60 s backup video of a live run by 16:15,
    rehearse the pitch twice.

Pitch (6 slides): 1 SESAME-K: pay-per-signal AI trading on Kaspa · 2 Problem: paid data breaks autonomous agents ·
3 Solution: HTTP 402 + Kaspa + Gemini · 4 Live demo 90 s (402 → TN10 pay → Gemini trade → explorer proof) ·
5 Why Kaspa + verifiable AI (10 BPS, anchored decision hashes) · 6 Roadmap: full SESAME engine, multi-provider
x402 signal marketplace, mainnet.
