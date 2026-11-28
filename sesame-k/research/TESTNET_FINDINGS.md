# TN10 live findings (28/11/2026, ~11:30): MUST be applied to sesamek

1. **KIP-9 storage mass sets the minimum price on L1.** Computed with the SDK (`kaspa.calculate_storage_mass`, std limit `maximum_standard_transaction_mass()` = 100 000):
   | price | 1 in -> pay + change | exact UTXO 1 in -> 1 out |
   |---|---|---|
   | 0.01 KAS | 1 000 000 (rejected) | 230 770 (rejected) |
   | 0.05 KAS | 200 000 (rejected) | 11 321 |
   | 0.1 KAS | 100 000 (limit) | 2 913 |
   | 0.2 KAS | 50 000 OK | 739 |
   | 0.25 KAS | 40 000 OK | 475 |
   Creating a small exact UTXO costs the same C/value storage mass, so pre-splitting into 0.05 KAS UTXOs is not possible either.
   => Default prices: sentiment 0.2, brief 0.25, orderbook 0.2, volatility 0.3. Server must refuse to configure a price < 0.15 KAS on testnet.
   Pitch: "about half a cent per call; sub-cent calls later via Toccata covenants (KIP-16/17/20), conditional."
2. **Verification lag:** the api-tn10 REST indexer saw the tx after ~6-15 s. With 6 tries the first real payment was rejected (`payment_invalid`) although on chain. Fix: testnet polling >= 30 tries, a distinct `payment_pending` code, the agent retries the same X-PAYMENT, and the agent HTTP client timeout >= 90 s (was 30). Faster path: wRPC / mempool check (NEXT).
3. **Verify right after anchoring** returned `match:false, anchored:true` (indexer lag). The on-chain payload `SK1`+root matched exactly 5 s later. The UI must show "en attente d'indexation", not NO MATCH.
4. Real flow measured: 402 -> pay 0.25 KAS -> verified -> brief -> paper decision -> anchor SK1. Fee ~0.002 KAS per payment. Unlock 9.1 s (REST). Proof txids: pitch/txids-tn10.txt.
5. In testnet mode, spending endpoints require ADMIN_TOKEN (403 otherwise): this is intended.
