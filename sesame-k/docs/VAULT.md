# Vault humain ↔ IA ↔ Kaspa / Human ↔ AI ↔ Kaspa Vault

## FR

**Concept.** L'humain garde une adresse Kaspa (le *vault*) dont l'IA ne voit jamais la clé. Il donne à l'agent un **mandat** : une enveloppe en KAS plus des règles (plafond horaire, prix max, fournisseurs autorisés, expiration). Le mandat est une politique JSON canonique ; son empreinte sha256 est publiée sur Kaspa TN10 (L1), sans smart contract. L'agent vérifie le mandat avant **chaque** achat ; chaque décision ancrée porte l'empreinte du mandat sous lequel elle a été prise.

**Flux.**
1. `grant` (humain → IA) : une tx vault → adresse de l'agent (l'enveloppe), payload `SKV1` + sha256(politique) = 36 octets ; sorties ≥ 0,2 KAS (KIP-9). La politique et le txid sont stockés dans `data/vault.json`.
2. Application (IA) : avant un achat payant, `Guard.check` refuse (`skip_vault_policy`, avec le motif `why`) si : mandat absent, politique altérée, révoqué, expiré, fournisseur hors liste, prix > max, plafond horaire dépassé, enveloppe épuisée. Le contrôle est dans `Agent.buy`/`buy_external` : un LLM ne peut pas le contourner. Le garde relit le fichier à chaque appel (le kill switch agit tout de suite, même serveur en marche).
3. `revoke` (humain, kill switch) : drapeau local immédiat + tx vault → vault, payload `SKV0` + empreinte (1 KAS, voir ci-dessous). L'agent refuse de payer.
4. `sweep` (retour déclenché par l'humain) : l'agent renvoie l'enveloppe non dépensée (ou `--all`, tout son solde moins la réserve de frais) au vault, signé par la clé de l'agent, payload `SKV2` + empreinte.
5. `status` : solde du vault, enveloppe utilisée / accordée, politique, txids + liens explorateur, et vérification on-chain : le payload du grant doit être `SKV1` + sha256(politique locale). Affiche **MANDAT VÉRIFIÉ**, ou **MANDAT ALTÉRÉ** si la politique locale a été modifiée (l'agent refuse alors aussi d'agir : `policy_tampered`), ou « EN ATTENTE » tant que l'indexeur ne voit pas la tx.

**Modèle de confiance (honnête).** La politique est **appliquée par le logiciel de l'agent**, publiée et ancrée sur Kaspa : on peut prouver après coup quelle politique était en vigueur et que chaque décision est restée dans le mandat (hash dans la décision, ancrée en merkle). Ce n'est **pas** une contrainte on-chain : un agent modifié, ou qui détient la clé de son propre portefeuille, pourrait dépenser l'enveloppe autrement ; la preuve montrerait alors l'écart, sans l'empêcher. L'application on-chain (covenants Toccata KIP-16/17/20) est une **feuille de route conditionnelle** à l'activation de ces KIP. La clé du vault ne quitte jamais la machine de l'humain ; l'agent ne la charge pas. Le drapeau de révocation local est la voie rapide, la tx `SKV0` est la preuve publique.

**Limites mesurées.** Sur TN10 une sortie de 0,2 KAS depuis un UTXO d'environ 3 KAS coûte un frais de masse de stockage > `MAX_FEE_SOMPI` ; la tx de révocation envoie donc 1 KAS au vault (récupérés). TESTNET-10 uniquement.

**Commandes** (depuis `sesame-k/`, venv du projet ; `KASPA_MODE=testnet` pour le réel, mock par défaut) :
```
python scripts/vault_cli.py init                       # clé vault dans .env (chmod 600), affiche seulement l'adresse
python scripts/vault_cli.py fund --kas 5               # (testnet) portefeuille agent -> vault
python scripts/vault_cli.py grant --kas 3 --max-per-hour 1 --max-price 0.3 --providers self,http://127.0.0.1:8403 --expires 2h
python scripts/vault_cli.py status [--json]
python scripts/vault_cli.py revoke
python scripts/vault_cli.py sweep [--kas X | --all]
VAULT_STATE=data/vault.json ...                        # active l'application dans le serveur/agent (opt-in)
```

## EN

**Concept.** The human keeps a Kaspa address (the *vault*) whose key the AI never sees. The human hands the agent a **mandate**: a KAS allowance plus rules (hourly cap, max price, provider whitelist, expiry). The mandate is a canonical JSON policy; its sha256 is published on Kaspa TN10 (L1), no smart contract. The agent checks the mandate before **every** paid buy; each anchored decision carries the hash of the mandate it ran under.

**Flows.**
1. `grant` (human → AI): one tx vault → agent address (the allowance), payload `SKV1` + sha256(policy) = 36 bytes; outputs ≥ 0.2 KAS (KIP-9). Policy and txid are stored in `data/vault.json`.
2. Enforce (AI): before a paid buy `Guard.check` refuses (`skip_vault_policy`, with a `why` code) on: no grant, tampered policy, revoked, expired, provider not listed, price above max, hourly cap, allowance exhausted. The check sits inside `Agent.buy`/`buy_external`, so an LLM cannot bypass it. The guard re-reads the state file on every call, so the kill switch works at once even with a running server.
3. `revoke` (human kill switch): immediate local flag + a vault → vault tx with payload `SKV0` + hash (1 KAS, see below). The agent refuses to pay.
4. `sweep` (human-triggered return): the agent sends the unspent allowance (or `--all`, whole balance minus a fee reserve) back to the vault, signed with the agent key, payload `SKV2` + hash.
5. `status`: vault balance, allowance used / granted, policy, txids with explorer links, and an on-chain check: the grant payload must equal `SKV1` + sha256(local policy). Prints **MANDAT VÉRIFIÉ**, or **MANDAT ALTÉRÉ** if the local policy was edited (the agent then refuses to act too: `policy_tampered`), or PENDING until the indexer shows the tx.

**Trust model (honest).** The policy is **enforced by the agent software**, published and anchored on Kaspa: one can prove afterwards which policy was in force and that each decision stayed inside the mandate (hash inside the decision, merkle-anchored). It is **not** an on-chain constraint: a modified agent, or one holding its own wallet key, could spend the allowance differently; the record would show the deviation without preventing it. On-chain enforcement (Toccata covenants KIP-16/17/20) is a **conditional roadmap** item, dependent on those KIPs going live. The vault key never leaves the human's machine and the agent does not load it. The local revoke flag is the fast path, the `SKV0` tx is the public proof.

**Measured limit.** On TN10 a 0.2 KAS output from a ~3 KAS UTXO has a storage-mass fee above `MAX_FEE_SOMPI`; the revoke tx therefore sends 1 KAS back to the vault (recovered). TESTNET-10 only.

**Real run (28/11/2026).** init, fund 5 KAS, grant 2 KAS (max 0.25 KAS/price), 2 buys of 0.2 KAS, a 0.3 KAS buy SKIPPED (`price_above_max`), sweep 1.6 KAS back, revoke, buy refused (`revoked`), status = MANDAT VÉRIFIÉ. Txids in `pitch/txids-tn10.txt` ("Vault humain↔IA").

## Integration notes (for the site and run.sh owners)
- Agent opt-in: export `VAULT_STATE=<abs path>/data/vault.json` before starting the server (run.sh); unset = unchanged behaviour. Decisions then carry `decision.vault = {policy_hash, revoked, used_sompi}` and econ gates carry `reason_code: skip_vault_policy`, `vault_why`, `vault_policy_hash`.
- "Vault" tab (read-only): add an endpoint returning `sesamek.vault.summary(sesamek.vault.Store())` and, for the check, `await sesamek.vault.verify(sk.chain, Store())` -> `{state, label}` (labels MANDAT VÉRIFIÉ / MANDAT ALTÉRÉ / EN ATTENTE). Show policy, used vs granted, grant/revoke/sweep links (`grant_url`, `revoke_url`, `sweeps[].url`). Never expose a revoke/grant button without the admin token; revoke needs the vault key, which stays in the CLI.
