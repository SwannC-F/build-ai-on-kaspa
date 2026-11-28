# SESAME-K local website (`web/`)

Static site (HTML + CSS + ES module, no build step, no CDN, French UI). Served by the FastAPI app under `/site`
(integrator task). All fetches use **relative URLs** (`/api/...`, `/signal/...`, `vendor/kaspa/...`), so it only works when the
page is served by the SESAME-K server (same origin). Testnet-10 only, paper only, **no private key anywhere in the browser**.

## Files
| File | Role |
|---|---|
| `web/index.html` | tabs: Accueil, Reseau Kaspa, BlockDAG 3D, Portefeuille, Marche des signaux, Agent IA, Track record, Vault (+ lien "Explorateur" vers `/site/explorer.html`, page separee) |
| `web/style.css`, `web/app.js` | dark theme (same tokens as `sesamek/static/dashboard.html`), all logic |
| `web/vendor/kaspa/` | `kaspa.js`, `kaspa_bg.wasm` (3 MB), `LICENSE`: official Kaspa WASM SDK v2.1.0, **RPC-only web build** copied from `kaspa-js-sdk/kaspa-wasm32-sdk/web/kaspa-rpc/` |

## Mounting (integrator)
```python
from fastapi.staticfiles import StaticFiles
app.mount("/site", StaticFiles(directory=Path(__file__).parent.parent / "web", html=True), name="site")
```
- Mount **after** the API routes. `/site/` must serve `index.html`; `html=True` does that. Add `Path("/site")` redirect from `/` if wanted.
- `.wasm` should be `application/wasm`; the site fetches the file as an ArrayBuffer and passes it to the initializer, so a wrong MIME type is harmless.
- CSP, if any: `script-src 'self' 'wasm-unsafe-eval'`, `connect-src 'self' wss:` (the Resolver returns public `wss://` TN10 nodes and the resolver HTTPS URLs).

## Direct Kaspa connection (Reseau tab and Portefeuille balance)
`import("./vendor/kaspa/kaspa.js")`, `RpcClient({resolver: new Resolver(), networkId: "testnet-10"})`, read-only calls only:
`getServerInfo`, `getBlockDagInfo` (virtualDaaScore every 2 s, BPS = DAA delta / seconds over a ~24 s window), `getFeeEstimate` and
`estimateNetworkHashesPerSecond` (every 10 s), and for the wallet `getBalanceByAddress` / `getUtxosByAddresses`.
If the connection fails (Resolver down, no network, 15 s timeout) the page falls back to `GET /api/kaspa/features` (polled every 5 s) and says so in the source badge.
Status: **written against the SDK typings, not yet exercised in a real browser against a live TN10 node** (the Resolver has no SLA for testnet-10).

## Backend API the site expects
Legend: EXISTS = in `sesamek/app.py` / `server.py` today. NEW = to implement. Spending routes honour `X-Admin-Token` exactly like the existing `admin_denied()`.
The token field (top right) lives in `sessionStorage["sk_admin"]` only (same key as the dashboard), and is sent only on spending routes.

### Existing
| Route | Used for |
|---|---|
| `GET /api/mode` | `{mode:"real"|"mock", network}` badge |
| `GET /api/state` | `auto`, `decisions[]` (Agent tab) |
| `POST /api/agent/step`, `POST /api/agent/auto {on}`, `POST /api/agent/burst {n:5}`, `POST /api/anchor`, `POST /api/demo/killer` | Agent tab buttons (admin; 429 `{error:"cooldown",retry_after_s}` is displayed) |
| `GET /signal/ticker`, `GET /signal/{name}`, `GET /v1/sentiment`, `GET /v1/brief` | step 1 of the x402 flow: the browser calls the **unpaid** path and expects `402` with `{accepts:[{maxAmountRequired (sompi), payTo, extra.request_id}]}` |

### NEW (all JSON, GET unless noted)
1. **`GET /api/kaspa/features`** (free, cached 5-30 s, read-only, mainnet REST `api.kaspa.org` or fixture in mock)
   ```json
   {"mock": true, "network": "kaspa-mainnet|mock-fixture", "ts": 1764316800,
    "daa": 604396941, "bps": 10.0,
    "fee_sompi_per_gram": {"priority": 100, "normal": 100, "low": 100},
    "hashrate_hs": 1.2e18, "price_usd": 0.05}
   ```
   Any scalar field is shown in the "Features reseau" table; `daa/bps/fee_sompi_per_gram/hashrate_hs` feed the counters when WASM is unavailable.
   `bps` = DAA delta between two samples (fall back to `null` if only one sample).
