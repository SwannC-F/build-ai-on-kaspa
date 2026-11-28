# SESAME-K : récap pour l'équipe

*Hackathon « Build AI on Kaspa » (GDG EPITA × GDG ESIEA), 28/11/2026, thème Finance × IA sur Kaspa. État au 28/11 ~12 h 10.*

## Le projet en une phrase
**Un agent de trading IA qui achète ses signaux de marché à l'appel, payés en KAS sur Kaspa, et qui ancre chaque décision sur la blockchain pour avoir un historique vérifiable.**

## Pourquoi c'est intéressant (angle jury)
- **Les agents IA ne peuvent pas avoir de carte bancaire.** Avec Kaspa, ils peuvent payer chaque requête de données en quelques centaines de millisecondes (10 blocs/s), ce qui rend le paiement à l'appel réaliste.
- **Protocole x402 (HTTP 402 Payment Required)** : le serveur répond « paie 0,25 KAS ». L'agent paie sur le testnet-10 avec l'id de la requête dans la transaction, puis réessaie avec le txid. Le serveur vérifie on-chain et renvoie le signal.
- **IA vérifiable** : les décisions sont hachées (SHA-256), regroupées en racine de Merkle et ancrées dans une transaction Kaspa (préfixe `SK1`). N'importe qui peut vérifier qu'un historique n'a pas été retouché après coup.
- **Sponsors** : Kaspa (paiements + ancrage), Google (Gemini 2.5 Flash + agent Google ADK qui utilise SESAME-K via MCP).

## Ce qui marche aujourd'hui
| Bloc | Statut |
|---|---|
| Serveur x402 : signaux payants `/signal/*`, `/v1/sentiment` (0,2 KAS), `/v1/brief` (0,25 KAS) | ✅ testé, anti-rejeu, anti-sous-paiement |
| Agent : achète, décide, passe un ordre papier, explique (Gemini → Ollama → règles) | ✅ |
| Ancrage on-chain des décisions + bouton « Vérifier le hash » | ✅ **exécuté sur testnet-10** (racine SK1 relue on-chain = MATCH) |
| Couche intel : actus RSS (CoinDesk, Cointelegraph, Decrypt, Kaspa Medium, releases rusty-kaspa), sentiment IA, prix KAS spot sur 5 exchanges, pouls de la chaîne Kaspa, watchlist d'adresses | ✅ vérifiés en direct |
| Stratégie fusionnée : 0,5 momentum + 0,35 sentiment + 0,15 on-chain, avec explication chiffrée | ✅ |
| Backtest honnête (frais + slippage, vs buy-and-hold, non optimisé) | ✅ |
| Tableau de bord en français : paiements, latence, rafale x5, actus, alertes, backtest | ✅ |
| Mode mock (la démo ne peut pas planter sur scène) | ✅ |
| Tests | ✅ 295 tests verts |
| Serveur MCP (10 outils) + agent Google ADK | ✅ câblage testé ; conversation ADK non exécutée (clé Gemini) |
| Site web local `/site/` (réseau Kaspa, portefeuille, marché x402, agent, track record) + `./run.sh site` | ✅ servi et testé par curl ; lecture WASM dans un vrai navigateur non testée |
| Vérifieur de track record (VALID / TAMPERED / PENDING / MISSING_ON_CHAIN) + démo de falsification | ✅ **sur testnet réel** : 1 lot VALID, falsification → TAMPERED |
| Carte agent `/.well-known/agent.json`, en-tête `payment-required-v2` (kaspa-x402) | ✅ ; règlement natif x402 non implémenté |
| Fusion : jambe on-chain alimentée par les features réseau Kaspa (BPS, frais, santé) | ✅ mock ; live non testé |
| Durcissement chaîne (UTXO exacts, masse KIP-9, frais) | ✅ hors ligne ; `sentiment` passé à 0,2 KAS (masse de stockage KIP-9 : 0,01 et 0,05 non payables, mesuré sur TN10) ; `measure-tx` à lancer une fois financé |
| Vrai paiement x402 sur testnet-10 | ✅ **fait, puis rejoué en une commande** (`./run.sh stage`, ~65 s) : 402 → 0,25 KAS payé → vérifié on-chain (déblocage 6-9 s, indexeur REST) → brief → décision → rafale de 3 appels → ancrage → track record VALID → falsification TAMPERED. Preuves : `pitch/txids-tn10.txt`, `pitch/stage-run-1212.log` |

