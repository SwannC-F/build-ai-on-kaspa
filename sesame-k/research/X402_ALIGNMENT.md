# x402 alignment: SESAME-K vs the community Kaspa binding

Source: github.com/elldeeone/kaspa-x402, `main` at commit `aa75523b` (2026-11-26), standard and SDK **1.0.1**
(`@kaspa-x402/core` 1.0.1). Read-only via `gh api`: `protocol/spec/{kaspa-x402-v1,kaspa-exact-v2,http-profile,facilitator-profile,errors}.md`,
`protocol/vectors/exact/interop-v1.json`, `vectors/settlement-response/*.json`, `packages/core/src/{constants,network,headers}.ts`.
Not read: batch v3 internals, SilverScript sources, client/server SDK code, hash-chain profile (summarised from the spec index only).
Status of the upstream project (its own README): AI-assisted security review, funded Testnet-10 validation, **no independent audit**,
mainnet only by explicit opt-in. The `kaspa:` network namespace is "CAIP-style, not registered".

Our code: `sesamek/x402_compat.py` (pure functions) + `tests/test_x402_compat.py` (fixtures = upstream vectors). `server.py` is untouched.

## 1. What upstream defines

| Item | Value |
| --- | --- |
| x402 version | `x402Version: 2` on PaymentRequired and PaymentPayload (v1 envelopes rejected). SettlementResponse has no version field. |
| Scheme | `exact` (one-shot, default profile `standard-native`; optional `additive` KIP-10 head profile) and `batch-settlement` (covenant escrow + cumulative vouchers). |
| Network ids | `kaspa:mainnet`, `kaspa:testnet-10` only. Aliases (`mainnet`, `testnet-10`, `tn10`) must be rejected. |
| Asset / amount | `asset: "KAS"`; `amount` is a canonical uint64 decimal string in sompi (no floats, no leading zeros). |
| HTTP headers | `PAYMENT-REQUIRED` (402, base64 PaymentRequired), `PAYMENT-SIGNATURE` (retry, base64 PaymentPayload), `PAYMENT-RESPONSE` (200, base64 SettlementResponse). `X-PAYMENT` / `X-PAYMENT-RESPONSE` are "not part of this standard". Base64 of canonical (sorted-key, compact) JSON. |
| PaymentRequired | `{x402Version:2, resource:{url,description,mimeType}, accepts:[PaymentRequirements], error?, extensions?}`. Clients skip foreign entries; servers emit only binding entries. |
| PaymentRequirements (exact) | `scheme, network, amount, asset, payTo, maxTimeoutSeconds` (positive uint32) + `extra`: `binding:"kaspa-exact-v2"`, `profile`, `paymentFlow:"upfront"`, `finality:"accepted"\|"confirmed"` (mempool NOT sufficient), `transactionEncoding:"kaspa-sdk-safe-json-v2.0.0"`, `payToScriptPublicKey` (serialized spk derived from `payTo`). Optional `assetKind:"native"`, `assetDecimals:8`. |
| PaymentPayload (exact) | `{x402Version:2, accepted:<exact copy of the chosen requirement>, payload:{type:"exact-transaction", profile, payerAddress, transaction:<JSON string, safe-json projection>, transactionEncoding, paymentOutputIndex, requestHash, authorization:{version:"kaspa-x402-exact-request-authorization-v2", digest, inputIndex, expiresAt, signature(64B Schnorr)}}, extensions?}`. |
| Transaction (standard-native) | Version 0, signed by the payer, **NOT broadcast by the client**. Exactly one output to `payTo` of exactly `amount`, at most one change output, **empty payload**, zero lock time/gas, native subnetwork. `storageMass` mandatory. |
| Transaction id | Recomputed by the verifier: BLAKE2b-256 keyed `TransactionID` over the v0 preimage (signature scripts excluded). A convenience `id` in the JSON must equal it. Version 1 (additive) uses keyed BLAKE3. |
| Request authorization | Schnorr signature by the funding input key over `sha256(canonical JSON{scope,network,profile,transactionId,paymentOutputIndex,amount,payTo,payToScriptPublicKey,paymentRequirementsHash,requestHash,paymentIdentifier,challengeId,inputIndex,expiresAt})`. Binds the payment to one HTTP request. `expiresAt <= now + maxTimeoutSeconds`. |
| Facilitator | Optional, self-hosted: `GET /supported`, `POST /verify` (`{isValid,payer}` / `{isValid:false,invalidReason}`), `POST /settle`. Local additions `resource`, `requestHash` (mandatory for exact). Direct mode (server verifies and broadcasts itself) is first-class; no hosted facilitator is required. |
| Settle semantics | Verify with trusted-node UTXO data, atomically consume tx id (replay), **server broadcasts**, wait for `accepted` finality, only then run the handler, persist result, return `PAYMENT-RESPONSE`. Ambiguous broadcast stays consumed for reconciliation. |
| SettlementResponse | Success `{success:true, transaction:<txid>, network, payer, amount, extensions:{kaspa:{binding,profile,paymentOutputIndex,finality,transactionEncoding}}}`; failure `{success:false, errorReason, transaction:"", network, payer}`. |
| Error reasons | Public: `invalid_x402_version`, `invalid_scheme`, `invalid_network`, `invalid_payment_requirements`, `invalid_payload`, `invalid_transaction_state`, `unsupported_scheme`, `unexpected_settle_error`. |
| Memo / payload | Exact requires an **empty tx payload**. Binding of payment to a request is done by `requestHash` + signed authorization + `payment-identifier` extension, not by a tx memo. |
| Batch / SilverScript | `batch-settlement` (`binding:"kaspa-escrow-v3"`, template `kaspa-x402-escrow-v5`, head `head-v2`): payer funds a covenant escrow; each call carries a request-bound cumulative voucher (no on-chain output per call); provider claims later, refund after `refundTimeoutDaa`. Covenant fixtures compiled with SilverScript at pinned commit `3ed97333`. Sub-dust per-call prices are only possible here. |
| Additive profile | KIP-10 introspection head: payment is a successor-head increase of exactly `amount`; public borrower branch, so third parties can advance the head (liveness trade-off, documented upstream). |
| Versions / pins | Binding v1, exact v2, batch v3, hash-chain exact v1; Rusty-Kaspa 2.1.0 consensus harness; Node per `.node-version`. |

