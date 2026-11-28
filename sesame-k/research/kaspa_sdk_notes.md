# Kaspa testnet-10 from Python (verified 2026-11-28)
Install: `python3 -m venv .venv && .venv/bin/pip install kaspa` -> kaspa 2.1.0, cp310 manylinux wheel (16 MB, no build). Python 3.10.12 OK.
Scripts: probe.py (keygen+connect+info+balance), send_test.py (build+sign with payload, synthetic UTXO, NOT submitted), watch.py (subscribe).
Keys: .env (0600, gitignored) KASPA_PRIVKEY / KASPA_ADDRESS. Address: kaspatest:qzkjjx0aqd2yrjcxqu430klw2p06lm24ug8cya7zats67vpfnq4fkvaphaw7e

## Connect (verified)
    c = RpcClient(resolver=Resolver(), network_id="testnet-10"); await c.connect()
    -> wss://vector-10.kaspa.green/kaspa/testnet-10/wrpc/borsh ; get_server_info: v2.1.0 synced, utxoindex True
    await c.get_block_dag_info()  # network testnet-10, dict with camelCase keys
Request args are dicts: get_balance_by_address({"address":a}) -> {'balance':0}; get_utxos_by_addresses({"addresses":[a]}) -> {'entries':[...]}.
Big miner addresses time out on get_utxos (RPC request timeout) - irrelevant for fresh addresses.

## Keys
    pk = PrivateKey.random()? -> not needed: probe.py uses Keypair.random(); PrivateKey(kp.private_key)
    addr = pk.to_address("testnet").to_string()   # kaspatest:...

## Faucet / explorer (web search; curl got 403/402 = bot protection, open in browser)
Faucet: https://faucet-tn10.kaspanet.io/  (older/alt listed: faucet-testnet.kaspanet.io; Discord #testnet for urgent)
Explorer: https://explorer-tn10.kaspa.org/   REST API (200 OK, usable): https://api-tn10.kaspa.org/ docs https://api.kaspa.org/docs
  e.g. /addresses/{addr}/balance, /transactions/{txid}, /info/blockdag
Sources: https://wiki.kaspa.org/en/testnets , https://kaspa.aspectron.org/faucets-mining.html

## Send with payload (build+sign VERIFIED on synthetic UTXO; submit untested: balance 0)
    res = await c.get_utxos_by_addresses({"addresses":[me]})
    out = create_transactions(network_id="testnet-10", entries=res["entries"], change_address=Address(me),
            outputs=[PaymentOutput(Address(dest), kaspa_to_sompi(1))],
            payload=b"req:abc123",          # bytes; shows as hex string in tx.transaction.payload
            priority_fee=0)                 # REQUIRED-ish: without it -> "must have Fees::SenderPays"
    for t in out["transactions"]:
        t.sign([PrivateKey(privkey_hex)])
        txid = await t.submit(c)
Gotchas: entries must be the RPC dict shape (address, outpoint{transactionId,index}, utxoEntry{amount,scriptPublicKey,blockDaaScore,isCoinbase}); scriptPublicKey is hex with 4-char version prefix "0000"+script. priority_fee must be int (Fees object rejected). Fee ~0.002 KAS for 1 in/2 out (mass 10501, 205600 sompi at default). Min output ~ dust; send >=0.2 KAS. Coinbase UTXOs need maturity.
Payload decode: bytes.fromhex(payload_hex) -> b"req:abc123".

## Detect incoming payment
1. Subscribe (verified connects): c.add_event_listener("utxos-changed", cb); await c.subscribe_utxos_changed([addr]); event data has added/removed UTXO entries (outpoint.transactionId + amount).
   Listener must keep the loop alive; resolver node may drop connection -> reconnect loop.
2. Polling fallback: get_utxos_by_addresses every 2-5s, diff on outpoint.
Payload is NOT in the UTXO. After seeing txid, fetch tx: GET https://api-tn10.kaspa.org/transactions/{txid} (field payload, hex) - or get_block with includeTransactions. Match payload to request id, amount >= price.
