# SESAME-K : cas d'usage

**SESAME-K : des agents IA qui paient à l'appel en KAS, sous mandat humain, avec un historique prouvé sur Kaspa.**

*Hackathon Build AI on Kaspa, 28/11/2026, Finance × IA. Testnet-10 uniquement. Les txids cités sont dans `pitch/txids-tn10.txt` (14/14 acceptés on-chain, `pitch/PROOFS.md`).*

## Les cas d'usage (7 + 1 optionnel)

### 1. Agent de trading qui achète ses signaux à l'appel
- **Qui** : un desk quant ou un développeur d'agent de trading.
- **Douleur** : les données de marché se vendent par abonnement mensuel, avec carte bancaire et KYC. Un agent n'a ni l'un ni l'autre, et paie même les jours où il n'a pas besoin du signal.
- **Solution** : (1) l'agent demande `/v1/brief` ; (2) le serveur répond 402 « 0,25 KAS » ; (3) la porte économique décide si le signal vaut son prix (volatilité, fraîcheur des actus, redondance) ; (4) paiement en KAS, retry avec le txid ; (5) signal fusionné 0,5 momentum + 0,35 sentiment + 0,15 on-chain, ordre papier, explication.
- **Fonction** : serveur x402, porte économique, agent, stratégie fusionnée.
- **Preuve** : paiement `75d4eb6c…` (0,25 KAS, déblocage 9 s), `./run.sh stage` rejoué en ~65 s (`2d2d8286…` + rafale `40599685…`, `5151dc8e…`, `9e41cae3…`), `pitch/stage-run-1212.log`.
- **Maturité** : **Démo réelle testnet** (trading en papier).