## 2. Field-by-field: our 402 body (server.py `make_challenge`) vs upstream

| Field | Ours today | Upstream | Bridge in `x402_compat` |
| --- | --- | --- | --- |
| `x402Version` | `1` | `2` | rendered as `2` |
| 402 header | `payment-required` = base64 of our v1 body | `PAYMENT-REQUIRED` = base64 of v2 PaymentRequired | `payment_required_headers()` |
| `scheme` | `exact` | `exact` | same |
| `network` | `kaspa-testnet-10` | `kaspa:testnet-10` | mapped; `kaspa-mainnet`/others raise `invalid_network` |
| `asset` | `KAS` | `KAS` | same |
| amount | `maxAmountRequired` (decimal string) + `amountKAS` | `amount` (decimal string) | renamed; `amountKAS` dropped |
| `payTo` | `kaspatest:...` | same | same |
| `resource` | string path (`/signal/x`) | object `{url,description,mimeType}` at the top level | built from our `resource`, `description`, `mimeType` |
| `description`, `mimeType` | inside the accept | inside `resource` | moved |
| timeout | `extra.expires_at` (epoch s) | `maxTimeoutSeconds` (relative uint32) | `expires_at - now`, min 1 |
| `extra` | `request_id`, `payload_hex`, `expires_at`, `min_confirmations` | `binding, profile, paymentFlow, finality, transactionEncoding, payToScriptPublicKey` (+ unknown fields ignored) | upstream fields generated; ours preserved under `extra.sesamek` |
| `payToScriptPublicKey` | absent | required | derived from the bech32 address (Schnorr, ECDSA, P2SH); verified against upstream vectors; omitted for mock placeholder addresses |
| finality | `min_confirmations` (0 = mempool) | `accepted` or `confirmed`; mempool not sufficient | 0 -> `"mempool"` (honest, not spec-valid), >=1 -> `accepted`, >1 -> `confirmed`; `strict=True` forces `accepted` |
| `error` | `payment_required` / our codes | public reason set | `ERROR_MAP` / `to_wire_error()` |

## 3. Field-by-field: payment presentation

