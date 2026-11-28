# Explorateur local SESAME-K (testnet-10, lecture seule)

Page : `/site/explorer.html` (liens profonds `#tx=<txid>` et `#addr=<kaspatest:...>`). Code : `sesamek/explorer.py` (APIRouter), `web/explorer.html`, `web/explorer.js`.

## API (GET uniquement)
- `/api/explorer/tx/{txid}` : txid = 64 hex minuscules (sinon 422). Retourne accepte, heure, blocs, entrees (adresse/montant resolus pour les 3 premieres), sorties (KAS + role), payload hex et decode.
- `/api/explorer/address/{addr}` : `kaspatest:` seulement (`kaspa:` = 400, format invalide = 422). Solde + 20 dernieres transactions avec role du payload.
- `/api/explorer/proofs` : `pitch/txids-tn10.txt` en groupes (x402, ancrages, vault, multi-fournisseurs, x402 natif, token SKC, autres). Les lignes L2 (Igra Galleon) restent des liens externes.
- `/api/explorer/dag` : score DAA et infos `/info/blockdag`.

## Decodage du payload
`SK1`+racine = ancrage track record ; `SKV1/SKV0/SKV2`+hash = mandat vault (grant/revoke/sweep) ; `SKC1`+chaine+contrat+codehash = provenance token SKC ; `sk_xxx` = paiement x402 ; sinon brut.
Roles : adresses agent et serveur (reglages), coffre humain (`VAULT_ADDR`/`VAULT_ADDRESS` du `.env` ou ligne "vault address" des preuves). Champs publics uniquement, aucune cle.

## Garde-fous
Cache 30 s, 2 requetes amont/s max, timeout 8 s, ids valides par regex avant toute URL. Mode mock : fixtures (hors ligne). Le bouton "Verifier contre le journal local" appelle `/api/trackrecord`. Les liens vers l'explorateur public sont marques "(lien public, non verifie)".
