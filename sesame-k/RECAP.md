# SESAME-K : récap pour l'équipe

*Hackathon « Build AI on Kaspa » (GDG EPITA × GDG ESIEA), 28/11/2026, thème Finance × IA sur Kaspa. État au 28/11 ~11 h 15.*

## Le projet en une phrase
**Un agent de trading IA qui achète ses signaux de marché à l'appel, payés en KAS sur Kaspa, et qui ancre chaque décision sur la blockchain pour avoir un historique vérifiable.**

## Pourquoi c'est intéressant (angle jury)
- **Les agents IA ne peuvent pas avoir de carte bancaire.** Avec Kaspa, ils peuvent payer chaque requête de données en quelques centaines de millisecondes (10 blocs/s), ce qui rend le paiement à l'appel réaliste.
- **Protocole x402 (HTTP 402 Payment Required)** : le serveur répond « paie 0,05 KAS ». L'agent paie sur le testnet-10 avec l'id de la requête dans la transaction, puis réessaie avec le txid. Le serveur vérifie on-chain et renvoie le signal.
- **IA vérifiable** : les décisions sont hachées (SHA-256), regroupées en racine de Merkle et ancrées dans une transaction Kaspa (préfixe `SK1`). N'importe qui peut vérifier qu'un historique n'a pas été retouché après coup.
- **Sponsors** : Kaspa (paiements + ancrage), Google (Gemini 2.5 Flash, et bientôt un agent Google ADK via MCP).

## Ce qui marche aujourd'hui
| Bloc | Statut |
|---|---|
| Serveur x402 : signaux payants `/signal/*`, `/v1/sentiment` (0,01 KAS), `/v1/brief` (0,05 KAS) | ✅ testé, anti-rejeu, anti-sous-paiement |
| Agent : achète, décide, passe un ordre papier, explique (Gemini → Ollama → règles) | ✅ |
| Ancrage on-chain des décisions + bouton « Vérifier le hash » | ✅ en mock ; testnet prêt, pas encore exécuté |
| Couche intel : actus RSS (CoinDesk, Cointelegraph, Decrypt, Kaspa Medium, releases rusty-kaspa), sentiment IA, prix KAS spot sur 5 exchanges, pouls de la chaîne Kaspa, watchlist d'adresses | ✅ vérifiés en direct |
| Stratégie fusionnée : 0,5 momentum + 0,35 sentiment + 0,15 on-chain, avec explication chiffrée | ✅ |
| Backtest honnête (frais + slippage, vs buy-and-hold, non optimisé) | ✅ |
| Tableau de bord en français : paiements, latence, rafale x5, actus, alertes, backtest | ✅ |
| Mode mock (la démo ne peut pas planter sur scène) | ✅ |
| Tests | ✅ 148 tests verts |
| Serveur MCP + agent Google ADK + SDK JS Kaspa | 🔧 en construction (11 h 15) |
| Vrai paiement sur testnet-10 | ⏳ attend des KAS du faucet |

## Lancer en 1 minute
```bash
cd sesame-k
./run.sh setup        # venv + dépendances (kaspa 2.1.0, fastapi…)
./run.sh test         # 148 tests
./run.sh killer-demo  # démo complète en mock
./run.sh run-server   # tableau de bord sur http://127.0.0.1:8402/
```
Mode réel : `cp .env.example .env`, mets une clé testnet + `GEMINI_API_KEY`, puis `KASPA_MODE=testnet ./run.sh run-server`.
**Ne jamais commiter `.env`.**

## La « killer demo » (moins de 3 s)
Actu Kaspa fraîche → l'agent demande `/v1/brief` → **402 : 0,05 KAS** → paiement sur Kaspa → vérifié → Gemini : **BULLISH 0,99** → signal fusionné **BUY 0,73** → achat papier → décision ancrée → **MATCH**.

## Architecture
```
 Actus RSS ─┐
 Prix CEX  ─┼─> collecteurs ─> sentiment IA (Gemini) ─> stratégie fusionnée
 Chaîne KAS ┘                                              │
                                                           v
 Agent IA ── GET /v1/brief ──> serveur x402 ── 402 ──> agent paie en KAS (testnet-10)
     ^                              │  vérifie le tx (api-tn10.kaspa.org)
     └──────── signal + explication ┘
     │
     └─> ordre papier ─> hash des décisions ─> racine Merkle ─> tx Kaspa (payload SK1)
```

## Où sont les choses
- **Code** : repo `build-ai-on-kaspa`, branche `mikael`, dossier `sesame-k/`.
- **Drive** : `Mon Drive › Hackaton › Kaspa › 2026-11-28-EPITA-SESAME-K`. Visuels du pitch dans `02-Pitch/`, bundle git dans `04-Code-Exports/`.
- **Pitch** : `sesame-k/PITCH.md`, 6 slides, 3 min, avec un plan B.
- **Docs techniques** : `sesame-k/research/` (design, notes SDK, phase 2, analyse Kaspa à venir).

## Répartition proposée / prochaines étapes
1. **Avant 12 h** : récupérer des KAS testnet (faucet dans un navigateur) et faire un vrai paiement sur le testnet-10.
2. **Avant 14 h** : brancher MCP + Google ADK dans la démo, et rendre Kaspa indispensable (voir l'analyse approfondie).
3. **15 h 30** : plus de nouvelles fonctionnalités.
4. **16 h 15** : vidéo de secours de 60 s (exécution réelle sur le testnet, liens explorateur).
5. **17 h** : pitch, répété deux fois avant.

## Questions encore ouvertes (à demander aux orgas)
- Heure limite de rendu, format attendu (repo ? vidéo ?), critères du jury.
- Le code écrit avant aujourd'hui est-il autorisé ? Par prudence, SESAME (notre bot existant) est présenté comme une passerelle optionnelle.
