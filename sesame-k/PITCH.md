# SESAME-K — pitch 3 min (FR)

## Slides (6)
1. **SESAME-K** : trading IA qui paie ses signaux, sur Kaspa. (nom, tagline, équipe)
2. **Problème** : les agents autonomes ne peuvent pas s'abonner à des API (clés, cartes, comptes). Le HTTP 402 existe depuis 1997, inutilisé.
3. **Solution** : HTTP 402 + paiement Kaspa par appel + Gemini qui décide si un signal vaut son prix. Architecture : **Google ADK + MCP + Kaspa** (agent ADK/Gemini -> outils MCP -> serveur x402 SESAME-K -> Kaspa testnet-10).
4. **Démo live 90 s** : killer demo (titre frais -> l'agent appelle `/v1/brief` -> 402 0,25 KAS -> paiement TN10 -> vérifié -> signal Gemini + score de fusion -> rééquilibrage papier -> lien explorateur), puis burst et ancrage.
5. **Pourquoi Kaspa est indispensable** (4 points) :
   - **Cadence** : 10 blocs/s, un paiement par appel d'API devient réaliste (confirmation visible ~1-2 s : cible, non mesurée sur TN10 réel, à confirmer avant de l'annoncer).
   - **Frais prévisibles** : plancher de 100 sompi/gramme, ~0,0017 KAS pour un paiement avec payload (mesuré hors ligne par le SDK ; UTXO « exacts » pré-découpés, sans monnaie rendue, à valider sur TN10 financé).
   - **Payload natif** : le champ `payload` de la transaction lie le paiement à l'appel (`request_id`) et porte l'ancrage `SK1` + racine merkle : pas de contrat, pas de L2.
   - **Historique infalsifiable** : le vérifieur de track record recalcule la racine depuis le journal et la compare à la chaîne : VALID, puis une décision modifiée donne TAMPERED.
6. **Roadmap** : moteur SESAME complet, marketplace x402 multi-fournisseurs (2 endpoints intel déjà vendus : `/v1/sentiment` 0,2 KAS, `/v1/brief` 0,25 KAS), alignement kaspa-x402 (en-têtes PAYMENT-REQUIRED / PAYMENT-SIGNATURE, règlement natif à implémenter), covenants Toccata (KIP-16/17/20) pour crédits prépayés et appels sub-cent — au conditionnel (non vérifié, pas de plancher KIP-9 garanti) ; mainnet seulement après audit.

## Script (3:00)
- **0:00-0:20** « Un agent IA qui veut une donnée de marché doit aujourd'hui avoir une clé API et un abonnement. Un agent ne signe pas de contrat. Le web a prévu un code pour ça : 402 Payment Required. Avec Kaspa, payer à chaque appel devient réaliste. »
- **0:20-0:50** Terminal : `curl /signal/orderbook` -> JSON 402 : prix 0,2 KAS, adresse `kaspatest:`, `request_id`. « Le paiement doit porter cet identifiant dans le payload : impossible de rejouer ou de détourner. »
- **0:50-1:30** **Killer demo** : bouton **Démo killer (brief 0,25 KAS)** de l'onglet Agent IA (ou `./run.sh killer-demo`). Titre frais, 402, paiement, chrono paiement -> accès, signal expliqué (la fusion peut légitimement répondre HOLD ; la démo mock est déterministe : tendance de scénario + titre haussier -> BUY papier), ordre papier. En mock : pas de lien explorateur, on le dit ; en TN10 réel : lien cliquable. Option si le temps le permet : **Rafale x5** (5 appels payants d'affilée).
- **1:30-2:10** Décision + explication Gemini. bouton **Ancrer la racine** -> txid. Bouton **Vérifier** sur la décision (liste « Dernières décisions ») -> MATCH on-chain (vert) une fois la racine ancrée ; avant ancrage, « MATCH (local, pas encore ancré) » en gris. « Personne ne peut antidater un appel de trade. »
- **2:10-2:25** **Track record** : onglet Track record du site local (`./run.sh site`, http://127.0.0.1:8402/site/) : batch **VALID** (racine recalculée = racine on-chain), puis bouton **Démo de falsification** (si le journal est vide : bouton **Préparer la démo**, qui fait une étape puis l'ancrage) -> **TAMPERED** (copie en mémoire, le vrai journal n'est pas modifié). « Kaspa est la seule preuve que l'agent n'a pas réécrit son histoire. »
- **2:25-2:45** **Auto** (bouton « Auto : non » de l'onglet Agent IA) : plusieurs cycles, la courbe PnL brut (bleu) vs net du coût des signaux (vert pointillé) se met à jour toutes les 4 s. « Papier uniquement, testnet uniquement. »
- **2:45-3:00** « SESAME, notre bot existant, se branche sur l'interface Strategy. Demain : vendre ces signaux à d'autres agents. »

## Plan B
Vidéo de 60 s d'un run live, run mock enregistré (badge orange affiché, on le dit) ; txids TN10 réels à ajouter ici seulement après un vrai run (aucun n'a été soumis à ce jour, solde 0), bouton mode MOCK (badge orange affiché, on le dit).

## Q&A (secours)
- **Agent ADK + MCP** (architecture, pas dans la démo live : l'agent ADK exige une clé Gemini et la conversation n'a pas été exécutée ; seul le câblage des 10 outils MCP est prouvé, `./run.sh adk-demo`). Si on le demande : montrer `./run.sh adk-demo`. Option démo (seulement après un run réussi avec clé, sinon ne pas la faire) : l'agent ADK achète un brief via `get_market_brief`.
- **Site local** : `./run.sh site` ouvre http://127.0.0.1:8402/site/ (réseau Kaspa, portefeuille public, marché x402, agent, track record). Aucune clé privée dans le navigateur.
- **Étape** : Gemini choisit quels signaux acheter selon son budget, le paiement apparaît, le chrono paiement -> accès s'affiche. À montrer si on nous le demande, pas dans les 3 min.

## Honnêteté (backtest)
- Période courte (fixtures mock ~8 jours ; 30 jours en réel), frais 0,1 % + slippage 0,2 %, comparé au buy-and-hold.
- Sentiment et on-chain à 0 dans le backtest (pas d'historique, sinon biais d'anticipation) : seule la partie momentum est validée. Poids fixes, aucun réglage.
- Résultat parfois inférieur au buy-and-hold : affiché tel quel. Sentiment montré en direct seulement, signal de base simple, un seul nœud vérificateur (mitigation : explorateur public), pas de rendement promis.

## Checklist avant de monter sur scène
- `./run.sh site` (mock, boucle locale : aucun jeton admin à coller, LLM=rules donc réponses instantanées). En testnet : coller `ADMIN_TOKEN` dans le champ « jeton admin » en haut de la page (une bannière rouge le rappelle sur les onglets Agent IA et Marché).
- Mode MOCK : bandeau orange sur les onglets Agent IA et Marché, aucune transaction réelle, pas de lien explorateur : on le dit.
