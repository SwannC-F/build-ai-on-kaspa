"""Builds pitch/SESAME-K-Pitch-v3-EN.pptx: the English version of the v3.1 deck (same layout, same 10 slides).
Reads build_deck_v3.py, swaps every French string for its English version, drops the one-pager, and runs it.
Run: python pitch/make_deck_v3_en.py   (needs python-pptx + lxml)"""
import os
import re
import sys

D = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(D, "build_deck_v3.py"), encoding="utf-8").read()
src = src.split("# ================================================================ ONE-PAGER")[0]

NOTES = [
    """[0:00-0:12 · 12 s] An AI agent has no credit card. HTTP 402, "Payment Required", has existed since 1997, yet almost nobody uses it per request. Kaspa makes it realistic.
[Action: none. Server already running, browser on the demo on screen 2.]""",
    """[0:12-0:24 · 12 s] SESAME-K: an AI agent that buys its market signals in KAS, per call, and anchors its decisions (a Merkle root) on Kaspa. ADK acts, MCP gives it tools.
[Action: none.]""",
    """[0:24-0:40 · 16 s] Upstream, a human and their vault give the agent a mandate. A Google ADK agent calls ten MCP tools, which hit our x402 server, which gets paid on Kaspa testnet-10. Intel on top; a second provider at the bottom.
[Action: none, let the diagram speak.]""",
    """[0:40-0:55 · 15 s] The payment, in four steps. The agent asks; the server answers 402 with a price, 0.2 to 0.3 KAS. A signed Kaspa transaction; on-chain check, six to nine seconds. Signal delivered, 200 OK. Fee: about 0.002 KAS.
[Action: none. Mention the native kaspa-x402 path only if asked.]""",
    """[0:55-1:40 · 45 s, talk LITTLE] Live demo on the real testnet-10. One: the Kaspa network, read live. Two: I buy a brief for 0.25 KAS; I stay quiet for six to nine seconds. Three: I anchor the root, then the track record.
[Hard cut: if not VALID by 1:30, say honestly it is a REPLAY, run ./run.sh stage-replay, move to the next slide.]""",
    """[1:40-2:00 · 20 s] And the proof. Every decision is hashed; the Merkle root is anchored in a Kaspa transaction with the prefix SK1. We recompute the root from the log and compare it to the chain: VALID. I change one decision: TAMPERED. Any tampering is detected.
[Action: Track record tab: VALID, then the tamper demo -> TAMPERED.]""",
    """[2:00-2:15 · 15 s] The human stays in control: their vault gives the agent a 2 KAS mandate, anchored on Kaspa. A 0.3 KAS purchase, above the 0.25 cap, is refused. Kill switch: the agent stops and the rest goes back to the vault.
[If asked: the rule is enforced by the agent's software and provable on-chain, not enforced by the chain; Toccata covenants are the roadmap.]""",
    """[2:15-2:32 · 17 s] Why Kaspa fits. Ten blocks per second. Measured fees: about two thousandths of a KAS per call, one percent of the signal price. And the KIP-9 rule rejects 0.01 and 0.05 KAS payments, floor around 0.15; hence our prices of 0.2 and 0.25.
[Sub-cent prices through Toccata covenants: roadmap only, conditional.]""",
    """[2:32-2:48 · 16 s] So anyone can sell: kaspa402, eight lines, a paid API in KAS. Our agent also bought from a second provider for 0.2 KAS. And our SKC token is deployed on Igra Galleon testnet, with verified source.
[Do not run ./run.sh hello on stage.]""",
    """[2:48-3:00 · 12 s] An agent that pays and proves, on Kaspa, under a human mandate. Fourteen verified transactions, hundreds of tests. Testnet, not audited, everything is verifiable: scan it.
[Leave this slide up for questions; the QR opens the SK1 anchor transaction on the testnet-10 explorer.]""",
]
blocks = list(re.finditer(r'base\(prs, """[\s\S]*?"""\)', src))
assert len(blocks) == len(NOTES), f"expected {len(NOTES)} notes, found {len(blocks)}"
for m, en in reversed(list(zip(blocks, NOTES))):
    src = src[:m.start()] + f'base(prs, """{en}""")' + src[m.end():]

