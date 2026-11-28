"""Builds pitch/SESAME-K-Pitch-v2.pptx (8 slides, 16:9). Run: .venv/bin/python pitch/build_deck_v2.py"""
import os
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

D = os.path.dirname(os.path.abspath(__file__))
BG, PANEL, TEAL, BLUE, RED, WHITE, GREY = (RGBColor(*c) for c in
    [(0x07,0x0d,0x14),(0x10,0x1b,0x27),(0x49,0xe0,0xc0),(0x4a,0xb8,0xff),(0xff,0x6b,0x6b),(0xf2,0xf6,0xfa),(0xa9,0xb8,0xc8)])
SANS, MONO = "DejaVu Sans", "DejaVu Sans Mono"

prs = Presentation(); prs.slide_width = Inches(13.333); prs.slide_height = Inches(7.5)
blank = prs.slide_layouts[6]

def image_slide(img, notes):
    s = prs.slides.add_slide(blank)
    s.shapes.add_picture(os.path.join(D, img), 0, 0, prs.slide_width, prs.slide_height)
    s.notes_slide.notes_text_frame.text = notes
    return s

def base(notes):
    s = prs.slides.add_slide(blank)
    s.background.fill.solid(); s.background.fill.fore_color.rgb = BG
    s.notes_slide.notes_text_frame.text = notes
    return s

def text(s, x, y, w, h, t, size=18, color=WHITE, bold=False, font=SANS, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
    tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)); tf = tb.text_frame
    tf.word_wrap = True; tf.vertical_anchor = anchor
    for m in ("margin_left","margin_right","margin_top","margin_bottom"): setattr(tf, m, Inches(0.04))
    lines = t if isinstance(t, list) else [t]
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph(); p.alignment = align
        r = p.add_run(); r.text = ln; f = r.font; f.size = Pt(size); f.bold = bold; f.color.rgb = color; f.name = font
    return tb

def box(s, x, y, w, h, fill=PANEL, line=TEAL, shape=MSO_SHAPE.ROUNDED_RECTANGLE):
    b = s.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    b.fill.solid(); b.fill.fore_color.rgb = fill
    if line is None: b.line.fill.background()
    else: b.line.color.rgb = line; b.line.width = Pt(1.5)
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE: b.adjustments[0] = 0.08
    b.shadow.inherit = False
    return b

# 1 cover
image_slide("01-hero-cover.jpg",
"""[0:00-0:15, ~40 mots] Bonjour. Un agent IA n'a pas de carte bancaire. Pourtant HTTP 402, « paiement requis », existe depuis 1997 et personne ne l'a jamais utilisé. Avec Kaspa et ses 10 blocs par seconde, payer chaque signal de marché à l'appel devient réaliste. Je vous présente SESAME-K : un agent de trading IA qui achète ses signaux en KAS et ancre chaque décision sur la blockchain.
[Geste : rien à cliquer. Terminal prêt avec le serveur lancé : ./run.sh site]""")
# 2 why
image_slide("02-why-kaspa-x402.jpg",
"""[0:15-0:40 (25 s), ~55 mots] Le principe : l'agent demande un signal, le serveur répond 402 « paie 0,25 KAS », l'agent paie sur Kaspa testnet-10 avec l'identifiant de la requête dans la transaction, puis réessaie. Le serveur vérifie on-chain et livre. Ici le protocole est aligné sur kaspa-x402, nous ne prétendons pas être le standard.
[Geste : dans le terminal, lancer  curl -i http://127.0.0.1:8402/signal/orderbook  -> montrer 402, 0,20 KAS, kaspatest:, request_id lié au payload.]""")
# 3 archi
image_slide("03-architecture-x402.jpg",
"""[0:40-0:52 (12 s), ~30 mots] Architecture : agent Google ADK et dix outils MCP, serveur x402, Kaspa testnet-10, couche renseignement. Gemini score le sentiment ; la fusion 0,50 / 0,35 / 0,15 reste déterministe. Tout est ancré.
[Geste : aucun, laisser le schéma parler. Basculer vers le navigateur à la fin.]""")
# 4 demo
image_slide("04-live-demo-killer-flow.jpg",
"""[0:52-2:20 (88 s), parler peu] Démo en direct sur /site/ (déjà ouvert, onglet Réseau). Je clique « Démo killer » : brief à 0,25 KAS, 402, paiement sur Kaspa, vérification, signal fusionné, ordre papier. Le déblocage prend 6 à 9 secondes : c'est l'indexeur REST public, pas le consensus ; nous avons un statut payment_pending avec réessai. Maintenant « Ancrer la racine » puis « Vérifier » : MATCH on-chain.
[à ~1:55, 15 s] Onglet Track record : le lot est VALID. Je lance la démo de falsification : une décision modifiée en mémoire donne TAMPERED, le journal reste intact. Kaspa prouve que l'agent n'a pas réécrit son histoire.
[Si ça rame ou si le réseau tombe : ./run.sh stage-replay, annoncer honnêtement REPLAY / MOCK.]""")
# 5 intel
image_slide("05-intel-layer-honesty.jpg",
"""[2:20-2:32 (12 s), ~30 mots] Honnêteté : paper trading, testnet seulement, backtest avec frais et glissement. Trouvaille : la règle KIP-9 rend 0,01 KAS impossible, nous l'avons mesuré ; d'où 0,2 à 0,3 KAS par appel.""")

