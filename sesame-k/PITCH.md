# SESAME-K — pitch 3 min (FR)

## Slides (6)
1. **SESAME-K** : trading IA qui paie ses signaux, sur Kaspa. (nom, tagline, équipe)
2. **Problème** : les agents autonomes ne peuvent pas s'abonner à des API (clés, cartes, comptes). Le HTTP 402 existe depuis 1997, inutilisé.
3. **Solution** : HTTP 402 + paiement Kaspa par appel + Gemini qui décide si un signal vaut son prix. Architecture : **Google ADK + MCP + Kaspa** (agent ADK/Gemini -> outils MCP -> serveur x402 SESAME-K -> Kaspa testnet-10).
4. **Démo live 90 s** : killer demo (titre frais -> l'agent appelle `/v1/brief` -> 402 0,05 KAS -> paiement TN10 -> vérifié -> signal Gemini + score de fusion -> rééquilibrage papier -> lien explorateur), puis burst et ancrage.
5. **Pourquoi Kaspa + IA vérifiable** : 10 blocs/s, confirmation visible en ~1-2 s (cible, non mesurée sur TN10 réel : à confirmer avant de l'annoncer), frais faibles, champ payload pour lier paiement et appel, décisions ancrées (racine merkle) = historique infalsifiable.
6. **Roadmap** : moteur SESAME complet, marketplace x402 multi-fournisseurs (2 endpoints intel déjà vendus : `/v1/sentiment` 0,01 KAS, `/v1/brief` 0,05 KAS), mainnet seulement après audit.

## Script (3:00)
- **0:00-0:20** « Un agent IA qui veut une donnée de marché doit aujourd'hui avoir une clé API et un abonnement. Un agent ne signe pas de contrat. Le web a prévu un code pour ça : 402 Payment Required. Avec Kaspa, payer à chaque appel devient réaliste. »
- **0:20-0:50** Terminal : `curl /signal/orderbook` -> JSON 402 : prix 0,2 KAS, adresse `kaspatest:`, `request_id`. « Le paiement doit porter cet identifiant dans le payload : impossible de rejouer ou de détourner. »
- **0:50-1:30** **Killer demo** : bouton **Brief (0,05 KAS)** (ou `./run.sh killer-demo`). Titre frais, 402, paiement, chrono paiement -> accès, signal expliqué (la fusion peut légitimement répondre HOLD ; la démo mock est déterministe : tendance de scénario + titre haussier -> BUY papier), ordre papier. En mock : pas de lien explorateur, on le dit ; en TN10 réel : lien cliquable. Option si le temps le permet : **Rafale x5** (5 appels payants d'affilée).
- **1:30-2:10** Décision + explication Gemini. **Anchor audit root** -> txid. **Vérifier le hash** -> MATCH on-chain (vert) une fois la racine ancrée ; avant ancrage, « MATCH (local, pas encore ancré) » en gris. « Personne ne peut antidater un appel de trade. »
- **2:10-2:40** **Auto** : plusieurs cycles, courbe PnL brut vs net du coût des signaux. « Papier uniquement, testnet uniquement. »
- **2:40-3:00** « SESAME, notre bot existant, se branche sur l'interface Strategy. Demain : vendre ces signaux à d'autres agents. »

## Plan B
Vidéo de 60 s d'un run live, run mock enregistré (badge orange affiché, on le dit) ; txids TN10 réels à ajouter ici seulement après un vrai run (aucun n'a été soumis à ce jour, solde 0), bouton mode MOCK (badge orange affiché, on le dit).

## Q&A (secours)
- **Agent ADK + MCP** (architecture, pas dans la démo live : l'agent ADK exige une clé Gemini et la conversation n'a pas été exécutée ; seul le câblage des 8 outils MCP est prouvé, `./run.sh adk-demo`). Si on le demande : montrer `./run.sh adk-demo`. Option démo (seulement après un run réussi avec clé, sinon ne pas la faire) : l'agent ADK achète un brief via `get_market_brief`.
- **Étape** : Gemini choisit quels signaux acheter selon son budget, le paiement apparaît, le chrono paiement -> accès s'affiche. À montrer si on nous le demande, pas dans les 3 min.

## Honnêteté (backtest)
- Période courte (fixtures mock ~8 jours ; 30 jours en réel), frais 0,1 % + slippage 0,2 %, comparé au buy-and-hold.
- Sentiment et on-chain à 0 dans le backtest (pas d'historique, sinon biais d'anticipation) : seule la partie momentum est validée. Poids fixes, aucun réglage.
- Résultat parfois inférieur au buy-and-hold : affiché tel quel. Sentiment montré en direct seulement, signal de base simple, un seul nœud vérificateur (mitigation : explorateur public), pas de rendement promis.
