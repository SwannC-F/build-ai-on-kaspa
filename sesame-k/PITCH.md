# SESAME-K — pitch 3 min (FR)

## Slides (6)
1. **SESAME-K** : trading IA qui paie ses signaux, sur Kaspa. (nom, tagline, équipe)
2. **Problème** : les agents autonomes ne peuvent pas s'abonner à des API (clés, cartes, comptes). Le HTTP 402 existe depuis 1997, inutilisé.
3. **Solution** : HTTP 402 + paiement Kaspa par appel + Gemini qui décide si un signal vaut son prix. Architecture : **Google ADK + MCP + Kaspa** (agent ADK/Gemini -> outils MCP -> serveur x402 SESAME-K -> Kaspa testnet-10).
4. **Démo live 90 s = `./run.sh stage`** (testnet-10 réel, ~65 s) : 402 brut -> vrai paiement du brief 0,25 KAS -> vérifié on-chain -> décision expliquée -> rafale de 3 appels payants -> ancrage -> track record VALID -> falsification TAMPERED, avec tous les liens explorateur. **Plan B : `./run.sh stage-replay`** (preuves réelles enregistrées + même déroulé en mock, bandeau REPLAY / MOCK).
5. **Pourquoi Kaspa est indispensable** (4 points, chiffres mesurés sur testnet-10) :
   - **Cadence** : 10 blocs/s ; déblocage en quelques secondes (6-9 s mesurés, la vérification passe par l'indexeur REST ; la confirmation du bloc lui-même est plus rapide, le chemin wRPC/mempool est la piste pour descendre sous la seconde).
   - **Frais prévisibles** : plancher de 100 sompi/gramme, environ 0,002 KAS par paiement avec payload (mesuré sur de vrais paiements TN10).
   - **Prix : 0,2 à 0,3 KAS par appel (environ un demi-centime)**, et c'est une **force, pas un défaut** : nous avons mesuré on-chain que 0,01 KAS est impossible sur L1 (masse de stockage KIP-9 rejetée) ; d'où ~0,2 KAS. Sous le centime plus tard via les covenants Toccata (au conditionnel).
   - **Payload natif + historique infalsifiable** : le `payload` lie le paiement à l'appel (`request_id`) et porte l'ancrage `SK1` + racine merkle (pas de contrat, pas de L2) ; le vérifieur recalcule la racine depuis le journal : VALID, puis une décision modifiée donne TAMPERED.
6. **Roadmap** : moteur SESAME complet, marketplace x402 multi-fournisseurs (2 endpoints intel déjà vendus : `/v1/sentiment` 0,2 KAS, `/v1/brief` 0,25 KAS), alignement kaspa-x402 (en-têtes PAYMENT-REQUIRED / PAYMENT-SIGNATURE, règlement natif à implémenter), covenants Toccata (KIP-16/17/20) pour crédits prépayés et appels sub-cent — au conditionnel (non vérifié, pas de plancher KIP-9 garanti) ; mainnet seulement après audit.

## Script (3:00)
- **0:00-0:20** « Un agent IA qui veut une donnée de marché doit aujourd'hui avoir une clé API et un abonnement. Un agent ne signe pas de contrat. Le web a prévu un code pour ça : 402 Payment Required. Avec Kaspa, payer à chaque appel devient réaliste. »
- **0:20-0:50** Terminal : `curl /signal/orderbook` -> JSON 402 : prix 0,2 KAS, adresse `kaspatest:`, `request_id`. « Le paiement doit porter cet identifiant dans le payload : impossible de rejouer ou de détourner. »
- **0:50-1:40** **`./run.sh stage`** (testnet-10 réel, ~65 s, tout s'affiche avec chrono) : étape 2 le **402 brut** (prix, `payTo`, `request_id`), étape 3 le **vrai paiement du brief 0,25 KAS** -> vérifié on-chain (déblocage quelques secondes, 6-9 s mesurés), étape 4 la **décision expliquée** (la fusion peut légitimement répondre HOLD ; ordre papier), étape 5 la **rafale de 3 appels payants** (0,2 KAS chacun, ~0,002 KAS de frais par paiement). Chaque txid est suivi de son lien `https://explorer-tn10.kaspa.org/txs/<txid>` : en ouvrir un.
- **1:40-2:10** Suite du même run : **ancrage** de la racine SK1 (étape 6), « en attente d'indexation » quelques secondes (étape 7, l'indexeur REST a du retard, on le dit), puis **track record VALID** (étape 8, racine recalculée = racine on-chain) et **falsification -> TAMPERED** (étape 9, copie en mémoire, le vrai journal n'est pas modifié). « Personne ne peut antidater un appel de trade. »
- **2:10-2:25** **Prix, la trouvaille KIP-9** : « nous avons mesuré on-chain que 0,01 KAS par appel est impossible sur L1 (masse de stockage KIP-9) ; le plancher pratique est ~0,2 KAS, soit un demi-centime ; sous le centime plus tard via les covenants Toccata, au conditionnel. »
- **2:25-2:45** **Auto** (bouton « Auto : non » de l'onglet Agent IA) : plusieurs cycles, la courbe PnL brut (bleu) vs net du coût des signaux (vert pointillé) se met à jour toutes les 4 s. « Papier uniquement, testnet uniquement. »
- **2:45-3:00** « SESAME, notre bot existant, se branche sur l'interface Strategy. Demain : vendre ces signaux à d'autres agents. »

## Plan B
- **`./run.sh stage-replay`** : affiche les preuves réelles enregistrées (`pitch/txids-tn10.txt`, liens explorateur) puis rejoue le même déroulé sur la chaîne simulée, bandeau **REPLAY / MOCK** : on le dit. `./run.sh stage` bascule tout seul dessus si le testnet est injoignable.
- Preuve d'un vrai run complet : `pitch/stage-run-1212.log` (5 txids réels, VALID puis TAMPERED). Vidéo de 60 s du même run en secours.
- Dernier recours : `./run.sh site` en mock (badge orange affiché, on le dit).

## Q&A (secours)
- **Agent ADK + MCP** (architecture, pas dans la démo live : l'agent ADK exige une clé Gemini et la conversation n'a pas été exécutée ; seul le câblage des 10 outils MCP est prouvé, `./run.sh adk-demo`). Si on le demande : montrer `./run.sh adk-demo`. Option démo (seulement après un run réussi avec clé, sinon ne pas la faire) : l'agent ADK achète un brief via `get_market_brief`.
- **Site local** : `./run.sh site` ouvre http://127.0.0.1:8402/site/ (réseau Kaspa, portefeuille public, marché x402, agent, track record). Aucune clé privée dans le navigateur.
- **Étape** : Gemini choisit quels signaux acheter selon son budget, le paiement apparaît, le chrono paiement -> accès s'affiche. À montrer si on nous le demande, pas dans les 3 min.

## Honnêteté (backtest)
- Période courte (fixtures mock ~8 jours ; 30 jours en réel), frais 0,1 % + slippage 0,2 %, comparé au buy-and-hold.
- Sentiment et on-chain à 0 dans le backtest (pas d'historique, sinon biais d'anticipation) : seule la partie momentum est validée. Poids fixes, aucun réglage.
- Résultat parfois inférieur au buy-and-hold : affiché tel quel. Sentiment montré en direct seulement, signal de base simple, un seul nœud vérificateur (mitigation : explorateur public), pas de rendement promis.

## Checklist avant de monter sur scène
- Avant de monter : `./run.sh stage` une fois en répétition (coûte ~1 KAS ; solde faucet suffisant), puis `./run.sh stop`. Lancer `./run.sh stage` sur scène depuis un terminal en grande police.
- `./run.sh site` (mock, boucle locale : aucun jeton admin à coller, LLM=rules donc réponses instantanées). En testnet : coller `ADMIN_TOKEN` dans le champ « jeton admin » en haut de la page (une bannière rouge le rappelle sur les onglets Agent IA et Marché).
- Mode MOCK : bandeau orange sur les onglets Agent IA et Marché, aucune transaction réelle, pas de lien explorateur : on le dit.
