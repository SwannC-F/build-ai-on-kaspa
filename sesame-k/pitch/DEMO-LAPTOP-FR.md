# Runbook laptop de scène (Linux, machine neuve) : SESAME-K

Règle de sécurité : **les clés privées ne voyagent jamais** (ni Drive, ni GitHub, ni chat). Le laptop génère ses propres clés testnet ; le PC de dev finance seulement l'adresse publique. Tout est testnet-10.

## A. Installation (T-90 min, avec du wifi stable)

1. Paquets de base (une fois) :
   ```bash
   sudo apt update && sudo apt install -y git curl python3 python3-venv python3-pip xclip xdg-utils
   ```
   (`xclip` sert à copier le jeton admin sans l'afficher ; sous Wayland : `wl-clipboard`.)
2. Cloner le dépôt. **Il est privé** : il faut d'abord te connecter, soit `gh auth login` (GitHub CLI : `sudo apt install -y gh`), soit une clé SSH ajoutée à ton compte GitHub (alors cloner en `git@github.com:SwannC-F/build-ai-on-kaspa.git`).
   ```bash
   git clone https://github.com/SwannC-F/build-ai-on-kaspa.git
   ```
3. Aller dans le dossier et se placer sur la branche à jour :
   ```bash
   cd build-ai-on-kaspa/sesame-k
   git checkout mikael && git pull
   ```
4. Installer (venv + kaspa, fastapi, uvicorn, httpx, mcp ; ~2 min) :
   ```bash
   ./run.sh setup
   ```
5. Générer les clés fraîches du laptop (crée `.env` en mode 600, n'écrase jamais un `.env` existant, n'affiche que l'adresse publique) :
   ```bash
   ./run.sh init-env
   ```
6. **Envoie l'adresse affichée à Claude** (`kaspatest:...`, elle est publique) : le PC de dev la finance (>= 5 KAS testnet). Ne copie jamais le contenu de `.env`.

## B. Vérifications (T-30 min)

7. Checklist verte/rouge (chaque ligne rouge indique la correction) :
   ```bash
   ./run.sh preflight
   ```
   Le seul rouge attendu avant financement est le solde. Relance après réception des fonds (indexeur : 10 à 30 s).
8. Échauffement : un pas d'agent + un ancrage sur testnet, attente d'indexation, vérification du track record (< 1 KAS) :
   ```bash
   ./run.sh warmup
   ```
   Il doit finir sur `TRACK RECORD : VALID`. Ainsi l'onglet « Track record » montrera déjà un lot VALID sur scène.
9. Répétition de sécurité, sans fonds ni réseau : `./run.sh stage-replay` doit finir sans erreur.

## C. Le jour J (T-10 min)

10. Lancer la démo (fait preflight, démarre le site en testnet, `LLM=rules` sans clé Gemini, `ECON_MARGIN=0` pour que l'achat du brief soit garanti, ouvre `http://127.0.0.1:8402/site/` et le PDF `pitch/SESAME-K-Pitch-v3.pdf`, copie le jeton admin dans le presse-papiers) :
    ```bash
    ./run.sh demo-day
    ```
11. Dans le navigateur, **colle le jeton (Ctrl+V) dans le champ « jeton admin »** du site, avant de monter sur scène. Sans `xclip`, ouvre `.env` hors écran partagé et copie la ligne `ADMIN_TOKEN=`.
12. Les 3 clics sur scène :
    1. onglet **Réseau Kaspa** (WASM en direct) ;
    2. onglet **Agent IA** puis **Démo killer (brief 0,25 KAS)** (~10 s, ouvrir le txid sur l'explorateur) ;
    3. onglet **Track record** : VALID, puis **Démo de falsification** : TAMPERED.
13. Fin : `Ctrl-C` dans le terminal de `demo-day` (arrêt propre du serveur).

## D. Plan B

| Situation | Commande |
|---|---|
| Testnet ou wifi HS, ou déblocage > 20 s | `./run.sh stop` puis `./run.sh stage-replay` (preuves réelles enregistrées + même déroulé en mock, annoncé REPLAY/MOCK) |
| Le site ne démarre pas | `./run.sh stop ; ./run.sh stage-replay` en terminal, slides en plein écran |
| Panne totale (laptop, écran) | vidéo `pitch/SESAME-K-explainer-20s.webm` (`xdg-open pitch/SESAME-K-explainer-20s.webm`), puis explorateur sur le téléphone (liens dans `pitch/PROOFS.md`) |
| Gemini en panne | rien à faire (sans clé : `LLM=rules`) |

Annoncer honnêtement tout mode MOCK/REPLAY.

## E. Sur le laptop

- **Fermer** : navigateur avec dizaines d'onglets, Slack/Discord/mails, Docker, IDE, mises à jour automatiques, cloud sync, Bluetooth/AirDrop ; notifications en « ne pas déranger » ; veille et économiseur d'écran désactivés ; secteur branché.
- **Garder ouvert** : un terminal (police agrandie, répertoire `sesame-k/`) et le navigateur (zoom 125 %).
- **Wifi** : teste `curl -sI https://api-tn10.kaspa.org | head -1` en salle. Garde le **partage de connexion du téléphone** déjà enregistré en secours (le laptop ne doit pas hésiter entre deux réseaux : désactiver la reconnexion automatique du wifi de la salle si elle est instable). Relance `./run.sh preflight` après tout changement de réseau.
- Ne jamais afficher `.env` (clé, jeton). Avant de projeter : `clear`, et pas de `cat .env`.