# 6 proof (new)
s = base("""[2:32-2:47 (15 s), ~35 mots, rapide] Tout ceci est réel, pas simulé. Quatre transactions testnet-10 vérifiables : paiements x402 et ancrages SK1. Déblocage 6 à 9 s, frais environ 0,002 KAS, plus de 295 tests verts.
[Preuve de secours : txids dans pitch/txids-tn10.txt]""")
text(s, 0.6, 0.35, 12.1, 0.9, "Preuves réelles sur Kaspa testnet-10", 36, WHITE, True)
text(s, 0.6, 1.1, 12.1, 0.5, "28/11/2026 · explorer-tn10.kaspa.org/txs/<txid> · aucune valeur simulée", 15, TEAL)
rows = [("Paiement x402 · 0,25 KAS · /v1/brief", "cca4f68d…ed4b1364", "déblocage 6,1 s"),
        ("Ancrage SK1 + racine Merkle", "08ad45f1…c20ccfce", "MATCH on-chain"),
        ("Stage : paiement brief 0,25 KAS", "2d2d8286…21b1f5", "run complet 65 s"),
        ("Stage : ancrage SK1 (2e lot)", "10c9c302…459def7f", "VALID → TAMPERED")]
y = 1.8
for a, b, c in rows:
    box(s, 0.6, y, 7.5, 0.9, PANEL, TEAL)
    text(s, 0.8, y+0.06, 7.1, 0.4, a, 15, WHITE, True)
    text(s, 0.8, y+0.46, 3.6, 0.4, b, 15, TEAL, False, MONO)
    text(s, 4.5, y+0.46, 3.5, 0.4, c, 14, GREY)
    y += 1.05
stats = [("6–9 s", "déblocage du signal", "indexeur REST public"), ("~0,002 KAS", "frais par paiement", "mesuré"),
         ("0,2–0,3 KAS", "prix par appel", "plancher KIP-9 mesuré"), ("295+", "tests verts", "hors ligne")]
