import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import proofs_verify as pv  # noqa: E402

T = "a" * 64
LINES = f"""# c
faucet  1000 KAS -> agent  {T}  https://explorer-tn10.kaspa.org/txs/{T}
x402 pay 0.25 KAS  {'b'*64}  payload "sk_1"  https://explorer-tn10.kaspa.org/txs/{'b'*64}
anchor SK1 + merkle root {'c'*64}  {'d'*64}  https://explorer-tn10.kaspa.org/txs/{'d'*64}
L2 address 0xabc  https://explorer.galleon-testnet.igralabs.com/tx/0x12
"""


def test_parse():
    r = pv.parse_txids(LINES)
    assert [x[1] for x in r] == ["faucet", "x402 pay", "anchor"]
    assert r[2][0] == "d" * 64


def test_payload():
    assert pv.decode_payload("736b5f6639") == "sk_f9"
    assert pv.decode_payload(None) == "-"
    assert pv.decode_payload("534b31" + "ab" * 32) == "SK1 + root " + "ab" * 32


def test_summarize_and_render():
    tx = {"is_accepted": True, "accepting_block_time": 1795861447035, "payload": "736b5f31",
          "outputs": [{"amount": 25000000, "script_public_key_address": "kaspatest:qqrjwd0nngnalyxjma76"}]}
    s = pv.summarize(tx)
    assert s["accepted"] == "oui" and "0.25 KAS" in s["outs"] and s["payload"] == "sk_1"
    assert pv.summarize(None)["accepted"] == "non trouvé"
    md = pv.render([{"txid": T, "role": "faucet", **s}], "now")
    assert "1/1" in md and "Comment vérifier" in md
