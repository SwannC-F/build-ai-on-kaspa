# Cue cards — pitch 3:00 (SESAME-K, 28/11/2026)

Deck : `pitch/SESAME-K-Pitch-v2.pptx` (8 slides, notes FR par slide). Ecran 1 = slides plein écran, écran/onglet 2 = terminal + navigateur `/site/`.
Règle : parler peu pendant la démo, laisser l'écran faire. Toccata et jeton L2 = feuille de route uniquement.

## Commandes exactes (à lancer AVANT de monter sur scène, dans `sesame-k/`)
| But | Commande |
|---|---|
| Démo de scène réelle testnet-10 (~65 s, ~1 KAS) | `./run.sh stage` (repli auto sur le replay si TN10 injoignable) |
| Plan B (preuves réelles enregistrées + mock, bandeau REPLAY / MOCK) | `./run.sh stage-replay` |
| Site local `/site/` (serveur au premier plan, Ctrl-C pour l'arrêter) | `./run.sh site` puis http://127.0.0.1:8402/site/ |
| Quickstart framework kaspa402 (mock, questions seulement) | `./run.sh hello` |
| Le 402 brut (slide 2) | `curl -i http://127.0.0.1:8402/signal/orderbook` |

Deux scénarios de démo possibles : A = `/site/` cliqué (recommandé, c'est le script ci-dessous) ; B = `./run.sh stage` en terminal (tout enchaîné, ~65 s) si la souris/navigateur pose problème.

## Seconde par seconde
| Temps | Slide | Dire (résumé) | Cliquer / taper |
|---|---|---|---|
| 0:00 | 1 Cover | « Un agent IA n'a pas de carte bancaire. HTTP 402 existe depuis 1997 ; avec Kaspa, payer chaque signal à l'appel devient réaliste. SESAME-K. » | Rien. `./run.sh site` déjà lancé. |
| 0:15 | 2 Pourquoi | « Agent demande, serveur répond 402 paie 0,25 KAS, l'agent paie avec l'id de requête dans la TX, le serveur vérifie on-chain. Aligné sur kaspa-x402. » | Terminal : `curl -i http://127.0.0.1:8402/signal/orderbook` ; pointer 402, 0,20 KAS, `kaspatest:`, `request_id`. |
| 0:40 | 3 Archi | « ADK + 10 outils MCP, serveur x402, Kaspa TN10, intel. Fusion déterministe 0,50/0,35/0,15. » | Rien ; passer au navigateur `/site/` (onglet Réseau) en fin de slide. |
| 0:52 | 4 Démo | « Démo killer : brief à 0,25 KAS. » | Clic **Démo killer**. |
| 1:00 | 4 | Se taire 5 s. Puis : « Le déblocage prend 6 à 9 s : c'est l'indexeur REST, pas le consensus ; statut `payment_pending` avec retry. » | Attendre le signal fusionné + lien explorateur. |
| 1:30 | 4 | « Je l'ancre. » | Clic **Ancrer la racine**, puis **Vérifier**. « En attente d'indexation » ~30 s possible, puis **MATCH**. |
| 1:55 | 4 | « Track record : lot VALID. Je falsifie une décision en mémoire... » | Onglet **Track record**, vérifier VALID, clic **Démo de falsification** -> **TAMPERED**. « Kaspa prouve que l'agent n'a pas réécrit son histoire. » |
| 2:20 | 5 Honnêteté | « Paper trading, testnet, frais+slippage. KIP-9 rend 0,01 KAS impossible, mesuré ; d'où 0,2-0,3 KAS. » | Option : mode **Auto** (PnL brut vs net). |
| 2:32 | 6 Preuves | « Txids réels : paiements x402, ancrages SK1. 6-9 s, ~0,002 KAS, 295+ tests. » | Ouvrir un lien explorateur seulement s'il est déjà en onglet. |
| 2:47 | 7 kaspa402 | « 10 lignes pour monétiser une API en KAS. Testé hors ligne ; pas encore live testnet. » | Rien. |
| 2:55 | 8 Roadmap | « Suite au conditionnel : marketplace, covenants Toccata. Merci, questions ? » | Rien. |

## Garde-fous de timing
- Si à 1:30 la démo n'a pas fini : passer directement au Track record (la TX d'ancrage de secours est dans `txids-tn10.txt`).
- Si à 2:20 on est en retard : sauter slide 5 et 7 (une phrase chacune).
- Vous coupe-t-on à 3:00 : la dernière phrase utile est « Kaspa prouve que l'agent n'a pas réécrit son histoire ».

## Si on tombe en Plan B
Dire : « Le réseau est instable, je passe en REPLAY : les preuves réelles ci-dessous ont été produites ce matin, le flux est rejoué en mock (bandeau orange). » Ne jamais présenter le mock comme du réel.
Réponses questions : `pitch/JURY-QA-AND-SCORING.md` et `JURY-MASTER-PACK-FR.md` section 3.
