# Vidéo Plan B — 60 s (à enregistrer, NON enregistrée)

Sortie : `pitch/demo-backup-60s.mp4` (ou .webm). Machine : Ubuntu GNOME sur Wayland.

## Outils présents (vérifié)
- Enregistreur d'écran intégré de GNOME Shell : OUI (raccourci **Ctrl+Shift+Alt+R**), sortie `~/Vidéos/Screencasts/*.webm` (VP8/WebM). Choix recommandé.
- `gst-launch-1.0` : présent (secours).
- `wf-recorder`, `ffmpeg`, OBS, Kooha, Peek, SimpleScreenRecorder : absents. Ne rien installer (disque ~3,5 GB).
- `gnome-screenshot` absent : pour une capture d'écran, touche PrtSc (outil intégré).

## Commande
1. Préparer : terminal agrandi, navigateur `/site/`, `./run.sh stop`, notifications coupées.
2. **Ctrl+Shift+Alt+R** : démarre (point rouge dans la barre), même combo pour arrêter. Limite par défaut 30 s sur certaines versions de GNOME : dans ce cas faire 2 prises de 30 s et les enchaîner à la main, ou utiliser le secours :
   `gst-launch-1.0 -e pipewiresrc ! videoconvert ! vp8enc deadline=1 ! webmmux ! filesink location=pitch/demo-backup-60s.webm` (Wayland demande l autorisation de partage d'écran via le portail ; Ctrl+C arrête proprement grâce à `-e`).
3. Fichier final : déplacer `~/Vidéos/Screencasts/<date>.webm` vers `pitch/demo-backup-60s.webm`. (WebM se lit dans Firefox/Chrome/VLC ; pas de conversion mp4 sans ffmpeg.)
4. Lancer pendant la prise la commande qui consomme ~1 KAS : `./run.sh stage` (65 s) ; ou plus court `./run.sh stage-replay` (replay clairement étiqueté).

## Script plan par plan (60 s)
| t | Plan | Action | Voix off |
|---|---|---|---|
| 0-5 s | Terminal plein écran | `curl -i http://127.0.0.1:8402/signal/orderbook` | « Un agent IA n'a pas de carte bancaire : le serveur répond HTTP 402, 0,20 KAS. » |
| 5-15 s | Navigateur `/site/` Réseau | Cliquer **Démo killer** | « L'agent paie en KAS sur Kaspa testnet-10, avec l'id de requête dans la transaction. » |
| 15-28 s | Résultat de la démo | Montrer le signal fusionné + lien explorateur | « Déblocage en 6 à 9 secondes, frais ~0,002 KAS. Signal fusionné : momentum, sentiment, on-chain. » |
| 28-40 s | Onglet explorateur | Ouvrir la TX de paiement (`cca4f68d…`) | « La transaction est réelle, visible sur explorer-tn10.kaspa.org. » |
| 40-52 s | `/site/` Track record | **Ancrer** -> **Vérifier** : MATCH ; lot VALID ; **Démo de falsification** -> TAMPERED | « Chaque décision est ancrée ; si on triche, TAMPERED. Kaspa prouve que l'agent n'a pas réécrit son histoire. » |
| 52-60 s | Slide 7 ou terminal `./run.sh hello` | Montrer 402 -> payé -> 200 (mode mock) | « Et kaspa402 : dix lignes pour monétiser une API en KAS. Testé hors ligne. Merci. » |

## Avant d'enregistrer / après
- [ ] Zone d'enregistrement sans notification, secrets (`.env`) jamais à l'écran.
- [ ] Prise réelle si possible (bandeau TESTNET) ; sinon mock avec bandeau visible et le dire dans la voix off.
- [ ] Relire la vidéo : aucun token, clé ou solde sensible visible.
- [ ] Cocher dans `DEMO-RUNBOOK-AND-PLAN-B.md` : « 60 s screen recording ».
