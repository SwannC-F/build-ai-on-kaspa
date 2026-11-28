"""Dry-run build+sign with a SYNTHETIC utxo owned by our key (never submitted)."""
import sys; sys.path.insert(0, "research")
from probe import load_env
from kaspa import (PrivateKey, PaymentOutput, Address, create_transactions, kaspa_to_sompi,
                   pay_to_address_script, Fees, FeeSource)
d = load_env(); pk = PrivateKey(d["KASPA_PRIVKEY"]); me = Address(d["KASPA_ADDRESS"])
spk = pay_to_address_script(me)
# RPC-shaped entry; scriptPublicKey hex = 4-hex-char version ("0000") + script
fake = {"address": me.to_string(), "outpoint": {"transactionId": "11"*32, "index": 0},
        "utxoEntry": {"amount": kaspa_to_sompi(5), "scriptPublicKey": "0000"+spk.script,
                      "blockDaaScore": 1, "isCoinbase": False, "covenantId": None}}
res = create_transactions(network_id="testnet-10", entries=[fake], change_address=me,
        outputs=[PaymentOutput(me, kaspa_to_sompi(1))], payload=b"req:abc123",
        priority_fee=0)
for t in res["transactions"]:
    t.sign([pk])
    print("txid", t.id, "fee", t.fee_amount, "payload", t.transaction.payload)
print(res["summary"])
