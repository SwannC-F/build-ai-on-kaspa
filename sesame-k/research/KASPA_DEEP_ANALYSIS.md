# Analyse approfondie Kaspa x SESAME-K (2026-11-28)

Statuts: VERIFIED = lu en source primaire, SECONDARY = blog/news/communique, UNSURE = non confirme.
Maturite: mainnet-live / testnet-live / roadmap.
Fact-check applique le 2026-11-28 (revue des affirmations par sources primaires) + avis agy (section 8). UNSURE = non confirme ou refute en partie.
Note: le volet "code-audit" de la recherche est arrive tronque; les points code ci-dessous viennent de la partie lisible (chain.py, server.py) et doivent etre revalides.

## 1. Resume executif

- Kaspa L1 tourne a 10 BPS (Crescendo, KIP-14: K=124, 16 parents). Date mainnet 2025-05-05 = SECONDARY (KIP-14 ne donne pas de date). GHOSTDAG toujours en place; DAGKnight (KIP-2) = Proposed, roadmap.
- Toccata: activation planifiee a DAA 474 165 565 (~2026-06-30, VERIFIED release v2.0.0); coherent avec le virtualDaaScore actuel (604 396 941, ~151 j a 10 BPS), donc tres probablement effective sur mainnet (activation = deduction/SECONDARY). KIP-16/17/20/21 sont "Active" dans l'index KIPs; details KIP-20/21 non relus (UNSURE). Usage encore faible, contrats non audites.
- Le payload de tx vient de KIP-14 (Crescendo, "Additional changes"), pas de KIP-13 (masse transitoire/anti-spam). Notre ancrage "SK1"+sha256 (~36 octets) est peu couteux.
- Frais: le SDK dit "frais min relais 100 sompi/gram depuis Toccata" (VERIFIED); policy noeud vs consensus, formule max(compute, 2*bytes) et application sur TN10 = UNSURE. Fee toujours issu de get_fee_estimate (plancher defensif 100), jamais en dur.
- Masse de stockage KIP-9: les petits outputs coutent cher (C/valeur). Le seuil "~0.2 KAS" est une ESTIMATION derivee, non sourcee ni mesuree (UNSURE): a tester avec une vraie tx TN10 avant de fixer le prix.
- x402 Kaspa: un depot communautaire existe (github.com/elldeeone/kaspa-x402, MIT, schema batch SilverScript, validation financee TN10, mainnet opt-in, aucun audit; VERIFIED par fetch). Les details (en-tetes) n'ont pas ete lus; "alpha/mainnet bloque" = SECONDARY non confirme. Dire "une implementation communautaire existe", pas "notre flux suit la spec".
- Risque numero 1: le chemin submit TN10 n'a jamais tourne avec une adresse financee (chain.py). Verif REST = indexeur, latence 6-7 s observee: wRPC (submit/mempool) est la piste d'amelioration, seulement apres un achat e2e vert.
- Meilleur chemin SESAME-K: L1 pur (402 + payload + anchor), UTXO pre-split au prix exact sans change (a tester), verifieur de track record (SK1 -> Merkle -> VALID/TAMPERED), 3 vrais txid de secours.
- Covenants/escrow, KRC-20, Igra/EVM, KIP-21/ZK: une seule slide roadmap, rien a construire avant 15:30.
- Signaux de marche = mainnet (api.kaspa.org, lecture seule, 2 signaux); paiements/ancrages = TN10. Le dire a voix haute.

## 2. Kaspa en 2026

### 2.1 L1

