# SESAME-K

**EN** — An AI trading agent that *buys* each market signal with a Kaspa micropayment (HTTP 402 / x402 style, **TESTNET-10 only**),
makes a **paper** trade, and anchors a 32-byte merkle root of its decisions on-chain (verifiable track record).
**FR** — Un agent de trading IA qui *achète* chaque signal par micropaiement Kaspa (HTTP 402, **TESTNET-10 uniquement**),
fait un trade **papier**, et ancre sur la chaîne la racine merkle (32 octets) de ses décisions.

## Run
```
./run.sh setup            # venv + deps (already done here)
./run.sh test             # 265 tests, mock chain/fixtures, no network, ~3 s
./run.sh demo 20          # headless mock demo, 20 s, then stops
./run.sh killer-demo      # headline -> GET /v1/brief 402 (0.25 KAS) -> pay -> verify -> fused signal -> paper rebalance -> verify, then stops
./run.sh run-server       # http://127.0.0.1:8402/  (dashboard)  KASPA_MODE=mock by default
./run.sh site             # local website http://127.0.0.1:8402/site/ (foreground server)
./run.sh trackrecord      # mock: step + anchor, track record VALID, then tamper demo -> TAMPERED
./run.sh measure-tx --offline   # tx mass / fee table (SDK offline); --submit only with a funded TN10 key
./run.sh run-agent        # start auto loop on a running server (or use the dashboard buttons)
./run.sh mcp              # MCP server, stdio   | ./run.sh mcp-http  # streamable HTTP 127.0.0.1:8765/mcp
./run.sh adk-demo         # Google ADK agent loads the 10 MCP tools   | ./run.sh adk-web  # ADK dev UI 127.0.0.1:8000
```
Real testnet: put `KASPA_PRIVKEY` / `KASPA_ADDRESS` in `.env` (chmod 600, gitignored; see `.env.example`), fund the address from the
TN10 faucet in a browser (https://faucet-tn10.kaspanet.io/), then `KASPA_MODE=testnet ./run.sh run-server`.
Optional: `python -m sesamek.chain split 20` pre-splits the wallet into 20 UTXOs. `GEMINI_API_KEY` in `.env` enables Gemini
(else Ollama qwen2.5:1.5b, else rules).

## Flow
`GET /signal/orderbook` -> **402** `{accepts:[{payTo, maxAmountRequired (sompi), extra.request_id}]}` -> agent pays a TN10 tx with
payload = `request_id` -> retries with `X-PAYMENT: <txid>` -> server checks the tx (exists, outputs >= price to payTo, payload == request_id,
`kaspatest:` only, one-time use) -> 200 signal. Free: `/signal/ticker`, `/signal/quote`. Paid: orderbook 0.2 KAS, volatility 0.3 KAS.
Gemini decides each cycle which paid signals are worth their price within the KAS budget. Decisions are hashed; every N decisions
(or the "Anchor audit root" button) a merkle root is sent in a tx payload `SK1`+root; `/api/verify/{id}` re-hashes, checks the proof and the on-chain payload.

## Mock vs real
Mock (default, `KASPA_MODE=mock`): in-memory chain, `mock_` txids, orange MOCK badge, identical verification code. Real: Kaspa SDK 2.1.0 submit + REST verify on api-tn10.kaspa.org.
Real submit has NOT been run yet (address balance is 0). Paper trading only, no exchange keys, never mainnet (`kaspa:` addresses are refused).

## Phase 2: intelligence layer (M1/M3/M4/M5/M6/M8/M9/M10)
Collectors run inside the server process (news every 5 min, market, chain pulse and whales every 1 min; fixtures only in `KASPA_MODE=mock`;
`COLLECT=0` disables, `COLLECT_SCALE=0.05` speeds them up for demos). Public RSS/REST only, robots.txt checked, <= 1 req/s per host, cached, 10 s timeouts.
Sources: 5 RSS/Atom feeds (CoinDesk, Cointelegraph, Decrypt, Kaspa Medium, rusty-kaspa releases); KAS OHLCV from MEXC, Gate, KuCoin, Bybit, Kraken
(KAS spot is not on Binance); Kaspa REST (mainnet, read-only metrics and a watchlist of public addresses). No keys, no scraping beyond that.

| Paid endpoint (same 402 flow, TN10) | Price | Returns |
|---|---|---|
| `GET /v1/sentiment` | 0.2 KAS | aggregate sentiment (score, label, catalyst, confidence) + top headlines |
| `GET /v1/brief` | 0.25 KAS | headlines + sentiment + market + chain pulse + whale events + fused signal + Gemini/rules explanation |

Free dashboard APIs: `/api/intel`, `/api/backtest`, `POST /api/demo/killer`. Prices: `PRICE_SENTIMENT`, `PRICE_BRIEF`.
**Fusion** (`sesamek/intel/fusion.py`): `0.5*momentum + 0.35*sentiment + 0.15*onchain`, BUY > 0.3, SELL < -0.3, no ML, no tuning; the explanation
string shows every term. `STRATEGY=fused` makes the agent cycle use it (default stays the MA cross). The Gemini agent can buy `/v1/brief` via `Agent.brief_cycle()`.
**Backtest** (dashboard card): 30-day hourly candles, fees 0.1 % + slippage 0.2 %, fills at next open, vs buy-and-hold. Sentiment and on-chain are set to 0
in the backtest (no historical sentiment: using it would be lookahead), so it only validates the momentum leg; sentiment is live-only.
**Killer demo**: dashboard "Brief (0.25 KAS)" button or `./run.sh killer-demo`. In mock the fresh headline is an injected, labelled demo item; with `KASPA_MODE=testnet` the latest real feed items are used and the explorer link `https://explorer-tn10.kaspa.org/txs/<txid>` is shown.
Paper trading only, TESTNET-10 payments only; whale/chain metrics are read-only public data.

## Local website / Site local (`/site/`)
**FR** — Site statique en français (aucune dépendance, SDK WASM Kaspa officiel vendorisé) servi par l'app sous `/site/` (lien dans l'en-tête du tableau de bord) : **Réseau Kaspa** (BPS, frais, hashrate, santé, avec explications), **Portefeuille** (adresses publiques, solde, UTXO ; jamais de clé), **Marché x402** (menu, flux 402 -> paiement -> déblocage), **Agent IA** (étape, rafale, ancrage, MCP/ADK), **Track record** (VALID -> falsification -> TAMPERED). Lancer `./run.sh site`. Détails : `docs/WEB.md`.
**EN** — Static French site served at `/site/`. API: `GET /api/kaspa/features`, `/api/wallet` (public data only), `/api/trackrecord`, `/api/trackrecord/tamper-demo`, `/api/x402/menu`, `POST /api/x402/buy` (admin), `/api/integrations`, `/.well-known/agent.json` (agent card: Kaspa testnet address as identity, x402 endpoints + prices, MCP, track-record stats). Spending routes need `X-Admin-Token`. The browser reads Kaspa directly through the WASM RPC client when a Resolver node answers (untested in a real browser), else falls back to the API.
x402 interop: the 402 carries `payment-required` (our v1 body) and `payment-required-v2` (kaspa-x402 shape, `sesamek/x402_compat.py`). `X-PAYMENT` is unchanged; `PAYMENT-SIGNATURE` is accepted in the legacy shape only. Native upstream settlement (server-side broadcast, Schnorr authorization) is NOT implemented: answered `payment_native_unsupported`. We do not claim x402 compliance.

