# Extending SESAME-K / Etendre SESAME-K

Testnet-10 only. Not audited. / Testnet-10 uniquement. Non audite.

## 1. Add a paid signal in 4 steps / Ajouter un signal payant en 4 etapes

**EN** Example: the `funding` signal (`GET /v1/funding`, 0.3 KAS) follows the `/v1/sentiment` pattern.
**FR** Exemple : le signal `funding` (`GET /v1/funding`, 0,3 KAS) suit le patron de `/v1/sentiment`.

**Step 1 - price (`sesamek/config.py`)**: a default in `Settings.v1_prices` and an env override read in `load_settings`.
```python
v1_prices: dict = field(default_factory=lambda: {"sentiment": 0.2, "brief": 0.25, "funding": 0.3})
...
s.v1_prices = {..., "funding": float(g("PRICE_FUNDING", 0.3))}      # testnet refuses any price < 0.15 KAS (KIP-9)
```

**Step 2 - register the name (`sesamek/server.py`)**: add it to `V1`; `route()`, `price_sompi()` and `make_challenge()` follow.
```python
V1 = ("sentiment", "brief", "funding")
```

**Step 3 - serve the data (`serve_v1` + route)**: the 402 -> pay -> verify machinery is shared, you only add the payload.
```python
if name == "funding":
    from .intel import funding as fund
    data = await asyncio.to_thread(fund.get_funding, col.mock)
...
@router.get("/v1/funding")
async def v1_funding(request: Request, x_payment: str | None = Header(default=None),
                     payment_signature: str | None = Header(default=None)):
    x_payment, perr = resolve_payment(x_payment, payment_signature)
    if perr:
        return make_challenge(request.app.state.sk, "funding", perr, client_key(request))
    return await serve_v1(request.app.state.sk, "funding", x_payment, client_key(request))
```

**Step 4 - advertise + test**: description in `menu_items()` (`sesamek/app.py`; the web market and the agent card read it), name in `SignalName` (`sesamek/mcp_server.py`), a test next to `tests/test_funding_endpoint.py` (402 price, paid flow, replay refused).

### The kaspa402 way (separate provider, ~10 lines) / Via kaspa402 (fournisseur separe)
Any FastAPI app can sell a signal, see `examples/provider_whales.py` (port 8403, 0.2 KAS):
```python
from fastapi import FastAPI
from kaspa402 import Paywall

app = FastAPI()
pay = Paywall(app)            # mock by default; Paywall(app, mode="testnet", pay_to="kaspatest:...") for TN10

@app.get("/whales")
@pay(price_kas=0.2)
async def whales():
    return {"alerts": onchain.watch_whales(mock=True)[:5]}
```
Buy from it with the SESAME-K agent: `PROVIDERS=http://127.0.0.1:8403` then `./run.sh multi-provider` (mock) or `KASPA_MODE=testnet ./run.sh multi-provider` (spends ~0.45 KAS on TN10).

## 2. Add an MCP tool / Ajouter un outil MCP
**EN** Tools live in `sesamek/mcp_server.py`. A tool is an async function under `@mcp.tool()`; its docstring is what the LLM reads. Spending tools call `pay_checks(b, price_kas)` first (budget + ADMIN_TOKEN guard). Also list it in `MCP_TOOLS` (`sesamek/app.py`, agent card) and in `TOOLS` of `tests/test_mcp.py` and `tests/test_adk_wiring.py`.
**FR** Les outils sont dans `sesamek/mcp_server.py` : fonction async sous `@mcp.tool()`, la docstring est lue par le LLM. Un outil qui depense appelle d'abord `pay_checks`. Le lister aussi dans `MCP_TOOLS` et dans les tests.
```python
@mcp.tool()
async def get_funding() -> dict[str, Any]:
    """Buy /v1/funding (0.3 KAS): KAS perp funding rate + open interest."""
    b = await be()
    if (e := await pay_checks(b, 0.3)):
        return e
    sig, info = await b.agent.buy("funding")
    return {"ok": True, "funding": sig["data"], "txid": info["txid"], "explorer_url": info["url"]}
```
(`buy_signal(name="funding")` already covers it without a new tool.)

## 3. How proofs work / Comment marchent les preuves
- **Anchors**: every N decisions (`ANCHOR_EVERY`) the agent hashes the decisions into a Merkle root and sends a 0.2 KAS self-transaction whose payload is `SK1` + root. `GET /api/verify/<decision_id>` recomputes the hash, the Merkle path and reads the payload on-chain; edit one byte and it reports TAMPERED (`/api/trackrecord/tamper-demo`).
- **Payments** carry the challenge `request_id` (`sk_...`) as tx payload: payment and access are bound on-chain.
- **`pitch/PROOFS.md`** is generated, not hand-written: `./run.sh proofs` reads `pitch/txids-tn10.txt`, asks api-tn10.kaspa.org (read-only, 1 req/s) for each L1 txid and writes accepted flag, block time, outputs, decoded payload and the role. Anyone can re-run it or click the explorer links.
- **FR** Les ancres (racine de Merkle dans le payload d'une tx) prouvent l'ordre et le contenu des decisions ; `./run.sh proofs` regenere `pitch/PROOFS.md` depuis les txids reels du fichier `pitch/txids-tn10.txt`.

## 4. Security checklist / Checklist securite
- [ ] Keys only in `.env` (chmod 600), never in code, logs, tests, git or a prompt. `.env` is untracked.
- [ ] `ADMIN_TOKEN` set: mandatory in testnet for every spending / state-changing endpoint (`/api/agent/*`, `/api/anchor`, `/api/demo/*`, `/api/agent/buy-external`). Keep `HOST=127.0.0.1` without it.
- [ ] Testnet guard: only `kaspatest:` addresses, `KASPA_REST` must be a tn10 host, mainnet `kaspa:` refused everywhere (server, client, REST host guard). Mainnet public REST is read-only.
- [ ] KIP-9 floor: price >= 0.15 KAS on TN10 (storage mass), enforced in `load_settings` and by `kaspa402` (`PRICE_MODE=dynamic` never goes below it).
- [ ] Anti-replay: a txid and its challenge are consumed atomically; a replayed payment gets `payment_replayed`. Use a file DB (`DB_PATH` / `KASPA402_DB`) so it survives restarts.
- [ ] Spending cap: `MAX_KAS_PER_HOUR`; external buys only from URLs listed in `PROVIDERS`.
- [ ] Rate limits on 402 issuance and verification (`RL_*`).
- [ ] **No audit**: this code is a hackathon prototype, paper trading, testnet value only. Do not point it at mainnet funds.