PAIRS = [
    ('"Testnet-10 uniquement · non audité · paper trading"', '"Testnet-10 only · not audited · paper trading"'),
    ('"BUILD AI ON KASPA · FINANCE × IA"', '"BUILD AI ON KASPA · FINANCE × AI"'),
    ('["Un agent IA", "n\'a pas de", "carte bancaire."]', '["An AI agent", "has no", "credit card."]'),
    ('["HTTP 402 « paiement requis »", "existe depuis 1997. Il manquait un", "réseau assez rapide et pas cher."]',
     '["HTTP 402 \\"Payment Required\\"", "exists since 1997. What was missing:", "a network fast and cheap enough."]'),
    ('["Un agent IA qui achète ses signaux", "en KAS, à l\'appel, et ancre ses décisions", "(racine de Merkle) sur Kaspa."]',
     '["An AI agent that buys its signals", "in KAS, per call, and anchors its decisions", "(a Merkle root) on Kaspa."]'),
    ('("KASPA", "payer, prouver", TEAL), ("GOOGLE ADK", "agir (Gemini)", BLUE), ("MCP", "outils (10)", TEAL)',
     '("KASPA", "pay, prove", TEAL), ("GOOGLE ADK", "act (Gemini)", BLUE), ("MCP", "tools (10)", TEAL)'),
    ('"ex. : l\'agent achète une alerte de grosse transaction à 0,2 KAS, puis décide"',
     '"e.g. the agent buys a large-transaction alert for 0.2 KAS, then decides"'),
    ('"Un agent qui lit, paie et prouve"', '"An agent that reads, pays and proves"'),
    ('["Agent ADK", "Google Gemini"]', '["ADK agent", "Google Gemini"]'),
    ('["Outils MCP", "10 outils"]', '["MCP tools", "10 tools"]'),
    ('["Serveur x402", "SESAME-K"]', '["x402 server", "SESAME-K"]'),
    ('["Intel : RSS · CEX · chaîne"]', '["Intel: RSS · CEX · chain"]'),
    ('["2e fournisseur · API payante via kaspa402"]', '["2nd provider · paid API via kaspa402"]'),
    ('"achète chez les deux"', '"buys from both"'),
    ('["paiement de", "l\'agent, en KAS"]', '["the agent\'s", "payment, in KAS"]'),
    ('["Humain · Vault", "clé jamais vue par l\'IA"]', '["Human · Vault", "key never seen by the AI"]'),
    ('"mandat SKV1"', '"SKV1 mandate"'),
    ('"Le paiement x402 en 4 étapes"', '"The x402 payment in 4 steps"'),
    ('("1", "402", "le serveur annonce le prix", "Serveur → Agent", ("0,2–0,3", "KAS"), TEAL)',
     '("1", "402", "the server states the price", "Server → Agent", ("0.2–0.3", "KAS"), TEAL)'),
    ('("2", "Tx signée", "request_id dans le payload", "Agent → Kaspa", ("~0,002", "KAS de frais"), BLUE)',
     '("2", "Signed tx", "request_id in the payload", "Agent → Kaspa", ("~0.002", "KAS fee"), BLUE)'),
    ('("3", "On-chain", "vérification, indexeur REST", "Serveur → Kaspa", ("6–9", "secondes"), TEAL)',
     '("3", "On-chain", "check via REST indexer", "Server → Kaspa", ("6–9", "seconds"), TEAL)'),
    ('("4", "Signal livré", "brief, rejeu refusé", "Serveur → Agent", ("200 OK", "signal reçu"), BLUE)',
     '("4", "Delivered", "brief, replay refused", "Server → Agent", ("200 OK", "signal received"), BLUE)'),
    ('[[("Non certifié", True, AMBER), (" : aligné sur kaspa-x402,", False, None)],\n                              [("PAYMENT-SIGNATURE natif réglé en live, rejeu refusé.", False, None)]]',
     '[[("Not certified", True, AMBER), (": aligned with kaspa-x402,", False, None)],\n                              [("native PAYMENT-SIGNATURE settled live, replay refused.", False, None)]]'),
    ('"DÉMO LIVE"', '"LIVE DEMO"'),
    ('"Vrai testnet-10 · vraie transaction à l\'écran"', '"Real testnet-10 · real transaction on screen"'),
    ('[("①", "Réseau Kaspa", "données WASM en direct"), ("②", "Acheter un brief", "0,25 KAS · 6–9 s · tx sur l\'explorer"), ("③", "Track record", "ancrer · VALID · TAMPERED")]',
     '[("①", "Kaspa network", "live WASM data"), ("②", "Buy a brief", "0.25 KAS · 6–9 s · tx on the explorer"), ("③", "Track record", "anchor · VALID · TAMPERED")]'),
    ('[[("Coupure : pas VALID à 1:30 → REPLAY", True, AMBER)],\n                              [("REPLAY (pas du live) : ./run.sh stage-replay · bandeau orange", False, None)]]',
     '[[("Cut-off: not VALID at 1:30 → REPLAY", True, AMBER)],\n                              [("REPLAY (not live): ./run.sh stage-replay · orange banner", False, None)]]'),
    ('"Toute falsification est détectée"', '"Any tampering is detected"'),
    ('[f"décision {i+1}", "SHA-256"]', '[f"decision {i+1}", "SHA-256"]'),
    ('["Racine", "Merkle"]', '["Merkle", "root"]'),
    ('["Tx Kaspa", "SK1 + racine"]', '["Kaspa tx", "SK1 + root"]'),
    ('["Vérification", "racine recalculée = racine on-chain ?"]', '["Check", "recomputed root = on-chain root?"]'),
    ('["journal local", "recalcule la racine"]', '["local log", "recomputes the root"]'),
    ('["racine lue", "on-chain"]', '["root read", "on-chain"]'),
    ('"oui : racines égales"', '"yes: roots match"'),
    ('["une décision", "modifiée"]', '["one decision", "changed"]'),
    ('"Mandat humain sur Kaspa"', '"Human mandate on Kaspa"'),
    ('"Vrai run testnet-10 du 28/11 : 2 KAS accordés, preuves dans txids-tn10"',
     '"Real testnet-10 run, 28 Nov: 2 KAS granted, proofs in txids-tn10"'),
    ('["Humain · coffre", "clé jamais vue par l\'IA"]', '["Human · vault", "key never seen by the AI"]'),
    ('["Mandat SKV1", "2 KAS max · ancré L1"]', '["SKV1 mandate", "2 KAS max · anchored on L1"]'),
    ('["Agent IA", "vérifie avant chaque achat"]', '["AI agent", "checks before every purchase"]'),
    ('["2 achats de 0,2 KAS", "0,4 KAS utilisés"]', '["2 purchases of 0.2 KAS", "0.4 KAS used"]'),
    ('["Refus : hors mandat", "0,3 KAS > plafond 0,25"]', '["Refused: outside mandate", "0.3 KAS > 0.25 cap"]'),
    ('["Coupe-circuit SKV0", "l\'humain révoque : stop"]', '["SKV0 kill switch", "the human revokes: stop"]'),
    ('["Sweep SKV2", "1,6 KAS rendus au coffre"]', '["SKV2 sweep", "1.6 KAS back to the vault"]'),
    ('["MANDAT VÉRIFIÉ", "= empreinte lue sur Kaspa"]', '["MANDATE VERIFIED", "= hash read on Kaspa"]'),
    ('"Pourquoi Kaspa convient"', '"Why Kaspa fits"'),
    ('("~0,002 KAS", "frais mesurés par paiement sur testnet-10", TEAL)', '("~0.002 KAS", "measured fee per payment on testnet-10", TEAL)'),
    ('("≥ 0,15 KAS", "plancher KIP-9 mesuré : 0,01 et 0,05 KAS rejetés, d\'où nos prix 0,2–0,3", BLUE)',
     '("≥ 0.15 KAS", "measured KIP-9 floor: 0.01 and 0.05 KAS rejected, hence our 0.2–0.3 prices", BLUE)'),
    ('("10 blocs/s", "protocole Kaspa (spécification, non mesuré ici)", TEAL)', '("10 blocks/s", "Kaspa protocol (spec, not measured here)", TEAL)'),
    ('[[("Paiement à l\'appel : frais ≈ 0,002 KAS", True, TEAL)], [("pour un signal à 0,2 KAS, soit environ 1 % du prix", False, None)]]',
     '[[("Pay per call: fee ≈ 0.002 KAS", True, TEAL)], [("for a 0.2 KAS signal, about 1% of the price", False, None)]]'),
    ('"Déblocage 6–9 s : lag indexeur REST, pas le consensus"', '"6–9 s unlock: REST indexer lag, not consensus"'),
    ('"kaspa402 : une API payante en 8 lignes"', '"kaspa402: a paid API in 8 lines"'),
    ('["Fournisseur A", "brief SESAME-K"]', '["Provider A", "SESAME-K brief"]'),
    ('["Fournisseur B", "alertes de grosses transactions"]', '["Provider B", "large-transaction alerts"]'),
    ('"→ 0,25 KAS"', '"→ 0.25 KAS"'),
    ('"→ 0,2 KAS"', '"→ 0.2 KAS"'),
    ('["achats réels,", "testnet-10"]', '["real purchases,", "testnet-10"]'),
    ('[[("Jeton SKC · déployé (Galleon testnet)", True, TEAL), ("  contrat 0xA5cD…2377", False, None)], [("source vérifiée sur l\'explorateur Igra · ancré sur Kaspa L1 · testnet, non audité", False, GREY)]]',
     '[[("SKC token · deployed (Galleon testnet)", True, TEAL), ("  contract 0xA5cD…2377", False, None)], [("verified source on the Igra explorer · anchored on Kaspa L1 · testnet, not audited", False, GREY)]]'),
    ('"Tout est vérifiable"', '"Everything is verifiable"'),
    ('"Un agent qui paie et prouve, sur Kaspa."', '"An agent that pays and proves, on Kaspa."'),
    ('"Rien à croire : tout est vérifiable on-chain."', '"Nothing to take on trust: it is all on-chain."'),
    ('"Scannez : tx d\'ancrage SK1"', '"Scan: SK1 anchor tx"'),
    ('[("14", "tx L1 testnet-10 vérifiées", TEAL), ("448", "tests passent", BLUE), ("0 ¢", "d\'argent réel", TEAL)]',
     '[("14", "verified testnet-10 L1 txs", TEAL), ("448", "tests passing", BLUE), ("0 ¢", "real money", TEAL)]'),
    ('"Suite (conditionnel) : pont SESAME · covenants Toccata · mainnet après audit"',
     '"Next (conditional): SESAME bridge · Toccata covenants · mainnet after audit"'),
    ('"SESAME-K-Pitch-v3.pptx"', '"SESAME-K-Pitch-v3-EN.pptx"'),
]
for fr, en in PAIRS:
    if fr not in src:
        sys.exit(f"French string not found, deck changed? {fr[:70]}")
    src = src.replace(fr, en)
src += '\nprint("saved", os.path.join(D, "SESAME-K-Pitch-v3-EN.pptx"))\n'
exec(compile(src, "build_deck_v3_en", "exec"), {"__file__": os.path.join(D, "build_deck_v3.py"), "__name__": "__main__"})