2. **`GET /api/wallet`** (free). Public data only, never a key.
   ```json
   {"mock": true, "network": "kaspa-testnet-10", "agent_addr": "kaspatest:...", "server_addr": "kaspatest:...",
    "balance_kas": 0.0, "server_balance_kas": 0.0,
    "utxos": [{"txid": "<64hex|mock_...>", "index": 0, "amount_kas": 0.25}],
    "faucet_url": "https://faucet-tn10.kaspanet.io/"}
   ```
   `faucet_url` is TO CONFIRM (the page labels it so). In real mode with a `kaspatest:` agent address the page re-reads balance and UTXOs directly over WASM and shows the source.
3. **`GET /api/x402/menu`** (free)
   ```json
   {"network": "kaspa-testnet-10", "payTo": "kaspatest:...",
    "items": [{"name": "ticker", "path": "/signal/ticker", "kas": 0, "description": "..."},
              {"name": "orderbook", "path": "/signal/orderbook", "kas": 0.2, "description": "..."},
              {"name": "volatility", "path": "/signal/volatility", "kas": 0.3, "description": "..."},
              {"name": "sentiment", "path": "/v1/sentiment", "kas": 0.2, "description": "..."},
              {"name": "brief", "path": "/v1/brief", "kas": 0.25, "description": "..."}]}
   ```
   Derive from `s.prices`, `s.v1_prices`, `route(name)` (same data as `/signal/quote`).
4. **`POST /api/x402/buy`** body `{"name": "<menu name>"}` (**admin**, spends, budget-capped). Browsers cannot pay (no key), so the backend runs `Agent.buy(name)` (402 -> pay -> `X-PAYMENT` -> 200) and returns:
   ```json
   {"ok": true, "name": "orderbook", "txid": "...", "request_id": "sk_...", "kas": 0.2, "mode": "mock|real",
    "total_ms": 812, "unlock_ms": 140, "url": "https://explorer-tn10.kaspa.org/txs/<txid>|null", "signal": { "...200 body..." }}
   ```
   Errors: 401/403 admin, 400 unknown name, 402-style `{error:"budget exhausted"}` as 409. The flow animation shows: (1) a real unpaid GET (the 402 the browser gets is illustrative and counts toward the per-client challenge rate limit), (2) payment time = `total_ms - unlock_ms`, (3) verification = `unlock_ms`, (4) `total_ms`.
5. **`GET /api/trackrecord`** (free; may query the chain, cache a few seconds) = `trackrecord.verify_track_record(store, chain, pnl=None)` unchanged:
   `{mode, batches:[{batch_id, txid, url, n_decisions, stored_root, recomputed_root, onchain_root, status: VALID|TAMPERED|MISSING_ON_CHAIN, reason}], unknown_onchain_anchors, summary:{decisions_total, decisions_anchored, decisions_verified, pct_verified, batches_valid, batches_tampered, batches_missing, pnl_paper:{pnl_net, win_rate, ...}}, generated_at}`.
6. **`GET /api/trackrecord/tamper-demo`** (free, read-only, never mutates the log) = `trackrecord.tamper_demo(store, chain)`:
   `{mutated_decision, mutation, before:"VALID", after:"TAMPERED", result, real_log_modified:false}` or `{error:"no_anchored_batch", hint}`.
7. **`GET /.well-known/agent.json`** (free). Shown on the home page; any subset of
   `{name, version, description, address (kaspatest:), payment:{scheme:"x402", network, asset:"KAS", menu:"/api/x402/menu"}, skills:[{name}], mcp:{...}}`.
8. **`GET /api/integrations`** (free, optional; the page degrades to a hint when missing):
   `{"mcp": {"tools": 8, "transport": "stdio|streamable-http", "command": "./run.sh mcp"},
     "adk": {"agent": "sesame_k_trader", "model": "gemini-2.5-flash", "key_present": false, "command": "./run.sh adk-demo"}}`.
   `key_present` is a boolean only, never the key.

## Security notes
- No private key, seed or `.env` value is ever read, bundled or displayed by the site; tests assert the strings used for private keys appear nowhere under `web/`, vendored SDK included.
- External URLs in first-party files are limited to the TN10 explorer and faucet links; the only network calls are same-origin and the WASM Resolver websocket.
- All server text is inserted through an escaping helper (`esc`), never raw.
- Untested real paths (mark in demo): real `POST /api/x402/buy` payment, WASM balance/UTXO read of a funded address, explorer URL shape (`/txs/<id>`, `/addresses/<addr>`).

## Integration status (2026-11-28)
All routes above are implemented in `sesamek/app.py` and the site is mounted at `/site/` (redirect `/site` -> `/site/`).
`GET /api/wallet` adds `utxo_count`; `GET /api/kaspa/features` returns the `kaspa_features` payload plus the flat fields above (`daa` is null: no wRPC feed yet).
Tests: `tests/test_integration_site.py`. `PRICE_SENTIMENT` default is now 0.2 KAS (KIP-9 storage mass: nothing below ~0.15 KAS is payable on L1; measured on TN10).


