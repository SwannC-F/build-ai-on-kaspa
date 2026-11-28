# SKC : SESAME-K Signal Credit (testnet) / jeton de credits

## FR
SKC est un ERC-20 minimal deploye sur **Igra Galleon testnet** (L2 EVM base sur Kaspa, chain id 38836, gaz iKAS).
Le serveur de signaux (owner) **mint 1 SKC par signal paye en KAS** ; l'agent **brule des SKC** (`buySignal`) pour acheter un signal, l'evenement `SignalBought` sert de recu.
TESTNET uniquement, non audite. Le paiement x402 reste sur Kaspa L1 (TN10) ; SKC est une couche de credits prepayes.

Commandes (venv du projet) :
```
python scripts/token_deploy.py --newkey      # cle L2 dans .env (L2_PRIVKEY, L2_ADDRESS), jamais affichee
python scripts/token_deploy.py --faucet      # 0.1 iKAS (faucet Igra, signature, sans captcha)
python scripts/token_deploy.py --build --deploy
python scripts/token_demo.py --run           # mint, transfer, buySignal -> pitch/txids-tn10.txt
python scripts/token_demo.py --status        # lecture seule
```
**Limite connue** : Igra impose un prix de gaz minimum de 2000 gwei. Deploiement + 3 tx = ~1.3 iKAS ; le faucet donne 0.1 iKAS et refuse les portefeuilles > 0.1 iKAS. Il faut donc ~1.5 iKAS via un pont (KatBridge https://ikas.katbridge.com/ ou Kasperia) vers l'adresse `L2_ADDRESS`.

## EN
SKC is a minimal ERC-20 on **Igra Galleon testnet** (EVM based rollup on Kaspa, chain id 38836, gas token iKAS). The signal server (owner) mints 1 SKC per signal paid in KAS; the agent burns SKC via `buySignal` (event `SignalBought` = receipt). Testnet only, unaudited. x402 payment stays on Kaspa L1 (TN10).
Known limit: Igra enforces a 2000 gwei minimum gas price; deploy plus 3 txs cost about 1.3 iKAS, but the faucet only gives 0.1 iKAS and refuses wallets above 0.1. Fund about 1.5 iKAS through a bridge to `L2_ADDRESS`.

Sources: https://igra-labs.gitbook.io/igralabs-docs/quickstart/network-info , https://faucet.igralabs.com/ (API /api/testnet/{status,challenge,drip}).
