# Checklist démo — T-30 min (SESAME-K)

Dossier : `sesame-k/`. **Machine de scène = laptop Linux neuf : suivre `pitch/DEMO-LAPTOP-FR.md`** (setup, init-env, financement par le PC de dev, preflight, warmup, demo-day). Clés privées : jamais de transfert, le laptop génère les siennes. Ne jamais afficher ni coller le contenu de `.env` (clé privée, ADMIN_TOKEN, clé Gemini).

## T-30 : automatisé (laptop)
- [ ] `./run.sh preflight` : tout vert (Python, deps, `.env` 600, api-tn10, solde >= 2 KAS, UTXO, port 8402, WASM, deck v3 PDF, vidéo, PROOFS.md). Chaque rouge affiche sa correction.
- [ ] `./run.sh warmup` : se termine sur `TRACK RECORD : VALID` (< 1 KAS) ; l'onglet Track record montre déjà un lot VALID.
- [ ] `./run.sh demo-day` : lance le site testnet (`LLM=rules` sans clé Gemini, `ECON_MARGIN=0`), ouvre `/site/` + le PDF v3, copie le jeton admin (à coller dans le site). Ctrl-C = arrêt propre.

## T-30 : environnement (manuel)
- [ ] Secteur + chargeur branchés, mode « ne pas déranger » (GNOME : notifications off), économiseur d'écran/veille désactivés.
- [ ] Fermer les applis lourdes (Chrome extras, IDE, Docker, soffice, vidéo). Machine : peu de RAM, un seul processus lourd à la fois.
- [ ] Disque : `df -h .` (au moins 1 GB libre).
- [ ] Ports libres : `ss -ltn | grep -E ':8402|:8403'` doit être vide ; sinon `./run.sh stop`.
- [ ] `.env` présent : `test -f .env && echo ok` (ne pas l'ouvrir en public). Contient `KASPA_MODE`, `KASPA_PRIVKEY`, `ADMIN_TOKEN` (obligatoire en testnet pour toute dépense), `GEMINI_API_KEY` (optionnelle : sans elle, repli Ollama puis règles).
- [ ] Solde >= 5 KAS : lancer `./run.sh site` en testnet, lire le solde sur `/site/` (onglet Portefeuille) ou dans `curl -s http://127.0.0.1:8402/api/state` (champ `balance_kas`). Sinon faucet : https://faucet-tn10.kaspanet.io/ (navigateur, protégé Cloudflare). Une démo `stage` coûte ~1 KAS.
- [ ] Tests (une fois, calme) : `./run.sh test` -> 295+ verts.

## T-20 : répétition technique
- [ ] `./run.sh stage-replay` : doit finir sans erreur (plan B sûr, hors réseau TN10).
- [ ] `./run.sh stage` : un run complet réel (~65 s). Noter les nouveaux txids dans `pitch/txids-tn10.txt` (ajoutés automatiquement). Dépense plafonnée à 5 KAS.
- [ ] Lancer ensuite `./run.sh site` (laisser tourner dans un terminal dédié).

## T-15 : réseau
- [ ] Wifi de la salle testé (`curl -sI https://api-tn10.kaspa.org | head -1`). Si lent/filtré : partage de connexion du téléphone en secours, SSID déjà enregistré.
- [ ] Si aucun réseau : décision Plan B ci-dessous (replay local).

## T-10 : onglets navigateur à pré-ouvrir (dans cet ordre)
1. `http://127.0.0.1:8402/site/` onglet **Réseau**
2. `http://127.0.0.1:8402/site/` onglet **Track record** (2e onglet, même page)
3. Explorateur : `https://explorer-tn10.kaspa.org/txs/cca4f68d4ab02eef392cca8cc37153a2190e92015c5e1ad77cba8032ed4b1364` (paiement 0,25 KAS)
4. Explorateur : `https://explorer-tn10.kaspa.org/txs/08ad45f1e516ceb42999e8ce12f9e2cfb912c5c6387a788d84f1e05fc20ccfce` (ancrage SK1)
5. `https://explorer-tn10.kaspa.org/txs/10c9c30204f76d21971d213de2b49c8e89923521ea03acdff1075a1e459def7f` (ancrage du run stage)
- [ ] Deck ouvert en plein écran sur l'autre écran : `pitch/SESAME-K-Pitch-v3.pptx` (ou `pitch/SESAME-K-Pitch-v3.pdf` en secours ; `demo-day` ouvre déjà le PDF). Notes FR visibles côté présentateur.
- [ ] Terminal : police agrandie (Ctrl+plus), fond sombre, répertoire `sesame-k/`, commande `curl -i http://127.0.0.1:8402/signal/orderbook` préparée dans l'historique.
- [ ] Zoom navigateur 125 %.

## T-2
- [ ] `/site/` répond ; bandeau de mode lisible (TESTNET ou MOCK).
- [ ] Chronomètre 3:00 lancé en main, cue cards `pitch/CUE-CARDS-FR.md` imprimées ou sur le téléphone.
- [ ] Vidéo de secours : `pitch/SESAME-K-explainer-20s.webm` (`xdg-open`), à ouvrir une fois pour tester le codec.

## Arbre de décision Plan B
```
Le serveur /site/ démarre ?
 ├─ non -> ./run.sh stop ; relancer ; si toujours non -> ./run.sh stage-replay en terminal (slides en plein écran)
 └─ oui
     Wifi + api-tn10 OK ?
      ├─ non -> KASPA_MODE=mock ./run.sh site ; annoncer le bandeau orange MOCK ; montrer les txids réels de la slide 6
      └─ oui
          Solde >= 5 KAS ? ──non──> mock + preuves réelles (slide 6, onglets explorateur)
          │ oui
          Démo killer : déblocage > 20 s ou erreur payment_pending persistante ?
            ├─ oui -> ne pas insister : passer à Track record avec un lot déjà ancré, ou ./run.sh stage-replay ; dire « indexeur public lent, c'est le cas documenté »
            └─ non -> flux normal
Panne totale (laptop, écran) -> vidéo pitch/SESAME-K-explainer-20s.webm (voir VIDEO-PLAN-B.md), puis explorateur sur le téléphone.
Gemini en panne -> aucun geste : repli automatique Ollama puis règles.
```
Règle d'or : annoncer honnêtement tout mode MOCK/REPLAY ; ne jamais le faire passer pour du réel.
