# SESAME-K — Jury Master Pack (Build AI on Kaspa, 28/11/2026)

## 1. Pitch 3:00 — Checkpoints exacts

| Temps | Slide | Action live / Message clé |
|---|---|---|
| **0:00–0:20** | Slide 1 (Cover) | « Un agent IA n'a pas de carte bancaire. HTTP 402 existe depuis 1997 ; avec Kaspa, payer chaque signal à l'appel devient réaliste. » |
| **0:20–0:50** | Slide 2 (Problème/Solution) | Terminal `curl -i http://127.0.0.1:8402/signal/orderbook` -> JSON 402 (`0,20 KAS`, `kaspatest:`, `request_id` lié au payload). |
| **0:50–1:10** | Slide 3 (Archi ADK+MCP+Kaspa) | **Google ADK + 10 outils MCP -> Serveur x402 -> Kaspa TN10 -> Intel (5 RSS + 5 CEX + chaîne) -> Ancrage SK1**. |
| **1:10–2:10** | Slide 4 (Démo Live 90s) | Sur `/site/` (`./run.sh site`) : **Démo killer (brief 0,25 KAS)** -> fusion `0,50*mom + 0,35*sent + 0,15*onchain` -> **Ancrer la racine** -> **Vérifier (`MATCH`)**. |
| **2:10–2:25** | Slide 4 (Track Record) | Onglet **Track record** : lot **VALID**, puis **Démo de falsification** -> **TAMPERED** *(en mémoire, journal intact)* : « Kaspa prouve que l'agent n'a pas réécrit son histoire. » |
| **2:25–2:45** | Slide 5 (KIP-9 & Honnêteté) | Mode **Auto** (PnL brut vs net du coût signaux). Mentionner la **mesure réelle KIP-9** (`0,20 / 0,25 KAS`, frais `~0,002 KAS`, **286 tests verts**). |
| **2:45–3:00** | Slide 6 (Roadmap) | Plug-in **SESAME** (`sesame_bridge.py`), marketplace x402 multi-fournisseurs, appels sub-cent via covenants Toccata (au conditionnel), mainnet après audit. |

---

## 2. Preuves réelles Kaspa Testnet-10 (déjà exécutées le 28/11/2026)

- **Faucet 1 000 KAS** : `https://explorer-tn10.kaspa.org/txs/3f92b6be64f60a686d254a9459caf59fa3dbd1ca7a5c6093f2bd6cf7c8e7582b`
- **Paiement x402 `0.25 KAS` (`/v1/brief`, unlock `6.1 s`, total `7.7 s`)** :
  `https://explorer-tn10.kaspa.org/txs/cca4f68d4ab02eef392cca8cc37153a2190e92015c5e1ad77cba8032ed4b1364`
- **Ancrage `SK1` + racine Merkle (`MATCH` on-chain, track record `VALID`, tamper -> `TAMPERED`)** :
  `https://explorer-tn10.kaspa.org/txs/08ad45f1e516ceb42999e8ce12f9e2cfb912c5c6387a788d84f1e05fc20ccfce`

---

## 3. Top 10 Questions Jury & Réponses Express (15 s)

1. **Pourquoi 0,20 / 0,25 KAS et pas 0,01 KAS ?**
   *Réponse killer Kaspa :* Nous l'avons mesuré en live sur TN10 avec `kaspa.calculate_storage_mass` : la règle **KIP-9** (plafond 100 000) rejette les outputs de 0,01 et 0,05 KAS. Le plancher réel L1 est ~0,15 KAS (~0,5 centime/appel, ~0,002 KAS de frais). Pour du sub-centime, les futurs covenants Toccata (KIP-16/17/20) ouvriront des crédits prépayés.
2. **Pourquoi 6 à 9 s pour débloquer le signal alors que Kaspa fait 10 BPS ?**
   La transaction passe le consensus en ~1 s, mais l'indexeur REST public `api-tn10.kaspa.org` met 6–15 s à exposer la TX. Nous avons ajouté un statut dédié `payment_pending` avec retry automatique ; l'étape suivante est une lecture directe mempool/wRPC (< 2 s).
3. **Comment empêchez-vous le rejeu ou le vol d'un txid ?**
   Chaque HTTP 402 génère un `request_id` unique (TTL 120 s) obligatoire dans le champ `payload` de la TX, vérifié sur montant `>= maxAmountRequired` + adresse `payTo`, puis marqué consommé de façon atomique en SQLite (`request_id` + `txid UNIQUE`).
4. **Quel est le rôle exact de l'IA (Gemini / Google ADK) ?**
   Séparation stricte : la fusion (`0,50*mom + 0,35*sent + 0,15*onchain`) est déterministe et reproductible ; Gemini score le sentiment news, gère le budget d'achat de signaux et génère l'explication (dont le hash est ancré). L'agent Google ADK consomme nos 10 outils MCP (`./run.sh adk-demo`).
5. **Comment prouver que l'historique de trading n'est pas truqué ?**
   Chaque lot de décisions canoniques est haché en racine de Merkle et ancré dans une TX Kaspa (`payload = SK1 + root`). Notre vérifieur recalcule la racine locale et compare à la chaîne : **VALID** — puis notre démo live altère 1 décision en mémoire et montre **TAMPERED** instantanément.
6. **Votre backtest est-il réaliste ?**
   Oui par honnêteté : frais 0,1 % + slippage 0,2 %, zéro optimisation de poids, et **sentiment/on-chain forcés à 0** pour éviter tout lookahead bias (pas d'historique de sentiment). S'il sous-performe le buy-and-hold, on l'affiche tel quel.
7. **Et si le réseau ou Gemini tombe sur scène ?**
   Fallback LLM automatique (`Gemini -> Ollama local qwen2.5:1.5b -> règles`), mode **MOCK** assumé avec bandeau orange explicite, vidéo Plan B 60 s + 2 txids réels déjà vérifiés sur `explorer-tn10.kaspa.org`.
8. **Sécurité des fonds ?**
   100 % paper trading, 100 % Testnet-10 (`kaspa:` refusé au démarrage), zéro clé d'exchange, endpoints de dépense protégés par `ADMIN_TOKEN`, aucune clé privée dans le navigateur (`/site/`).
9. **Comment s'intègre votre bot SESAME ?**
   Via `sesamek/intel/sesame_bridge.py` (`Strategy` swappable) — sans toucher ni aux paiements x402 ni à l'ancrage Kaspa.
10. **Modèle économique ?**
    N'importe quel fournisseur de signaux, recherche ou données on-chain peut monétiser un endpoint en 10 lignes de middleware x402 payé à l'appel en KAS, sans KYC Stripe ni abonnement mensuel.