## À savoir avant de coder (important)
- **Trouvaille KIP-9 (une force pour le pitch)** : nous avons mesuré sur testnet-10 que 0,01 KAS par appel est impossible sur L1 ; d'où ~0,2 KAS (environ un demi-centime) ; sous le centime plus tard via les covenants Toccata (au conditionnel). Frais réels ~0,002 KAS par paiement.
- **Prix minimum ~0,15 KAS par appel sur Kaspa L1** : la règle KIP-9 (masse de stockage) rejette les petits outputs. Mesuré avec le SDK : 0,01 et 0,05 KAS impossibles. Prix actuels : sentiment 0,2, brief 0,25, orderbook 0,2, volatilité 0,3 KAS. En testnet, le serveur refuse de démarrer sous 0,15. Pitch : « ~1/2 centime par appel ; sous le centime plus tard via les covenants Toccata (au conditionnel) ».
- **Vérification = 6 à 15 s** (l'indexeur api-tn10 est en retard) : code `payment_pending` + l'agent réessaie le même paiement. Après un ancrage, « en attente d'indexation » pendant ~30 s, puis MATCH.
- **Les dépenses demandent `ADMIN_TOKEN`** en mode testnet (dans `.env`, jamais commité).
- **Clés** : chacun crée son propre `.env` (`cp .env.example .env`). Wallet testnet : `faucet-tn10.kaspanet.io` dans un navigateur (protégé par Cloudflare).

## Lancer en 1 minute
```bash
cd sesame-k
./run.sh setup        # venv + dépendances (kaspa 2.1.0, fastapi…)
./run.sh test         # 295 tests
./run.sh site         # site local http://127.0.0.1:8402/site/
./run.sh stage        # LA démo de scène : testnet-10 réel (~65 s, ~1 KAS), repli auto sur stage-replay
./run.sh stage-replay # plan B : preuves réelles enregistrées + même déroulé en mock (REPLAY / MOCK)
./run.sh killer-demo  # démo complète en mock
./run.sh run-server   # tableau de bord sur http://127.0.0.1:8402/
```
Mode réel : `cp .env.example .env`, mets une clé testnet + `GEMINI_API_KEY`, puis `KASPA_MODE=testnet ./run.sh run-server`.
**Ne jamais commiter `.env`.**

## La démo de scène : `./run.sh stage` (plan B : `./run.sh stage-replay`)
402 brut → vrai paiement du brief 0,25 KAS → vérifié → décision expliquée → rafale de 3 appels (0,2 KAS) → ancrage → attente d'indexation → track record VALID → falsification TAMPERED, avec tous les liens `https://explorer-tn10.kaspa.org/txs/<txid>`. Le run réel de référence est dans `pitch/stage-run-1212.log`.

## La « killer demo » (moins de 3 s)
Actu Kaspa fraîche → l'agent demande `/v1/brief` → **402 : 0,25 KAS** → paiement sur Kaspa → vérifié → Gemini : **BULLISH 0,99** → signal fusionné **BUY 0,73** → achat papier → décision ancrée → **MATCH**.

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
- **Pitch** : `sesame-k/PITCH.md`, 6 slides, 3 min, démo `./run.sh stage`, plan B `./run.sh stage-replay`.
- **Docs techniques** : `sesame-k/research/` (DESIGN, KASPA_DEEP_ANALYSIS, TESTNET_FINDINGS, X402_ALIGNMENT), `sesame-k/docs/` (MCP, ADK, WEB).
- **Pitch et plan B** : `sesame-k/pitch/` (visuels, `deck.html`, runbook, Q&R jury, txids réels).

## Répartition proposée / prochaines étapes
1. ✅ Fait : KAS testnet reçus (1 000), vrais paiements + ancrages sur testnet-10.
2. **Avant 14 h** : ouvrir le site `/site/` dans un vrai navigateur (lecture WASM live jamais testée visuellement), mettre une clé Gemini pour la conversation ADK, répéter la démo en `KASPA_MODE=testnet`.
3. **15 h 30** : plus de nouvelles fonctionnalités.
4. **16 h 15** : vidéo de secours de 60 s (exécution réelle sur le testnet, liens explorateur).
5. **17 h** : pitch, répété deux fois avant.

## Questions encore ouvertes (à demander aux orgas)
- Heure limite de rendu, format attendu (repo ? vidéo ?), critères du jury.
- Le code écrit avant aujourd'hui est-il autorisé ? Par prudence, SESAME (notre bot existant) est présenté comme une passerelle optionnelle.

## Assets pitch (28/11, étape pitch)
Tous dans `sesame-k/pitch/` :
| Fichier | Rôle |
|---|---|
| `SESAME-K-Pitch-v2.pptx` | Deck v2 : 8 slides 16:9, notes FR chronométrées 3:00 (slides 1-5 et 8 = visuels 01-06, slides 6-7 construites en texte/formes) |
| `SESAME-K-Pitch-v2.pdf` | Export PDF du deck v2 (LibreOffice) |
| `build_deck_v2.py` | Script de génération (`.venv/bin/python pitch/build_deck_v2.py`, python-pptx) |
| `CUE-CARDS-FR.md` | Quoi dire et cliquer, seconde par seconde, commandes `stage`, `stage-replay`, `site`, `hello` |
| `DEMO-CHECKLIST.md` | Checklist T-30 min + arbre de décision Plan B |
| `VIDEO-PLAN-B.md` | Script vidéo 60 s plan par plan + commande d'enregistrement GNOME Wayland (non enregistrée) |
Existants (équipier) : `01-06 *.jpg`, `deck.html`, `SESAME-K-Pitch-Deck.pptx/.pdf`, `SESAME-K-OnePager-Jury.pdf`, `JURY-MASTER-PACK-FR.md`, `JURY-QA-AND-SCORING.md`, `DEMO-RUNBOOK-AND-PLAN-B.md`, `txids-tn10.txt`, `stage-run-1212.log`.
Honnêteté : kaspa402 testé hors ligne seulement ; jeton L2 et covenants Toccata = feuille de route (section L2 de `txids-tn10.txt` : « NOT DEPLOYED YET »).
