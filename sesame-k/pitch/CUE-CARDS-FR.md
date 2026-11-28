# Cue cards — pitch 3:00 (SESAME-K, 28/11/2026)

Deck : `pitch/SESAME-K-Pitch-v3.pptx` (v3.1 : 10 slides, notes FR budgétées 3:00 par slide, ~2,5 mots/s ; PDF : `SESAME-K-Pitch-v3.pdf`). Ecran 1 = slides plein écran, écran/onglet 2 = terminal + navigateur `/site/`.
Règle : parler peu pendant la démo, laisser l'écran faire. Toccata = feuille de route (conditionnel). Jeton SKC L2 : DÉPLOYÉ sur Igra Galleon testnet (contrat `0xA5cDf2f6e168B06521de2305a77954698be52377`, source vérifiée) ; testnet, non audité. Mandat humain (Vault) : appliqué par le logiciel de l'agent, prouvable on-chain, pas imposé par la chaîne.

## Commandes exactes (à lancer AVANT de monter sur scène, dans `sesame-k/`)
| But | Commande |
|---|---|
| Démo de scène réelle testnet-10 (~65 s, ~1 KAS) | `./run.sh stage` (repli auto sur le replay si TN10 injoignable) |
| Plan B (preuves réelles enregistrées + mock, bandeau REPLAY / MOCK) | `./run.sh stage-replay` |
| Site local `/site/` (serveur au premier plan, Ctrl-C pour l'arrêter) | `./run.sh site` puis http://127.0.0.1:8402/site/ |
| Quickstart framework kaspa402 (mock, questions seulement) | `./run.sh hello` |
| Le 402 brut (slide 4, optionnel) | `curl -i http://127.0.0.1:8402/signal/orderbook` |

Deux scénarios de démo possibles : A = `/site/` cliqué (recommandé, c'est le script ci-dessous) ; B = `./run.sh stage` en terminal (tout enchaîné, ~65 s) si la souris/navigateur pose problème.

## Seconde par seconde (v3.1, 10 slides, total 3:00, budget ~2,5 mots/s)
| Temps | Slide | Dire (résumé, mots) | Cliquer / taper |
|---|---|---|---|
| 0:00-0:12 | 1 Accroche | « Un agent IA n'a pas de carte bancaire. HTTP 402, paiement requis, existe depuis 1997 ; presque personne ne s'en sert à l'échelle de l'appel. Kaspa le rend réaliste. » (28) | Rien. `./run.sh site` déjà lancé, navigateur sur `/site/` en écran 2. |
| 0:12-0:24 | 2 Solution | « SESAME-K : un agent IA qui achète ses signaux en KAS, à l'appel, et ancre ses décisions (racine de Merkle) sur Kaspa. ADK agit, MCP outille. » (25) | Rien. |
| 0:24-0:40 | 3 Architecture (+ Humain/Vault) | « En amont, l'humain et son coffre donnent un mandat. Agent ADK, dix outils MCP, serveur x402, Kaspa TN10 ; intel en haut, 2e fournisseur en bas. » (34) | Rien. |
| 0:40-0:55 | 4 Flux x402 | « L'agent demande, 402 et prix 0,2-0,3 KAS ; tx signée ; vérif on-chain 6-9 s ; signal livré, 200 OK. Frais ~0,002 KAS. » (34) | Option : `curl -i http://127.0.0.1:8402/signal/orderbook`. |
| 0:55-1:40 | 5 DÉMO LIVE | « Réseau Kaspa -> j'achète un brief 0,25 KAS (je me tais, 6-9 s) -> j'ancre la racine, Track record. » (33) | `/site/` : onglet Réseau, **Démo killer** / acheter un brief (ouvrir le txid sur l'explorer), **Ancrer la racine**, **Vérifier** (« en attente d'indexation » ~30 s possible, puis MATCH). **COUPURE : pas VALID à 1:30 -> REPLAY (`./run.sh stage-replay`).** |
| 1:40-2:00 | 6 Preuve Merkle | « Décisions hachées, racine de Merkle ancrée en tx SK1 ; recalculée depuis le journal et comparée à la chaîne : VALID. Je modifie une décision : TAMPERED. » (43) | Onglet **Track record** : VALID, puis **Démo de falsification** -> TAMPERED. |
| 2:00-2:15 | 7 Mandat humain sur Kaspa (NOUVEAU) | « L'humain garde la main : son coffre donne à l'agent un mandat de 2 KAS, ancré sur Kaspa. Un achat à 0,3, au-dessus du plafond de 0,25, est refusé. Coupe-circuit : l'agent s'arrête, le reste revient au coffre. » (38) | Rien (option : onglet **Vault** du site, badge MANDAT VÉRIFIÉ). Chiffres du vrai run TN10 : 2 KAS accordés, 0,4 utilisés, refus 0,3 > 0,25, sweep 1,6 KAS, `txids-tn10.txt` bloc « Vault humain↔IA ». |
| 2:15-2:32 | 8 Pourquoi Kaspa | « 10 blocs/s ; frais ~0,002 KAS mesurés (1 % du prix) ; KIP-9 : 0,01 et 0,05 KAS rejetés, plancher ~0,15, d'où 0,2-0,25. » (36) | Rien. |
| 2:32-2:48 | 9 kaspa402 + économie + SKC | « 8 lignes pour monétiser une API en KAS. 2e fournisseur payé 0,2 KAS. Notre jeton SKC est déployé sur Igra Galleon testnet, source vérifiée. » (36) | Rien (pas de `./run.sh hello` sur scène). Option : lien contrat dans l'onglet Vault. |
| 2:48-3:00 | 10 Preuves + suite | « Un agent qui paie et prouve, sur Kaspa, sous mandat humain. 14 tx vérifiées, des centaines de tests. Testnet, non audité, tout est vérifiable : scannez. » (26) | Laisser affiché ; le QR ouvre la tx d'ancrage SK1 sur l'explorer. **Ouvrir ce lien dans un navigateur avant la scène.** |

Total parlé (hors démo) ~330 mots, soit ~2:10 à 2,5 mots/s ; le reste = silences de démo. Faire UNE lecture chronométrée à voix haute avant la scène.

## Garde-fous de timing
- Coupure fixe : pas VALID à 1:30 -> annoncer REPLAY et lancer `./run.sh stage-replay`.
- Si à 1:48 la démo n'a pas fini : passer directement au Track record (la TX d'ancrage de secours est dans `txids-tn10.txt`).
- Si à 2:10 on est en retard : slides 8 et 9 en une phrase chacune (la 7, Mandat humain, tient en 2 phrases si besoin).
- Vous coupe-t-on à 3:00 : la dernière phrase utile est « Kaspa prouve que l'agent n'a pas réécrit son histoire ».

## Si on tombe en Plan B
Dire : « Le réseau est instable, je passe en REPLAY : les preuves réelles ci-dessous ont été produites ce matin, le flux est rejoué en mock (bandeau orange). » Ne jamais présenter le mock comme du réel.
Réponses questions : `pitch/JURY-QA-AND-SCORING.md` et `JURY-MASTER-PACK-FR.md` section 3.