for i, (big, l1, l2) in enumerate(stats):
    cx = 8.5 + (i % 2) * 2.2; cy = 1.8 + (i // 2) * 1.55
    box(s, cx, cy, 2.05, 1.4, PANEL, BLUE)
    text(s, cx, cy+0.1, 2.05, 0.55, big, 18, BLUE, True, align=PP_ALIGN.CENTER)
    text(s, cx, cy+0.68, 2.05, 0.35, l1, 13, WHITE, False, align=PP_ALIGN.CENTER)
    text(s, cx, cy+0.98, 2.05, 0.35, l2, 11, GREY, False, align=PP_ALIGN.CENTER)
box(s, 8.5, 4.95, 4.25, 0.9, PANEL, None)
text(s, 8.6, 5.0, 2.0, 0.8, "Track record", 14, WHITE, True, anchor=MSO_ANCHOR.MIDDLE)
v = box(s, 10.35, 5.12, 1.0, 0.55, RGBColor(0x0f,0x3d,0x2e), TEAL); text(s, 10.35, 5.12, 1.0, 0.55, "VALID", 14, TEAL, True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
text(s, 11.35, 5.12, 0.3, 0.55, "→", 18, GREY, True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
box(s, 11.65, 5.12, 1.0, 0.55, RGBColor(0x45,0x14,0x14), RED); text(s, 11.62, 5.12, 1.06, 0.55, "TAMPERED", 10, RED, True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
text(s, 0.6, 6.15, 12.1, 0.9, ["Chaque ligne est un txid réel de pitch/txids-tn10.txt, ouvrable sur l'explorateur testnet-10.",
     "Testnet uniquement · paper trading · aucun fonds réel."], 13, GREY)

# 7 framework (new)
s = base("""[2:47-2:55 (8 s), ~20 mots] Et pour que chacun monétise une API : kaspa402, dix lignes, un décorateur @pay en KAS. Testé hors ligne en mock, pas encore en direct sur testnet.
[Ne pas lancer ./run.sh hello sur scène ; réservé aux questions.]""")
text(s, 0.6, 0.35, 12.1, 1.0, "Le framework kaspa402 : 10 lignes pour monétiser une API en KAS", 27, WHITE, True)
text(s, 0.6, 1.45, 12.1, 0.45, "Alignement kaspa-x402 · mode mock par défaut · testnet-10 en option", 15, TEAL)
box(s, 0.6, 2.0, 7.4, 3.9, RGBColor(0x0a,0x14,0x1e), TEAL)
code = ["from fastapi import FastAPI", "from kaspa402 import Paywall", "", "app = FastAPI()", "pay = Paywall(app)  # mock par défaut", "",
        "@app.get(\"/joke\")", "@pay(price_kas=0.2)", "async def joke():", "    return {\"joke\": \"A DAG walks into a bar...\"}"]
text(s, 0.85, 2.15, 7.0, 3.6, code, 16, WHITE, False, MONO)
text(s, 8.4, 2.0, 4.4, 0.4, "Ce que ça donne", 17, TEAL, True)
steps = ["1. GET /joke  →  402 + 0,2 KAS", "2. Client paie (Kaspa402Client)", "3. Retry avec preuve  →  200 + joke", "4. Rejeu / sous-paiement refusés"]
for i, t in enumerate(steps):
    box(s, 8.4, 2.5 + i*0.85, 4.4, 0.7, PANEL, BLUE); text(s, 8.55, 2.5 + i*0.85, 4.2, 0.7, t, 14, WHITE, False, anchor=MSO_ANCHOR.MIDDLE)
text(s, 8.4, 5.9, 4.4, 0.4, "./run.sh hello  (mock, ~10 s)", 14, TEAL, False, MONO)
text(s, 0.6, 6.3, 12.1, 0.9, ["Statut honnête : testé hors ligne (mock) ; le mode testnet du framework n'a pas encore tourné en direct.",
     "Les preuves on-chain de la slide précédente viennent de SESAME-K, pas de ce framework."], 13, GREY)

# 8 roadmap
image_slide("06-track-record-roadmap.jpg",
"""[2:55-3:00 (5 s), ~12 mots] Suite, au conditionnel : marketplace x402 et covenants Toccata. Merci, questions ?
[Si questions : plug-in SESAME, jeton L2, mainnet après audit = feuille de route.]
[Toccata et jeton L2 = feuille de route uniquement, rien de déployé.]""")

# reorder: slide 8 (roadmap) stays last; proof+framework at positions 6,7 already
prs.save(os.path.join(D, "SESAME-K-Pitch-v2.pptx")); print("saved")