### 2. Fournisseur de données qui monétise un endpoint en ~8 lignes
- **Qui** : un fournisseur d'API, de données on-chain ou de recherche.
- **Douleur** : Stripe, comptes clients, clés d'API, abonnements : lourd pour vendre un appel à quelques centimes.
- **Solution** : (1) `pay = Paywall(app)` ; (2) `@pay(price_kas=0.2)` sur la route ; (3) le client reçoit le 402, paie, réessaie ; (4) le serveur vérifie montant, destinataire, rejeu, et sert. Exemples : `examples/provider_whales.py` (alertes baleines), le coffre de données payant `examples/vault_paywall.py` (fichiers vendus par hash SHA-256, le client prouve ce qu'il a reçu), le site payant de Swann (`demo_chat/`, rapports DAG Weekly fictifs).
- **Fonction** : paquet `kaspa402` (paywall, client, plancher KIP-9, anti-rejeu), multi-fournisseurs.
- **Preuve** : multi-fournisseur réel, alerte baleine externe `d697e390…` + brief interne `e1bbd55d…` ; `./run.sh hello` (mock). Le site de Swann et le coffre de données : démo mock.
- **Maturité** : **Démo réelle testnet** (multi-fournisseur) ; site Swann et coffre de données **Démo mock**.

### 3. Portefeuille d'agent sous mandat humain (Vault)
- **Qui** : un trésorier, un fonds, ou tout humain qui confie du budget à une IA.
- **Douleur** : donner sa clé à un agent, c'est lui donner tout le portefeuille. Sans clé, il ne peut rien faire.
- **Solution** : (1) `grant` : l'humain envoie l'enveloppe à l'agent, avec la politique (plafond horaire, prix max, fournisseurs, expiration) dont l'empreinte est publiée `SKV1` ; (2) avant chaque achat, le garde refuse hors mandat ; (3) `revoke` = coupe-circuit immédiat + preuve `SKV0` ; (4) `sweep` : l'enveloppe non dépensée revient au vault (`SKV2`) ; (5) `status` : MANDAT VÉRIFIÉ ou ALTÉRÉ.
- **Fonction** : Vault SKV1/SKV0/SKV2 (`docs/VAULT.md`), `scripts/vault_cli.py`.
- **Preuve** : run réel du 28/11 : grant `2bb5a316…`, 2 achats dans le mandat (`c125a82f…`, `e1bb71c1…`), achat à 0,3 KAS refusé (`price_above_max`, aucune tx), sweep `7a8077b4…`, revoke `cf27584b…`, achat refusé ensuite, statut MANDAT VÉRIFIÉ.
- **Maturité** : **Démo réelle testnet** ; appliqué par le logiciel de l'agent, pas on-chain.

### 4. Historique d'IA vérifiable (audit, conformité)
- **Qui** : un gérant, un auditeur, un régulateur, un client d'un robot de trading.
- **Douleur** : un historique de performance d'un algorithme se retouche après coup, et rien ne prouve qu'il est complet.
- **Solution** : (1) chaque décision est hachée (SHA-256) avec son mandat ; (2) les hachages forment une racine de Merkle ; (3) la racine est ancrée dans une tx Kaspa (`SK1`) ; (4) n'importe qui recalcule et compare : VALID, TAMPERED, PENDING ou MISSING_ON_CHAIN.
- **Fonction** : ancrage SK1, vérifieur de track record, explorateur local (`docs/EXPLORER.md`).
- **Preuve** : ancrage `10c9c302…` (racine `244c76cd…`) relu on-chain = MATCH, lot VALID, falsification d'une décision = TAMPERED ; ancrage `a0e5a19a…` (warmup).
- **Maturité** : **Démo réelle testnet**.

### 5. Commerce d'agent à agent via MCP et Google ADK
- **Qui** : un développeur d'agents (Claude, Gemini, ADK) qui veut qu'un agent achète une donnée tout seul.
- **Douleur** : chaque fournisseur a son API et sa facturation : un agent ne sait pas acheter de façon générique.
- **Solution** : (1) l'agent charge le serveur MCP (10 outils : `get_price_menu`, `buy_signal`, `get_market_brief`, `verify_decision`, `anchor_now`…) ; (2) il lit le menu et les prix (carte `/.well-known/agent.json`) ; (3) il appelle `buy_signal` : 402, paiement, signal ; (4) les outils qui dépensent passent par le budget et le jeton admin.
- **Fonction** : serveur MCP, agent Google ADK (`docs/MCP.md`, `docs/ADK.md`), carte agent.
- **Preuve** : câblage et outils testés (295 tests verts) ; le paiement sous-jacent est réel (cas 1). La conversation ADK complète n'a pas été exécutée (pas de clé Gemini).
- **Maturité** : **Démo mock** (outils MCP) ; conversation ADK : roadmap proche.

### 6. Crédits de signaux prépayés (jeton SKC)
- **Qui** : un client qui veut des crédits d'appels plutôt qu'un paiement à chaque fois ; à terme, un abonnement.
- **Douleur** : payer chaque appel sur L1 coûte ≥ ~0,15 KAS (plancher KIP-9), et le paiement unitaire ne se prête pas aux très petits montants.
- **Solution** : (1) le serveur mint 1 SKC par signal payé en KAS ; (2) l'agent brûle des SKC (`buySignal`) pour acheter, l'événement `SignalBought` sert de reçu ; (3) le contrat pointe vers une ancre Kaspa L1 (`SKC1`) et inversement : provenance L1↔L2 vérifiable (`OURS: VERIFIED`).
- **Fonction** : jeton ERC-20 SKC sur Igra Galleon testnet (`docs/TOKEN.md`).
- **Preuve** : contrat `0xA5cDf2f6…2377` (source vérifiée), mint `1b6b7356…`, `buySignal` `7559aeb7…`, ancre L1 `7db0d569…`.
- **Maturité** : **Démo réelle testnet** (L2) ; l'achat de signal x402 avec SKC n'est pas branché au serveur : roadmap.

### 7. Robot de veille ou d'actualités qui paie du sentiment premium
- **Qui** : un robot de recherche, de veille ou de newsletter financière.
- **Douleur** : le sentiment de marché IA est vendu en abonnement ; le robot n'a besoin que de quelques scores par jour.
- **Solution** : (1) le robot appelle `/v1/sentiment` (0,2 KAS) ou `/v1/brief` (0,25 KAS) ; (2) il paie et reçoit un score (ex. BULLISH 0,99) calculé sur les actus RSS ; (3) `/v1/funding` (0,3 KAS) s'ajoute en 4 étapes (`docs/EXTENDING.md`) ; (4) la décision est ancrée comme au cas 4.
- **Fonction** : `/v1/sentiment`, `/v1/brief`, `/v1/funding`, couche intel.
- **Preuve** : rafale de 3 appels `/v1/sentiment` (`40599685…`, `5151dc8e…`, `9e41cae3…`), brief `2d2d8286…`. `/v1/funding` : test automatisé uniquement (mock).
- **Maturité** : sentiment et brief **Démo réelle testnet** ; funding **Démo mock**.

### 8. (Optionnel) Achat de signaux pour une DAO ou un fonds quant
- **Qui** : une DAO ou un fonds qui veut acheter des signaux avec une trésorerie encadrée.
- **Douleur** : approbations manuelles à chaque achat, ou procuration large sans contrôle.
- **Solution** : mandat Vault (cas 3) avec liste de fournisseurs, plafonds et expiration ; achats multi-fournisseurs (cas 2) ; historique ancré (cas 4) pour le reporting. L'application on-chain par covenants (KIP-16/17/20) est conditionnelle à leur activation.
- **Preuve** : aucune en soi, chaque brique est démontrée séparément.
- **Maturité** : **Roadmap**.

## Matrice

| # | Cas d'usage | Fonction | Preuve | Maturité |
|---|---|---|---|---|
| 1 | Agent de trading | x402 + porte économique | `75d4eb6c…`, `./run.sh stage` | Démo réelle testnet |
| 2 | Fournisseur de données | kaspa402, multi-fournisseurs | `d697e390…` + `e1bbd55d…` | Réelle (multi) / mock (site, coffre) |
| 3 | Portefeuille sous mandat | Vault SKV1/SKV0/SKV2 | `2bb5a316…` → `cf27584b…` | Démo réelle testnet |
| 4 | Historique vérifiable | Ancrage SK1, vérifieur | `10c9c302…` MATCH, TAMPERED | Démo réelle testnet |
| 5 | Agent à agent | MCP + ADK | 295 tests, câblage | Démo mock |
| 6 | Crédits SKC | Jeton Igra, ancre L1↔L2 | contrat `0xA5cDf2f6…`, `7db0d569…` | Réelle testnet (L2) |
| 7 | Robot de veille | `/v1/sentiment`, `/v1/brief`, `/v1/funding` | `40599685…`, `2d2d8286…` | Réelle (sentiment) / mock (funding) |
| 8 | DAO / fonds quant | Vault + multi-fournisseurs | n/a | Roadmap |

## Limites honnêtes
- **Testnet-10 uniquement**, aucun fonds réel ; **non audité** ; trading en **papier**.
- Le **mandat Vault est appliqué par le logiciel** de l'agent, publié et ancré sur Kaspa : un agent modifié pourrait dépenser autrement, la preuve montrerait l'écart sans l'empêcher. Les covenants (Toccata) sont une **feuille de route conditionnelle**.
- **Plancher KIP-9 ~0,15 KAS par appel** (0,01 et 0,05 KAS mesurés non payables) : environ un demi-centime ; sous le centime plus tard, au conditionnel.
- **Indexeur REST en retard de 6 à 9 s** (jusqu'à 15 s) : le déblocage n'est pas instantané (`payment_pending`).
- **Aligné sur kaspa-x402, non certifié** : liaison par mémo ; le règlement natif a été joué une fois (`d84172ee…`), mais n'est pas la voie par défaut.
- Vérification 0-conf par défaut : ne rien vendre d'irréversible derrière.
- Le jeton SKC est une couche de crédits de démonstration, non audité.

## Business model en une phrase
Les fournisseurs de signaux et de données vendent chaque appel en KAS sans KYC ni abonnement, via un middleware de ~8 lignes ; SESAME-K apporte le mandat humain et la preuve d'historique qui rendent ces achats acceptables par ceux qui financent l'agent.

## Prochaines étapes
1. Conversation Google ADK complète (clé Gemini) et lecture directe mempool/wRPC (< 2 s).
2. Brancher les crédits SKC au serveur de signaux (achat d'un signal par burn).
3. Marketplace multi-fournisseurs et extraction autonome de `kaspa402`.
4. Covenants Toccata (mandat appliqué on-chain, appels sub-centime), si activés ; mainnet seulement après audit.
