# SKC : SESAME-K Signal Credit (testnet) / jeton de credits

**Statut : Déployé sur Galleon testnet** (28/11/2026). Contrat [0xA5cDf2f6e168B06521de2305a77954698be52377](https://explorer.galleon-testnet.igralabs.com/address/0xA5cDf2f6e168B06521de2305a77954698be52377), source verifiee, ancre L1 `7db0d569cad1513846bc20ed735fb4006972000719e4cebf16b5143fc065b79c`, `token_demo.py --provenance` = OURS: VERIFIED. Tous les txids : `pitch/txids-tn10.txt`.
**Status: Deployed on Galleon testnet**, verified source, L1<->L2 provenance checked.

## FR
SKC est un ERC-20 minimal deploye sur **Igra Galleon testnet** (L2 EVM base sur Kaspa, chain id 38836, gaz iKAS).
Le serveur de signaux (owner) **mint 1 SKC par signal paye en KAS** ; l'agent **brule des SKC** (`buySignal`) pour acheter un signal, l'evenement `SignalBought` sert de recu.
TESTNET uniquement, non audite. Le paiement x402 reste sur Kaspa L1 (TN10) ; SKC est une couche de credits prepayes.

Commandes (venv du projet) :
```
python scripts/token_deploy.py --newkey      # cle L2 dans .env (L2_PRIVKEY, L2_ADDRESS), jamais affichee
python scripts/token_deploy.py --faucet      # 0.1 iKAS (faucet Igra, signature, sans captcha)
python scripts/token_deploy.py --build --deploy   # TOUT: deploy, mint, transfer, buySignal, ancre L1, setKaspaAnchor, verification explorer, txids
python scripts/token_deploy.py --resume 0xCONTRAT   # reprise sur un contrat existant (saute deploy/mint deja faits)
python scripts/token_deploy.py --verify           # re-soumettre la source a l'explorer si besoin
python scripts/token_demo.py --provenance         # verifie L1<->L2, affiche "OURS: VERIFIED"
python scripts/token_demo.py --run                # (re)jouer mint, transfer, buySignal
python scripts/token_demo.py --status        # lecture seule
```
**Limite connue** : Igra impose un prix de gaz minimum de 2000 gwei. Deploiement + 3 tx = ~1.3 iKAS ; le faucet donne 0.1 iKAS et refuse les portefeuilles > 0.1 iKAS. Il faut donc ~1.5 iKAS via un pont (KatBridge https://ikas.katbridge.com/ ou Kasperia) vers l'adresse `L2_ADDRESS`.

### Pourquoi c'est notre token
- **Notre source** : `contracts/SignalCredit.sol`, constantes publiques `project` ("SESAME-K - GDG EPITA x Kaspa hackathon 2026-11-28") et `repo` (github.com/SwannC-F/build-ai-on-kaspa).
- **Notre cle owner** : seule `L2_ADDRESS` (0xf16B...CB7b) peut mint, poser l'ancre ; `transferOwnership` reserve a l'owner.
- **Ancrage croise L1 <-> L2** : une tx Kaspa testnet-10 de notre wallet agent porte `SKC1 + chain id (2 o) + adresse du contrat (20 o) + keccak du bytecode runtime (32 o)` ; le contrat stocke ce txid dans `kaspaAnchorTx` (une seule fois). Notre adresse Kaspa pointe vers le contrat, le contrat pointe vers la tx Kaspa. Verification : `token_demo.py --provenance`.
- **Source verifiee sur l'explorer** (Blockscout Igra, solc 0.8.20, optimiseur 200) : l'explorer affiche notre code et notre nom.
- **iKAS n'est que le gaz** de Galleon, ce n'est pas notre jeton. Notre jeton est SKC (SESAME-K Signal Credit).

## EN
SKC is a minimal ERC-20 on **Igra Galleon testnet** (EVM based rollup on Kaspa, chain id 38836, gas token iKAS). The signal server (owner) mints 1 SKC per signal paid in KAS; the agent burns SKC via `buySignal` (event `SignalBought` = receipt). Testnet only, unaudited. x402 payment stays on Kaspa L1 (TN10).
Known limit: Igra enforces a 2000 gwei minimum gas price; deploy plus 3 txs cost about 1.3 iKAS, but the faucet only gives 0.1 iKAS and refuses wallets above 0.1. Fund about 1.5 iKAS through a bridge to `L2_ADDRESS`.

### Why this is our token
- **Our source**: `contracts/SignalCredit.sol` with public constants `project` and `repo` (github.com/SwannC-F/build-ai-on-kaspa).
- **Our owner key**: only `L2_ADDRESS` can mint and set the anchor; `transferOwnership` is owner-only.
- **L1 <-> L2 cross-anchor**: one Kaspa testnet-10 tx from our agent wallet carries `SKC1 + chain id (2 B) + contract address (20 B) + keccak(runtime bytecode) (32 B)`; the contract stores that txid once in `kaspaAnchorTx`. Our Kaspa address points at the contract and the contract points back. Check with `token_demo.py --provenance` (prints `OURS: VERIFIED`).
- **Verified source on the explorer** (Igra Blockscout, solc 0.8.20, optimizer 200): the explorer shows our code and name.
- **iKAS is only gas** on Galleon, it is not our token. Our token is SKC (SESAME-K Signal Credit).

Sources: https://igra-labs.gitbook.io/igralabs-docs/quickstart/network-info , https://faucet.igralabs.com/ (API /api/testnet/{status,challenge,drip}).