## Why Kaspa is indispensable / Pourquoi Kaspa est indispensable
1. **10 blocs/s**: one payment per API call is realistic (confirmation time on a real TN10 = to measure). 2. **Predictable fees**: 100 sompi/gram floor; ~0.0017 KAS for a 1-in/1-out tx with a 36-byte payload (offline SDK measurement); pre-split exact UTXOs avoid change and the KIP-9 storage-mass penalty (`python -m sesamek.chain plan|split`). Finding: a 0.01 KAS payment is not payable at the floor, so `/v1/sentiment` costs 0.02 KAS. 3. **Native payload**: ties payment to request (`request_id`) and carries the `SK1`+merkle-root anchor. 4. **Verifiable history**: `trackrecord` recomputes the root from the decision log and compares it with the chain (VALID / TAMPERED / MISSING_ON_CHAIN). Fusion's on-chain leg reads Kaspa network features (explanation line `reseau Kaspa: ...`). Covenants (KIP-16/17/20) for prepaid credits and sub-cent calls: roadmap, conditional, unverified.

## Hardening notes
- Spending / state-changing endpoints (`/api/agent/*`, `/api/anchor`, `/api/demo/*`) accept `X-Admin-Token` = env `ADMIN_TOKEN`
  (enforced whenever set; mandatory in testnet mode, otherwise they answer 403). Keep the bind on loopback: `run.sh` refuses
  a non-loopback `HOST` without `ADMIN_TOKEN`. `/api/demo/killer` has a cooldown (`DEMO_COOLDOWN_S`).