| Aspect | Ours (`X-PAYMENT`) | Upstream (`PAYMENT-SIGNATURE`) | Bridgeable? |
| --- | --- | --- | --- |
| Header | `X-PAYMENT` raw txid or base64 `{txid, request_id}` | base64 PaymentPayload | `parse_payment_header()` accepts both |
| Who broadcasts | The **client** broadcasts, header carries the txid | The **server** broadcasts the signed tx in the header | Parsed, flagged `needs_broadcast=True`; the server needs a submit path (`chain.py` real mode, untested, TN10) |
| Binding payment to challenge | tx payload bytes == `request_id` (hex of `sk_...`) | **tx payload must be empty**; binding via `requestHash` + signed authorization | **No.** The two are mutually exclusive on-chain. Native payments carry our `request_id` only through the echoed `accepted.extra.sesamek.request_id`; the server then has to accept "amount to payTo + unspent challenge" instead of "payload == request_id" for native payments |
| txid | Looked up on TN10 REST | Recomputed locally from the JSON (BLAKE2b) | Implemented (`txid_v0`), matches the vector |
| Request authorization (Schnorr) | none | mandatory | **Not verified** (no secp256k1 Schnorr dep; flagged in `ParsedPayment.warnings`). Do not trust native payments for access until implemented or delegated to a facilitator |
| Mainnet | refused (`kaspa:` addresses) | allowed with opt-in | refused (`invalid_network`) |
| Replay | txid unique + challenge consume | txid consumed once per trust domain | same intent; ours unchanged |
| Response | JSON body `paid{txid,...}` + our signature | `PAYMENT-RESPONSE` SettlementResponse | `settlement_response()`, `payment_response_headers()` |
| Errors | `payment_*` codes in body | public reasons | `ERROR_MAP` |

## 4. Deviations we keep (and why)

1. Tx-payload memo binding (`payload == request_id`) stays for our legacy flow. It is stronger for us (no signed authorization infrastructure) but it is incompatible with upstream `exact`, which forbids a non-empty payload.
2. Client-broadcast + txid: simple, works in mock, matches REST-lookup verification. Upstream's sign-only flow needs server-side broadcast.
3. Zero-confirmation (`min_conf = 0`) is advertised as `finality: "mempool"`, which a strict upstream client will not accept; this is deliberate honesty, not compliance.
4. Mainnet is refused everywhere (hackathon rule), although the upstream spec allows it.
5. Batch / SilverScript is out of scope for SESAME-K now. It is the right answer for sub-cent per-call prices (no per-call output) but requires covenant tooling, an audit and a funded escrow; mention as roadmap, not as a feature.

## 5. Integration notes (for whoever edits `server.py`)

- Backward compatible by design: `parse_payment_header(value).legacy_header()` returns the base64 `{txid, request_id}` that the current `verify_payment()` already parses. Legacy raw txid and base64-JSON stay valid; `test_legacy_parse_equals_server_parse_payment` pins equality with `server.parse_payment`.
- Minimal wiring: in `make_challenge` add `**payment_required_headers(body)` (keep the v1 JSON body so existing tests pass; but the existing assertion `json.loads(b64decode(headers["payment-required"])) == body` in `tests/test_402.py` then fails: either keep `payment-required` as v1 and expose the v2 only under an extra header, or update that test). In the routes read `PAYMENT-SIGNATURE` as well as `X-PAYMENT`.
- Native-flow completion (not done, needs an owner): (a) broadcast `ParsedPayment.transaction` on TN10 (new chain method, mock + real), (b) relax "tx payload == request_id" to "request_id from `accepted.extra.sesamek`" only for `native` payments, (c) verify the Schnorr request authorization (or call an upstream facilitator `/verify`), (d) emit `PAYMENT-RESPONSE`.
- All real-chain paths here are untested: no funded TN10 key; the module only checks wire shapes and cryptographic ids against upstream documented vectors.
- Do not describe SESAME-K as "x402-compliant Kaspa". Accurate wording: "our flow is x402-style; a compatibility layer renders the upstream x402 v2 exact/standard-native challenge and parses its payment shape; settlement is not yet end-to-end compatible".

## 6. Verification performed

Tests (`tests/test_x402_compat.py`) assert against upstream documented data: the standard-native transaction id (`7489e176...c4a7`), the requirements hash of the additive vector (`cb65bf5e...9437`), address to scriptPublicKey for a Schnorr (v0) and a P2SH (v8) address, the failure SettlementResponse vector, plus rejection cases (mainnet, wrong scheme/profile, tampered tx, wrong recipient script, bad index) and legacy compatibility.