## Notes d'interop et de démo (revue)
- **x402 en-têtes** : l'en-tête standard `PAYMENT-REQUIRED` porte le corps legacy v1 (`x402Version:1`), la forme v2 amont est dans `payment-required-v2` (choix documenté dans `research/X402_ALIGNMENT.md`). Un client x402 v2 strict doit lire `payment-required-v2` ou le corps JSON. Le règlement natif v2 n'est pas implémenté.
- **Jeton admin** : `./run.sh site` fixe `MOCK_LOOPBACK_OPEN=1` : en mode mock et pour un client loopback sans en-tête de proxy, le jeton n'est pas exigé (rien n'est dépensé). Ignoré en mode testnet.
- **Réseau** : le WASM direct n'est utilisé que si `/api/mode` répond `real`; en mock le site ne contacte aucun hôte externe.
- `/api/trackrecord` et la carte agent sont mis en cache 30 s (invalidé à chaque événement) et les ancrages confirmés ne sont pas relus.

## Onglet « BlockDAG 3D » et visuels d'accueil (2026-11-28)
- `web/dag3d.js` : rendu 3D maison sur canvas 2D (projection perspective, orbite souris, molette, brouillard de profondeur, halos pré-rendus), aucune bibliothèque. ~400 blocs max, 1 à 3 parents, 7 voies en parallèle. Cadence = `net.bps` (WASM ou `/api/kaspa/features`), 10 par défaut si inconnue. Pause hors onglet / onglet masqué.
- Nos transactions viennent de `GET /api/state` (`payments`, `batches`, sondé toutes les 4 s tant que l'onglet est ouvert) : paiements = impulsions turquoise, ancrages SK1 = bloc doré verrouillé. Clic = txid, rôle, lien `https://explorer-tn10.kaspa.org/txs/<txid>` (mock : lien montré mais signalé fictif).
- « Simuler un paiement » : mock = animation locale (rien n'est dépensé) ; testnet = `POST /api/x402/buy {"name":"orderbook"}` avec le jeton admin du champ existant.
- `web/home.js` : carrousel du deck v3 (9 diapositives, flèches, points, défilement auto 5 s, pause au survol), pause de la vidéo hors Accueil.
- Médias : `GET /site-media/<nom>` (lecture seule, liste blanche exacte : `SESAME-K-explainer-20s.webm`, `explainer-storyboard.png`, `s-1.png` à `s-9.png` pris dans `pitch/` et `pitch/v3-render/`) ; tout autre nom, y compris traversée de chemin, répond 404. Le webm (10 Mo) n'est pas copié dans `web/`.
- `app.js` charge ces deux modules par `import()` dynamique (reste un script simple pour `node --check`) ; un échec n'affecte pas les autres onglets.
- Tests : `tests/test_web_3d.py`.

## Vault tab (human mandate, read-only) + SKC card
- `GET /api/vault` (free, read-only, always 200): `vault.summary(vault.Store())` merged with `await vault.verify(sk.chain, Store())`, plus `badge` (`MANDAT VÉRIFIÉ` / `MANDAT ALTÉRÉ` / `MANDAT RÉVOQUÉ` / `EN ATTENTE` / `AUCUN MANDAT`). No vault file: `{state:"NO_GRANT", label:"AUCUN MANDAT", active:false}`. The state file is `VAULT_STATE` or `data/vault.json`; `./run.sh site|demo-day|run-server` export `VAULT_STATE` when `data/vault.json` exists (`VAULT_STATE=` empty disables).
- The tab shows an animated SVG (Humain/coffre -> mandat SKV1 -> Agent IA -> paiements x402 -> Kaspa, kill switch SKV0, sweep SKV2), granted/used/swept/remaining, the policy, its sha256 and the on-chain hash, the grant/revoke/sweep links. There is NO grant/revoke button: the vault key stays in the CLI (`scripts/vault_cli.py`), the tab prints the commands.
- Agent tab: each decision shows its vault policy hash (`decision.vault.policy_hash`) and the `vault_why` refusal code when the econ gate skipped on the mandate.
- SKC card (static): contract `0xA5cDf2f6e168B06521de2305a77954698be52377` on Igra Galleon testnet, link to explorer.galleon-testnet.igralabs.com.
- Every txid shown in the site is also linked to the local explorer page `/site/explorer.html#tx=<txid>` (page owned by another task).
- Deck carousel: 10 slides (`/site-media/s-1..s-10.png`, whitelist `N_SLIDES` in `sesamek/app.py`).