| Capacite | Statut | Source |
|---|---|---|
| Crescendo: 10 BPS, K=124, 16 parents, finalite 432 000 blocs (~12 h), pruning: le KIP calcule une borne basse ~17.4 h et "suggere d'arrondir a 30 h" (pas fixe) | mainnet-live, VERIFIED (date 2025-05-05 SECONDARY, absente de KIP-14) | https://raw.githubusercontent.com/kaspanet/kips/master/kip-0014.md |
| Toccata: activation a DAA 474 165 565, "~2026-06-30 16:15 UTC" (release v2.0.0); coherent avec DAA courant 604 396 941 | mainnet-live, VERIFIED (schedule) / SECONDARY (activation effective, deduite) | https://github.com/kaspanet/rusty-kaspa/releases ; https://buttondown.com/kaspalytics/archive/issue-1-toccata-live-covenant-usage-a-block/ |
| TN10 Toccata: tn10-toc2 prevu 2026-05-18 16:00 UTC (DAA 467 579 632); tn10-toc3 prevu 2026-05-28 (DAA 476 232 000). Le libelle "durcissement ZK" n'est pas sur la page: UNSURE. La page donne des dates planifiees, pas la preuve d'execution | testnet-live, VERIFIED (schedule) | https://github.com/kaspanet/rusty-kaspa/releases |
| Frais min relais 100 sompi/gram depuis Toccata (doc SDK). Policy noeud vs consensus: UNSURE. Formule 100*max(compute, 2*bytes): UNSURE (absente de la page). Applicabilite TN10: UNSURE | mainnet-live (100 sompi/gram), VERIFIED; reste UNSURE | https://kaspanet.github.io/kaspa-python-sdk/dev/learn/transactions/mass-and-fees/ |
| KIP-9 masse de stockage (C=10^12 VERIFIED), limite std 100 000 g (KIP-9) vs 500 000 (doc SDK): conflit reel, UNSURE laquelle le noeud applique (agy: 100k = mempool std, 500k = bloc, non verifie). Ne citer aucune des deux au pitch. La masse de stockage n'augmente pas le frais min mais compte dans la limite | mainnet-live, VERIFIED (C) / UNSURE (limite) | https://raw.githubusercontent.com/kaspanet/kips/master/kip-0009.md ; https://kaspanet.github.io/kaspa-python-sdk/dev/learn/transactions/mass-and-fees/ |
| Payload natif introduit par KIP-14 ("Additional changes"); KIP-13 = stockage transitoire, cite comme anti-spam (corrige: ce n'est PAS la source du payload). Borne par la limite 250 KB de tx au mempool. docs.kaspa.org ne dit pas "mainnet" explicitement; KIP-14 Active + Crescendo live | mainnet-live, VERIFIED | https://raw.githubusercontent.com/kaspanet/kips/master/kip-0014.md ; https://docs.kaspa.org/integrate/transaction-payload |
| DAGKnight (KIP-2) | roadmap (Proposed) | https://github.com/kaspanet/kips |
| 100 BPS vise en 2027 | roadmap, SECONDARY | https://kaspa.org/lore (non lu en entier) |
| Finalite pratique ~1 s inclusion, 7-20 s probabiliste | mainnet-live, SECONDARY | https://kaspahub.github.io/post/kaspa-time-to-finality/ |
| Semantique d'acceptation / reorg zero-conf | UNSURE | non trouve en primaire |
| SDK Python kaspa 2.1.0 (2026-09-25, release courante; precedentes 2.0.2rc2 12/09, 2.0.1 18/06; noeud rusty-kaspa v2.1.0 = release distincte du 22/09), Generator(payload=), get_fee_estimate, RpcClient, Resolver | VERIFIED | https://pypi.org/project/kaspa/ ; https://kaspanet.github.io/kaspa-python-sdk/dev/ |
| Resolver/PNN: pas garanti pour testnet-10, pas de SLA | VERIFIED | https://kaspanet.github.io/kaspa-python-sdk/dev/learn/rpc/resolver/ |
| Structure tx: mass -> storage_mass, nouveaux champs; rester en version 0 avec le SDK | mainnet-live, VERIFIED | https://kaspanet.github.io/kaspa-python-sdk/dev/learn/transactions/metadata/ |

### 2.2 Programmabilite

| Capacite | Statut | Source |
|---|---|---|
| KIP-10 introspection de base (OpTxInputAmount, OpTxOutputSpk...) | mainnet-live, VERIFIED (date mainnet non lue) | https://raw.githubusercontent.com/kaspanet/kips/master/kip-0010.md |
| KIP-17 opcodes covenant (OpCat 0x7e, CheckSigFromStack 0xd7/d8, Blake3 0xd9/da, OpTxPayloadSubstr 0xb8, OpTxPayloadLen 0xc4), limites script/element/ops 1 000 000, actif avec le fork Toccata, MAJ 2026-05-31 | mainnet-live, VERIFIED | https://raw.githubusercontent.com/kaspanet/kips/master/kip-0017.md |
| KIP-20 "Covenant IDs": statut Active confirme (index KIPs); description "etat singleton, transitions a la charge du script" non reverifiee | mainnet-live (statut), details UNSURE | https://raw.githubusercontent.com/kaspanet/kips/master/kip-0020.md |
| CLTV / CSV / multisig (anciens opcodes) | mainnet-live, VERIFIED | https://raw.githubusercontent.com/kaspanet/rusty-kaspa/master/crypto/txscript/src/opcodes/mod.rs |
| KIP-16 OpZkPrecompile (opcode 0xa6; Groth16 tag 0x20, RISC0-Succinct tag 0x21), statut Active; pricing differe a un futur KIP; "mainnet-live" decoule de Toccata, pas dit par le KIP; aucun usage prod revendique | mainnet-live (par Toccata), VERIFIED (KIP) | https://raw.githubusercontent.com/kaspanet/kips/master/kip-0016.md |
| KIP-21 "Partitioned Sequencing Commitment with O(activity) Proving", statut Active (index). Description "lanes par subnetwork_id / base rollups ZK" NON verifiee dans le texte (agy la contredit en partie): UNSURE. A relire avant toute mention au pitch | statut Active; details UNSURE | https://raw.githubusercontent.com/kaspanet/kips/master/kip-0021.md |
| SilverScript (langage + compilateur silverc), non audite | repo existe; maturite UNSURE | https://github.com/kaspanet/silverscript |
| vProgs | roadmap (prototype) | https://github.com/kaspanet/vprogs |
| Rollup ZK base en production | roadmap, UNSURE | KIP-16/17/20/21 |
| Canaux de paiement | non documentes, UNSURE | absence dans KIP-17 |
| Usage covenants: ~24 tx/j puis 2k-10k/j (aout); contrats murs/audites non livres | SECONDARY | Kaspalytics issue 1 |

### 2.3 Ecosysteme / L2

| Capacite | Statut | Source |
|---|---|---|
| x402 pour Kaspa: depot communautaire elldeeone/kaspa-x402 (MIT, schema batch avec covenants SilverScript, validation financee TN10, mainnet opt-in, pas d'audit; page lue, en-tetes non lus, standard/SDK 1.0.1 annonces). kx402 = payer cote agent (listing Glama, config kaspa:testnet-10). Libelle "alpha" et "mainnet bloque": SECONDARY, non confirmes. Autre depot cite par agy: KASPACOM/x402-KAS (non verifie) | testnet-live; VERIFIED (existence du depot), SECONDARY/UNSURE (statut) | https://github.com/elldeeone/kaspa-x402 ; https://glama.ai/mcp/servers/iv3zxypapg ; https://captainaltcoin.com/?p=939086 |
| Igra: rollup EVM, iKAS, chain ID 38833 (0x97B1); testnet Galleon 38836 (0x97B4) VERIFIED (docs). Date 2026-03-19, "based rollup", "bridge 1:1 trust-minimized": communique Chainwire seul = marketing; lien Galleon<->TN10 inconnu | mainnet-live; parametres VERIFIED, claims SECONDARY | https://igra-labs.gitbook.io/igralabs-docs/quickstart/network-info ; https://chainwire.org/2026/03/19/igra-network-launches-public-mainnet-as-decentralized-evm-layer-on-kaspas-proof-of-work-blockdag/ |
| Kasplex / KRC-20: activite en baisse (-97.8% comptes actifs), exploit non confirme | mainnet-live, SECONDARY | https://www.coinex.com/id/insight/report/can-kas-survive-another-crypto-cycle-the-signals-that-matter-now-6a59d8102f8f1bbf5c08b91d |
| KCC-1/2/20 standards (finalises 2026-10-21) | roadmap/conventions, SECONDARY | https://crypto.news/kaspa-finalizes-kcc-native-token-app-standards/ |
| kUSDT (Trestly) 2026-11-15, non audite, adosse a USDT verrouille ailleurs | mainnet-live, SECONDARY | https://coinranking.com/news/trestly-launches-kusdt-stablecoin-kaspa-backed-11-locked-usdt |
| Wallets (Kaspium, KasWare, Kastle...), support TN10 inconnu | SECONDARY / UNSURE | https://coincodex.com/article/43191/best-kaspa-wallets |
| Oracle natif Kaspa | aucun trouve (UNSURE: "non trouve", pas "n'existe pas") | - |

### 2.4 Donnees

| Capacite | Statut | Source |
|---|---|---|
| api.kaspa.org REST (44 chemins): /info/price, /info/fee-estimate, /info/blockdag, /info/hashrate/history, /transactions/count/{day}, /addresses/active/count/{day} | mainnet-live, VERIFIED | https://api.kaspa.org/openapi.json |
| api-tn10.kaspa.org (openapi v3.0.0): TxModel avec `payload` (string), `is_accepted` (bool), `accepting_block_hash`, `outputs`; chemins /transactions/{id}, /transactions/search, /transactions/acceptance, /transactions/mass, POST /transactions. La spec n'affirme pas qu'elle est testnet (exemple networkName kaspa-mainnet); encodage du payload (hex?) non specifie: a verifier sur une vraie tx | testnet-live, VERIFIED (champs), UNSURE (encodage) | https://api-tn10.kaspa.org/openapi.json |
| Endpoints analytics (top, distribution, counts) experimentaux, actives par flags | UNSURE sur hotes publics | https://github.com/kaspa-ng/kaspa-rest-server |
| Pas de rate limit documente; self-host recommande | VERIFIED (absence) | idem |
| Releve 2026-11-28: fee-estimate = 100 dans les 3 buckets (mempool vide); virtualDaaScore 604 396 941. Mainnet seulement, lecture ponctuelle, rien sur TN10 | mainnet-live, VERIFIED (1 requete) | https://api.kaspa.org/info/fee-estimate |
| Abonnements RPC (UtxosChanged, VirtualDaaScoreChanged...) | VERIFIED; index UTXO sur noeuds PNN UNSURE | https://github.com/kaspanet/rusty-kaspa/blob/master/rpc/core/src/api/ops.rs ; https://kaspanet.github.io/kaspa-python-sdk/dev/learn/rpc/subscriptions/ |
| Liquidite KAS: MEXC en tete (~8.3M USD/j), Kraken KAS/USD ~0.28M; pas Binance/Coinbase spot | SECONDARY | https://www.coinlore.com/coin/kaspa/exchanges |
| Tickers CEX publics (symboles/limites) | UNSURE (non fetches) | docs MEXC/Kraken |
| Listes d'adresses baleines/exchanges, datasets on-chain officiels | non trouves, UNSURE | - |
| TN10 n'a pas de vrai prix: signaux = mainnet | SECONDARY (raisonnement) | https://kaspa.org/?p=52928 |

## 3. Integration SESAME-K

```
 Mainnet (lecture seule)                 TN10 (rail de paiement/ancrage)
 api.kaspa.org  /info/price,hashrate,tx  api-tn10.kaspa.org (verif tx/payload)
 CEX tickers (Kraken/MEXC)                     ^           ^
        |                                      | REST      | wRPC (Resolver / URL pinnee)
        v                                      |           |
 [Features on-chain+prix] -> [SESAME-K agent] -pay(KAS, payload=rid)-> [Serveur signal FastAPI]
                                  |   ^  HTTP 402 + challenge(rid, payTo, montant) |
                                  |   +-----------------------------------------+
                                  | paper trades -> log de decisions -> Merkle root
                                  +--anchor("SK1"+root, payload)--> TN10 -> txid dans les reponses
```

Legende effort: heures. Verdict: NOW = avant 15:30; NEXT = apres; NO = ne pas faire.

| Idee | Valeur jury | Faisabilite aujourd'hui | Effort | Risque | Dependance | Verdict |
|---|---|---|---|---|---|---|
| x402 paiement KAS par appel (deja code) | Haute: coeur du pitch; une implementation x402 communautaire existe (a ne pas sur-affirmer) | Code existant; jamais teste financee. Prix a fixer APRES mesure TN10 (seuil 0.2 KAS = estimation UNSURE, KIP-9); fee via get_fee_estimate avec plancher 100 | 1-2 | Moyen-haut: verif REST 6-7 s, rejet "payment_invalid" si indexeur en retard | Faucet TN10, api-tn10, SDK 2.1.0 | NOW |
| Ancrage payload "SK1"+Merkle root | Haute: track record verifiable | Faisable; ~36 o, masse negligeable. Verifier champ payload REST sur vrai tx | 0.5-1 | Bas | Adresse financee | NOW |
| Pre-split UTXO au prix exact (ex. 20 x 0.25 KAS, spends 1-in/1-out sans change; piste agy, a tester) | Moyenne (invisible) mais evite blocage/masse | Code present (split_utxos 20x0.5 KAS), non appele auto; 0.5 KAS ne regle pas forcement la masse (UNSURE) | 0.5 | Bas-moyen (UTXO deja depenses en mempool: UNSURE) | Fonds faucet | NOW |
| Watcher de paiement RPC (UtxosChanged) | Moyenne: latence reduite | Faisable mais index UTXO PNN UNSURE; REST doit rester fallback | 1-2 | Moyen | Noeud TN10 fiable | NEXT |
| Signaux on-chain comme features (mainnet) | Moyenne: "AI + donnees Kaspa" (les juges ne recompensent pas 4 pollers) | 2 features: price + DAA delta -> BPS reel, cache + JSON de repli | 0.5 | Bas-moyen (rate limit non documente) | api.kaspa.org | NOW (reduit a 2 signaux, ~30 min) |
| Escrow/credits prepayes covenant (KIP-10/17, CLTV refund) | Tres haute en narratif | Design deduit des primitives (UNSURE); support SDK Python covenant non verifie, silverc = Rust, non audite | 8+ | Haut | SilverScript, SDK, noeud TN10 | NEXT (slide roadmap) |
| Jeton abonnement/acces KRC-20 | Faible: activite Kasplex en baisse | Mecanique inscription mal documentee | 4+ | Haut | Indexeur Kasplex | NO (KCC-20 ou EVM plus tard) |
| L2 EVM (Igra) vault / contrat track record | Moyenne-haute en roadmap | Params VERIFIED; bridge KAS->iKAS ajoute confiance/custody; Galleon vs TN10 UNSURE | 6+ | Haut | Bridge, Solidity | NEXT |
| Alignement spec x402 Kaspa (en-tetes, network id kaspa:testnet-10 selon agy, a confirmer) | Moyenne: credibilite | Depot trouve et verifie (elldeeone/kaspa-x402); noms d'en-tetes non lus; kaspa-x402.org cite par agy non verifie | 0.2 | Bas | Lire le spec | NOW (10 min, lecture seule; copier les champs seulement apres lecture) |
| Verifieur de track record (SK1 -> txid -> payload -> Merkle -> VALID; mutation d'un trade -> TAMPERED) | Haute: demo visible, sans nouvelle dependance | Utilise l'ancrage existant; encodage payload a verifier sur vraie tx | 0.5 | Bas | Ancrage reel + txid | NOW (apres l'ancrage) |
| Verif paiement wRPC (submit_transaction / get_mempool_entry, X-PAYMENT = tx signee) au lieu de REST | Haute: cible le risque 1 (REST indexeur, lag 6-7 s; zero-conf non verifiable par REST selon agy, non verifie) | Seulement si l'achat e2e REST marche deja; sinon garder REST + retry agent | 0.75 | Moyen (noeud TN10 fiable requis) | RpcClient, Resolver non garanti TN10 | NEXT (NOW seulement si l'e2e est deja vert) |
| Lane KIP-21 / ZK (KIP-16) | Haute en narratif | Non supporte par notre code; semantique KIP-21 UNSURE | 10+ | Haut | SDK, vProgs | NEXT/NO (une slide roadmap) |

## 4. Plan d'action aujourd'hui (avant 15:30)

1. Financer l'adresse agent TN10 et lancer `python -m sesamek.chain balance` puis `split`. Mesurer d'abord: une vraie tx au prix cible, avec et sans change (seuil KIP-9 inconnu). Prefere: UTXO au prix exact (ex. 20 x 0.25 KAS), spends 1-in/1-out sans change, ou paiement et change >= ~0.2 KAS. Fee = max(get_fee_estimate, 100 sompi/gram), jamais en dur. Fichiers: sesamek/chain.py (assertion len(transactions)==1 pour pay/anchor).
2. Un vrai achat bout en bout: agent -> 402 -> pay -> serveur verifie -> signal. Capturer la reponse REST brute et la comparer au mapping de get_tx (champs `payload`, `is_accepted`, `outputs` confirmes par openapi; encodage hex a verifier). Fichiers: sesamek/chain.py:113-135, sesamek/server.py, tests (fixture avec la vraie reponse).
3. Durcir la verification: retry cote agent avec le meme X-PAYMENT, moins de pause cote serveur; zero-conf accepte pour signaux a bas prix et dit honnetement. SI l'e2e est vert: verification wRPC (submit_transaction ou mempool) avec REST seulement pour explorer/audit; sinon rester sur REST + retry. Fichiers: sesamek/server.py:67-75,90-92, sesamek/agent.py:36-38.
4. Un vrai ancrage SK1+root, recuperer le txid, afficher le lien explorer (URL TN10 a confirmer; agy: explorer-tn10.kaspa.org, non verifie). Enregistrer 3 txid reels comme secours de pitch.
5. Verifieur de track record (~30 min): par txid, recuperer le payload SK1+sha256, recalculer la racine Merkle depuis le log de paper trades, afficher VALID; muter un trade en direct pour montrer TAMPERED.
6. Alignement x402 (10 min, lecture seule): lire elldeeone/kaspa-x402 pour en-tetes et network id avant de copier des champs.
7. Signaux mainnet reduits a 2 (price + DAA delta -> BPS), cache 5-30 s, JSON de repli; source de prix + timestamp dans chaque decision (~30 min, apres 1-5).
8. Pitch (demo): rafale de 5 achats consecutifs en direct si l'e2e est stable; sinon replay des txid de secours. Dire que signaux = mainnet, paiements = TN10.

## 5. Roadmap post-hackathon

- Mainnet: passer sur kaspa: prefix, argent reel seulement apres tests e2e et audit; surveiller le depot x402 Kaspa (statut mainnet non confirme; aucun audit).
- Strategie SESAME reelle: backtest honnete (OHLCV exchange + comptes REST, marque illustratif), slippage/taille max, source de prix unique documentee.
- Credits prepayes / lots covenant (schema batch x402 SilverScript, KIP-10/17 + CLTV refund + Covenant ID KIP-20), apres lecture TUTORIAL.md SilverScript et verif support SDK; audit obligatoire.
- Lane propre (si KIP-21 le permet, a relire) pour un track record prouvable; ZK (KIP-16) en etape suivante.
- Marketplace de signaux: prix en USD, reglement KAS; stable (kUSDT/USDC.e) seulement apres audit.
- Phase 2 EVM sur Igra (vault/abonnement), ancrages L1 comme piste d'audit.
- Noeud TN10/mainnet propre ou indexeur self-host (simply-kaspa-indexer) vu le pruning ~30 h et l'absence de SLA PNN.

## 6. Risques et inconnues

Risques:
- Chemin submit jamais teste financee (haut). Verif REST lente / en retard -> "payment rejected" apres paiement reel. Zero-conf: double depense possible. Masse de stockage sur petits montants (seuil non mesure). Frais min 100 sompi/gram: tout code a frais en dur echoue. Plusieurs tx renvoyees par create_transactions, seul le dernier txid garde (rompt la liaison payload). Dependance a des services publics sans SLA (PNN, api-tn10, api.kaspa.org). Contrats covenant non audites.

Questions ouvertes:
- Limite standard de masse courante: 100 000 (KIP-9) ou 500 000 (doc SDK)?
- Le plancher 100 sompi/gram est-il applique sur TN10 (relais/mempool)?
- Le Resolver renvoie-t-il des noeuds testnet-10 aujourd'hui? Noeuds PNN avec index UTXO?
- Encodage du payload dans api-tn10 /transactions/{id} (champs `payload` et `is_accepted` confirmes par openapi).
- Rate limit / 429 sur api.kaspa.org et api-tn10; endpoints experimentaux actives?
- Le SDK Python 2.1.0 gere-t-il covenants, tx v1, subnetwork_id, depenses script-hash?
- Noms d'en-tetes et network id du depot elldeeone/kaspa-x402 (depot trouve, spec non lue); kaspa-x402.org non verifie.
- Seuil reel de masse de stockage pour un petit paiement (0.2 KAS = estimation).
- get_fee_estimate peut-il renvoyer < 100 sur TN10 vide (claim agy, non verifie)?
- Description reelle de KIP-21 et KIP-20 (texte non relu).
- REST /transactions/{id} voit-il le zero-conf? (claim agy, non verifie)
- Galleon (Igra) est-il ponte depuis TN10 ou un autre testnet?
- Chiffres de frais post-Toccata (mediane ~232 500 sompi) issus d'un extrait de recherche: ne pas citer sans verification.
- Date d'activation Toccata/100 BPS 2027 a reverifier sur kaspa.org avant le pitch.
- Explorateur TN10 officiel (URL agy: explorer-tn10.kaspa.org, backup tn10.kaspa.stream) a confirmer.
- Partie audit de code tronquee: relancer l'audit complet de chain.py/server.py/agent.py.

## 7. Sources

VERIFIED:
- https://github.com/kaspanet/kips (index et statuts)
- https://github.com/kaspanet/kips/blob/master/kip-0009.md , kip-0013.md , kip-0014.md
- https://raw.githubusercontent.com/kaspanet/kips/master/kip-0010.md , kip-0016.md , kip-0017.md , kip-0020.md , kip-0021.md
- https://github.com/kaspanet/rusty-kaspa/releases
- https://raw.githubusercontent.com/kaspanet/rusty-kaspa/master/crypto/txscript/src/opcodes/mod.rs
- https://github.com/kaspanet/rusty-kaspa/blob/master/rpc/core/src/api/ops.rs
- https://github.com/kaspanet/silverscript ; https://github.com/kaspanet/vprogs
- https://pypi.org/project/kaspa/ ; https://kaspanet.github.io/kaspa-python-sdk/dev/ (learn/transactions/mass-and-fees, learn/transactions/metadata, learn/rpc/resolver, learn/rpc/subscriptions)
- https://docs.kaspa.org/integrate/transaction-payload
- https://api.kaspa.org/openapi.json ; https://api-tn10.kaspa.org/openapi.json ; https://api.kaspa.org/info/fee-estimate
- https://github.com/kaspa-ng/kaspa-rest-server
- https://igra-labs.gitbook.io/igralabs-docs/quickstart/network-info
- https://github.com/elldeeone/kaspa-x402 (existence, licence, description; en-tetes non lus)

SECONDARY:
- https://buttondown.com/kaspalytics/archive/issue-1-toccata-live-covenant-usage-a-block/
- https://newreleases.io/project/github/kaspanet/rusty-kaspa/release/v1.3.0-toc.5
- https://www.coincarp.com/events/kaspa-crescendo-v1-on-mainnet/
- https://www.cointribune.com/en/kaspa-targets-100-blocks-per-second-dagknight-zk-and-vprogs/
- https://kaspahub.github.io/post/kaspa-time-to-finality/ ; https://kaspahub.github.io/post/kaspa-transaction-speed/
- https://captainaltcoin.com/?p=939086 ; https://glama.ai/mcp/servers/iv3zxypapg
- https://chainwire.org/2026/03/19/igra-network-launches-public-mainnet-as-decentralized-evm-layer-on-kaspas-proof-of-work-blockdag/
- https://crypto.news/kaspa-finalizes-kcc-native-token-app-standards/
- https://coinranking.com/news/trestly-launches-kusdt-stablecoin-kaspa-backed-11-locked-usdt
- https://www.rootdata.com/projects/detail/Kasplex?k=MTMzMDU%3D ; https://www.coinex.com/id/insight/report/can-kas-survive-another-crypto-cycle-the-signals-that-matter-now-6a59d8102f8f1bbf5c08b91d ; https://www.kucoin.com/news/insight/KAS/6a6f7c429bd794000857a656
- https://crypto.news/gate-integrates-kasplex-layer-2-to-bring-smart-contracts-to-kaspas-kas/
- https://www.coinlore.com/coin/kaspa/exchanges ; https://coinranking.com/coin/V8GxkwWow+kaspa-kas/markets ; https://liquidityfinder.com/crypto-data/coins/kaspa
- https://www.bitrue.com/blog/best-kaspa-wallets-2026-secure-kas-storage ; https://coincodex.com/article/43191/best-kaspa-wallets
- https://kaspa.org/?p=53214 ; https://kaspa.org/lore ; https://kaspa.org/?p=52928 (surfaces via recherche, non lus en entier)
- https://medium.com/@coderofstuff/post-crescendo-mining-observations-50b99f36721a
- https://dev.to/dorahacks/dorahacks-hackathon-newsletter-2026-february-55fh (Kaspathon 2026, aucun gagnant/track trouve)

UNSURE / non fetches:
- Cites par agy, non verifies: kaspa-x402.org ; github.com/KASPACOM/x402-KAS ; explorer-tn10.kaspa.org ; tn10.kaspa.stream
- https://www.mexc.com/api-docs ; https://docs.kraken.com/api/ ; https://www.coingecko.com/en/api/documentation (endpoints CEX non verifies)
- Code local: /home/mikael/dev/kaspa-hack/sesamek/chain.py , server.py , agent.py , store.py , intel/onchain.py , research/kaspa_sdk_notes.md (audit partiel, tronque)

## 8. Avis agy (second avis, condense)

Retenu:
- Le verifieur de track record + lien explorer est la victoire visible la moins chere: ajoute (NOW, section 4 point 5).
- Reduire les signaux mainnet a 2: ajoute (NOW reduit).
- Alignement x402: promu NOW (10 min, lecture), car le depot existe (verifie).
- Verification wRPC: bonne cible du risque 1, mais conditionnee a un achat e2e REST deja vert; sinon retry agent (NEXT par defaut).
- Une seule slide roadmap pour covenants/KRC-20/Igra/KIP-21/ZK. Pre-split au prix exact sans change: plausible, a tester sur TN10.
- Demo cible: rafale de 5 appels x402 en <3 s, ancrage SK1, explorer, tamper check. Phrase de fin: "aujourd'hui L1 pur avec UTXO exacts; demain covenants KIP-17 (schema batch) pour les appels sub-cent". "Sub-cent sans plancher KIP-9" = affirmation non verifiee: la dire au conditionnel.

Desaccords / non confirme (explicites):
- "REST ne verifie pas le zero-conf, cause du lag 6-7 s": plausible (indexeur), NON verifie.
- "get_fee_estimate peut valoir 1 sompi/gram sur TN10 vide": non verifie; on garde le plancher defensif max(estimate, 100), sans l'affirmer comme fait.
- "100 000 g = mempool, 500 000 g = bloc": non verifie, conflit KIP-9/doc SDK reste ouvert.
- Descriptions agy de KIP-13/14 (transient storage / Crescendo): conformes au fact-check. Description agy de KIP-21 ("Chain-Block UTXO Validation") contredit notre ligne precedente "lanes par subnetwork_id": aucune des deux n'est verifiee, KIP-21 passe UNSURE (index: "Partitioned Sequencing Commitment with O(activity) Proving").
- Champs REST snake_case: `payload` et `is_accepted` confirmes (openapi); "hex" non confirme.
- Le libelle "alpha" du x402 venait d'une source secondaire; le depot publie un standard/SDK 1.0.1 (a relire avant de qualifier).