- `X-PAYMENT` must be 64 lowercase hex (mock mode: `mock_` + 32 hex), checked before any lookup. TN10 REST lookups are <= 1 req/s.
  402 issuance and payment checks are rate limited per client (`RL_CHALLENGE_PER_MIN`, `RL_VERIFY_PER_MIN`); expired challenges are purged
  and live ones are capped (2000), then 429.
- Mock mode is fully offline with one price feed (the collectors' fixture candles); the killer demo applies a labelled, deterministic
  uptrend scenario so headline + momentum fuse to a paper BUY. Mock data never contains mainnet addresses (`kaspatest:qdemo_watch`, network `mock-fixture`).
- `/signal/*?symbol=` only accepts the configured symbol (else 400). Backtest card = price-momentum leg only (sentiment/on-chain = 0 historically).

## Kaspa SDKs / SDK Kaspa
**EN** — Python: `kaspa==2.1.0` (in `requirements.txt`, used for TN10 signing/submit). JS: official WASM SDK v2.1.0 (GitHub release of rusty-kaspa; the npm `kaspa` packages are stuck at 0.13), installed from the repo root (`npm install`); `npm run smoke` (repo root) connects to testnet-10 via the Resolver and prints server and DAG info.
**FR** — Python : `kaspa==2.1.0` (`requirements.txt`, signature/envoi TN10). JS : SDK WASM officiel v2.1.0 (release GitHub rusty-kaspa ; les paquets npm `kaspa` sont bloqués en 0.13), installé depuis la racine du dépôt (`npm install`) ; `npm run smoke` se connecte à testnet-10 via le Resolver.

## MCP server / Serveur MCP
**EN** — `sesamek/mcp_server.py` exposes 10 tools: `get_price_menu`, `buy_signal`, `get_market_brief`, `run_trading_step`, `verify_decision`, `anchor_now`, `get_portfolio`, `wallet_status`. Stdio: `./run.sh mcp`; HTTP: `./run.sh mcp-http` (loopback only). Offline mock by default; with a real TN10 server on `SESAMEK_URL` and a wallet in `.env`, payments are signed locally. The key is never returned. See `docs/MCP.md`.
**FR** — 8 outils MCP (menu des prix, achat de signal, brief marché, pas de trading papier, vérification, ancrage, portefeuille, état du wallet). Stdio : `./run.sh mcp` ; HTTP : `./run.sh mcp-http` (loopback). Mock hors-ligne par défaut ; clé jamais renvoyée. Voir `docs/MCP.md`.

## Google ADK agent / Agent Google ADK
**EN** — `adk_agent/` is a Google ADK agent (`sesame_k_trader`, Gemini `gemini-2.5-flash`, override `SESAMEK_ADK_MODEL`) that loads the MCP tools over stdio. `pip install -r requirements-adk.txt`, set `GEMINI_API_KEY` or `GOOGLE_API_KEY` (env or `.env`), then `./run.sh adk-demo` or `./run.sh adk-web`. Without a key the demo only proves the wiring (8 tools loaded). Paper only, TN10 only. See `docs/ADK.md`.
**FR** — `adk_agent/` : agent Google ADK (Gemini) qui charge les outils MCP en stdio. Installer `requirements-adk.txt`, définir `GEMINI_API_KEY` ou `GOOGLE_API_KEY`, puis `./run.sh adk-demo` / `adk-web`. Sans clé, seul le câblage est vérifié.

## Architecture
```
 ADK agent (Gemini)
        |  MCP (stdio / streamable HTTP)
        v
 MCP tools (sesamek/mcp_server.py, 10 tools)
        |  HTTP 402 -> pay -> X-PAYMENT
        v
 SESAME-K x402 server (FastAPI :8402)  -->  decisions hashed, merkle root anchored
        |  tx payload = request_id / SK1+root
        v
 Kaspa testnet-10
```
