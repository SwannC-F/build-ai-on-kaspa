# kaspa402

**EN** HTTP 402 paywalls paid in KAS on **Kaspa testnet-10**, in about 10 lines. Extracted from SESAME-K (which now imports it).
**FR** Paywalls HTTP 402 payés en KAS sur le **testnet-10 de Kaspa**, en une dizaine de lignes. Extrait de SESAME-K (qui l'importe désormais).

> **Testnet only / Testnet uniquement.** Not audited / non audité. Aligned with the community `kaspa-x402`
> (field names, headers), **not certified** against it / aligné avec `kaspa-x402` communautaire, **non certifié**.

## Quickstart (EN) / Démarrage (FR)

Provider / fournisseur, `examples/hello_paywall.py` (9 lines / lignes):

```python
from fastapi import FastAPI
from kaspa402 import Paywall

app = FastAPI()
pay = Paywall(app)   # mock by default; KASPA402_MODE=testnet KASPA402_PAY_TO=kaspatest:... for Kaspa testnet-10


@app.get("/joke")
@pay(price_kas=0.2)
async def joke():
    return {"joke": "A DAG walks into a bar. Ten blocks per second later, it has already left."}
```

Consumer / consommateur: `Kaspa402Client` pays the 402 and retries / paie le 402 puis réessaie.

```python
async with Kaspa402Client.mock("http://127.0.0.1:8403") as c:   # real TN10 wallet: Kaspa402Client.from_env()
    r = await c.get("http://127.0.0.1:8403/joke")                # 402 -> pay -> 200
```

Demo: `./run.sh hello` (mock, no key, no network / sans clé ni réseau). Tests: `.venv/bin/python -m pytest -q tests/test_kaspa402.py`.

## How it works / Fonctionnement

1. No payment -> `402`, JSON v1 body + `payment-required` (b64 v1) + `payment-required-v2` (upstream `kaspa-x402` shape). The challenge `request_id` is the memo to pay with.
   Sans paiement -> `402` avec corps v1 et deux en-têtes ; le `request_id` est le mémo à payer.
2. The client sends **KAS to `payTo`, tx payload = `request_id`**, then retries with `X-PAYMENT: <txid>` (`PAYMENT-SIGNATURE` accepted in legacy shape).
   Le client paie `payTo` avec le `request_id` en payload puis réessaie avec `X-PAYMENT`.
3. The provider checks: txid format (before any lookup), anti-replay (txid + challenge consumed atomically), TTL, `payTo`, amount >= price,
   payload == `request_id`, bound to the route, no mainnet address. Tx not indexed yet -> `402 payment_pending` (the client retries the **same** header with backoff).
   Le serveur vérifie format, rejeu, TTL, destinataire, montant, payload, route ; `payment_pending` tant que l'indexeur est en retard.
4. `200` carries `PAYMENT-RESPONSE` (upstream SettlementResponse shape), `x-k402-txid`, `x-k402-verify-ms`; the handler can read `request.state.k402`.

| Module | Role |
|---|---|
| `server.py` | `Paywall(app)`, `@pay(price_kas=...)`, `pay.gate(request, sompi)`, `/.well-known/kaspa402`, mock payer endpoint (mock only) |
| `client.py` | `Kaspa402Client` (auto-pay, `payment_pending` backoff, guards: `kaspatest:` only, `max_price_kas`), `RemoteMockWallet` |
| `kip9.py` | price floor + storage-mass check (`calculate_storage_mass` of the kaspa SDK when installed, formula otherwise) |
| `core.py` | challenge / parse / verify, shared with `sesamek.server` |
| `backends.py` | `Tn10Rest` (read-only TN10 REST, 1 req/s, host guard); mock = `sesamek.chain.MockChain`; any object with `async get_tx(txid)` works |
| `x402_compat.py` | upstream v2 shapes, headers, address scripts, txid recompute (moved from sesamek, same module object) |

Config / config: `KASPA402_MODE` (`mock`|`testnet`), `KASPA402_PAY_TO`, `KASPA402_REST`, `KASPA402_DB` (sqlite file; in-memory by default, so replay protection is lost on restart: set a file in testnet).

## Security notes / Notes de sécurité

- **Testnet only.** `kaspatest:` addresses only, mainnet `kaspa:` refused everywhere (server, client, REST host guard). Tests use mock or a fake backend; nothing here moves real value.
  **Testnet uniquement**, mainnet refusé partout.
- **KIP-9 floor.** Kaspa L1 storage mass rejects small payments (measured on TN10: 0.01 and 0.05 KAS not payable, 0.2 KAS and above fine). In testnet mode `@pay(price_kas=...)` **refuses prices below 0.15 KAS** (`Kip9Error`); mock mode only warns. Sub-cent per-call prices need covenants/batching, not L1 exact payments (roadmap, not a feature).
  **Plancher KIP-9** : en testnet, prix < 0,15 KAS refusé.
- **Not audited.** Verification is by tx lookup (REST indexer, 6-15 s lag on TN10), zero-confirmation by default (`min_conf=0`): a payment seen in the mempool unlocks access. Do not sell anything irreversible behind it.
  **Non audité** ; 0-conf par défaut.
- **Memo binding, not upstream "native" exact.** We bind payment to the request by tx payload == `request_id` and a client-broadcast txid. Upstream `exact` forbids a payload and uses a signed, unbroadcast tx + Schnorr authorization: a native `PAYMENT-SIGNATURE` payload is parsed and **refused** (`payment_native_unsupported`). See `research/X402_ALIGNMENT.md`.
- Rate limits per client (challenges, verifications), bounded open-challenge table, txid format checked before any lookup (no URL steering). The mock payer endpoint exists in mock mode only.
- The wallet key (`Kaspa402Client.from_env()`) is read from `.env` / environment (`KASPA_PRIVKEY`) by `sesamek.config`, never printed or logged; use a throw-away testnet key.

## Known limits / Limites connues

- `kaspa402` still imports `sesamek.chain` (MockChain, KIP-9 helper), `sesamek.store` (sqlite ledger) and `sesamek.ratelimit`: standalone packaging needs those three moved/vendored.
- `Tn10Rest` is verified offline (mock transport) and `KaspaTN10` (payer) by SESAME-K's TN10 runs; a `Paywall` in testnet mode on a fresh server has not been run live in this step.
- One price per route, KAS only, one `exact` scheme, no facilitator, no batch/covenant mode.
