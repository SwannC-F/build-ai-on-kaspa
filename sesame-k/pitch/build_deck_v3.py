"""Builds pitch/SESAME-K-Pitch-v3.pptx (v3.1: 10 slides, 16:9) and pitch/SESAME-K-OnePager-v3.pptx (1 page A4).
Run: .venv/bin/python pitch/build_deck_v3.py   (native editable shapes + connectors, FR notes timed to 3:00)"""
import os
from lxml import etree
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.oxml.ns import qn
AMBER = RGBColor(0xff,0xc8,0x57)

D = os.path.dirname(os.path.abspath(__file__))
def C(h): return RGBColor(int(h[0:2],16), int(h[2:4],16), int(h[4:6],16))
BG, PANEL, PANEL2, TEAL, BLUE, RED, WHITE, GREY, GREEN_BG, RED_BG = (C(x) for x in
    ["070d14","101b27","0a141e","49EACB","4ab8ff","ff6b6b","f2f6fa","C9D1D9","0f3d2e","451414"])
SANS, MONO = "DejaVu Sans", "DejaVu Sans Mono"
FOOT = "Testnet-10 uniquement · non audité · paper trading"

def new_prs(w=13.333, h=7.5):
    p = Presentation(); p.slide_width = Inches(w); p.slide_height = Inches(h); return p

def base(prs, notes=None):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.background.fill.solid(); s.background.fill.fore_color.rgb = BG
    if notes: s.notes_slide.notes_text_frame.text = notes
    return s

def text(s, x, y, w, h, t, size=20, color=WHITE, bold=False, font=SANS, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, spacing=None):
    tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)); tf = tb.text_frame
    tf.word_wrap = True; tf.vertical_anchor = anchor
    for m in ("margin_left","margin_right","margin_top","margin_bottom"): setattr(tf, m, Inches(0.04))
    lines = t if isinstance(t, list) else [t]
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph(); p.alignment = align
        if spacing: p.line_spacing = spacing
        r = p.add_run(); r.text = ln; f = r.font; f.size = Pt(size); f.bold = bold; f.color.rgb = color; f.name = font
    return tb

def box(s, x, y, w, h, fill=PANEL, line=TEAL, shape=MSO_SHAPE.ROUNDED_RECTANGLE, lw=1.75):
    b = s.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    b.fill.solid(); b.fill.fore_color.rgb = fill
    if line is None: b.line.fill.background()
    else: b.line.color.rgb = line; b.line.width = Pt(lw)
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE: b.adjustments[0] = 0.1
    b.shadow.inherit = False
    return b

def node(s, x, y, w, h, lines, fill=PANEL, line=TEAL, sizes=(22, 20), colors=(WHITE, GREY), font=SANS):
    """Shape with its own editable text (1st line bold)."""
    b = box(s, x, y, w, h, fill, line)
    tf = b.text_frame; tf.word_wrap = True; tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    for m in ("margin_left","margin_right"): setattr(tf, m, Inches(0.08))
    for m in ("margin_top","margin_bottom"): setattr(tf, m, Inches(0.03))
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph(); p.alignment = PP_ALIGN.CENTER
        r = p.add_run(); r.text = ln; f = r.font; f.name = font
        f.size = Pt(sizes[0] if i == 0 else sizes[1]); f.bold = (i == 0); f.color.rgb = colors[0] if i == 0 else colors[1]
    return b

def _head(c, color, width, dash=False):
    c.line.color.rgb = color; c.line.width = Pt(width)
    ln = c.line._get_or_add_ln()
    te = etree.SubElement(ln, qn("a:tailEnd")); te.set("type", "triangle"); te.set("w", "med"); te.set("len", "med")
    if dash:
        pd = etree.Element(qn("a:prstDash")); pd.set("val", "dash"); ln.insert(1, pd)

def link(s, a, ai, b, bi, color=TEAL, width=3):
    """Connector glued to shapes a and b (sites: 0 top, 1 left, 2 bottom, 3 right) with arrow head."""
    c = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, 0, 0, 0, 0)
    c.begin_connect(a, ai); c.end_connect(b, bi); _head(c, color, width); return c

def line(s, x1, y1, x2, y2, color=TEAL, width=3, dash=False):
    c = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    _head(c, color, width, dash); return c

def rich(s, x, y, w, h, lines, size=22, color=WHITE, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.LEFT, font=SANS):
    """lines = list of lists of (text, bold, color|None) runs."""
    tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)); tf = tb.text_frame
    tf.word_wrap = True; tf.vertical_anchor = anchor
    for m in ("margin_left","margin_right","margin_top","margin_bottom"): setattr(tf, m, Inches(0.04))
    for i, runs in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph(); p.alignment = align
        for t, b, c in runs:
            r = p.add_run(); r.text = t; f = r.font; f.size = Pt(size); f.bold = b; f.color.rgb = c or color; f.name = font
    return tb

def title(s, t, sub=None):
    text(s, 0.6, 0.3, 12.1, 0.9, t, 38, WHITE, True, anchor=MSO_ANCHOR.MIDDLE)
    if sub: text(s, 0.6, 1.1, 12.1, 0.5, sub, 20, TEAL)

def foot(s, n):
    text(s, 0.6, 6.98, 10.5, 0.4, FOOT, 18, GREY)
    text(s, 11.3, 6.98, 1.45, 0.4, f"{n} / 10", 18, GREY, align=PP_ALIGN.RIGHT)

prs = new_prs()

# ---------------------------------------------------------------- 1 hook
s = base(prs, """[0:00-0:12 · 12 s · budget 30 mots] Un agent IA n'a pas de carte bancaire. HTTP 402, « paiement requis », existe depuis 1997 ; presque personne ne s'en sert à l'échelle de l'appel. Kaspa le rend réaliste.
[Geste : rien. Serveur déjà lancé (./run.sh site), navigateur sur /site/ en écran 2.]""")
pic = s.shapes.add_picture(os.path.join(D, "01-hero-cover.jpg"), Inches(8.9), 0, Inches(4.433), Inches(7.5))
pic.crop_left = 0.64; pic.crop_right = 0.0
text(s, 0.6, 0.55, 8.0, 0.5, "BUILD AI ON KASPA · FINANCE × IA", 20, TEAL, True)
text(s, 0.6, 1.9, 8.2, 3.0, ["Un agent IA", "n'a pas de", "carte bancaire."], 54, WHITE, True, spacing=1.0)
text(s, 0.6, 5.0, 8.2, 1.7, ["HTTP 402 « paiement requis »", "existe depuis 1997. Il manquait un", "réseau assez rapide et pas cher."], 26, GREY)
foot(s, 1)

# ---------------------------------------------------------------- 2 solution
s = base(prs, """[0:12-0:24 · 12 s · budget 28 mots] SESAME-K : un agent IA qui achète ses signaux en KAS, à l'appel, et ancre ses décisions (racine de Merkle) sur Kaspa. ADK agit, MCP outille.
[Geste : rien.]""")
text(s, 0.6, 0.55, 12.1, 1.3, "SESAME-K", 80, TEAL, True)
text(s, 0.6, 1.95, 12.1, 2.2, ["Un agent IA qui achète ses signaux", "en KAS, à l'appel, et ancre ses décisions", "(racine de Merkle) sur Kaspa."], 34, WHITE, True, spacing=1.0)
pills = [("KASPA", "payer, prouver", TEAL), ("GOOGLE ADK", "agir (Gemini)", BLUE), ("MCP", "outils (10)", TEAL)]
x = 0.6
for i, (a, b, col) in enumerate(pills):
    node(s, x, 4.3, 3.4, 1.3, [a, b], PANEL, col, (30, 22))
    if i < 2: text(s, x + 3.4, 4.4, 0.6, 1.1, "+", 40, GREY, True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    x += 4.0
text(s, 0.6, 5.85, 12.1, 0.9, "ex. : l'agent achète une alerte de grosse transaction à 0,2 KAS, puis décide", 22, GREY, align=PP_ALIGN.LEFT)
foot(s, 2)

# ---------------------------------------------------------------- 3 architecture
s = base(prs, """[0:24-0:40 · 16 s · budget 38 mots] En amont, l'humain et son coffre donnent un mandat. Un agent Google ADK appelle dix outils MCP, vers notre serveur x402, qui encaisse sur Kaspa testnet-10. En haut, le renseignement ; en bas, un second fournisseur.
[Geste : rien, laisser le schéma parler.]""")
title(s, "Un agent qui lit, paie et prouve")
W, G, X0 = 2.7, 0.55, 0.6
xs = [X0 + i * (W + G) for i in range(4)]
Y = 3.0; H = 1.6
n1 = node(s, xs[0], Y, W, H, ["Agent ADK", "Google Gemini"], PANEL, BLUE)
n2 = node(s, xs[1], Y, W, H, ["Outils MCP", "10 outils"], PANEL, TEAL)
n3 = node(s, xs[2], Y, W, H, ["Serveur x402", "SESAME-K"], PANEL, TEAL)
n4 = node(s, xs[3], Y, W, H, ["Kaspa", "testnet-10"], RGBColor(0x0b,0x2e,0x2a), TEAL)
for a, b in ((n1, n2), (n2, n3), (n3, n4)): link(s, a, 3, b, 1)
intel = node(s, xs[2] + W / 2 - 2.7, 1.45, 5.4, 1.0, ["Intel : RSS · CEX · chaîne"], PANEL2, GREY, (20, 20))
line(s, xs[2] + W / 2, 2.45, xs[2] + W / 2, Y, GREY, 3)
prov = node(s, xs[1], 5.35, xs[3] + W - xs[1], 1.1, ["2e fournisseur · API payante via kaspa402"], PANEL2, BLUE, (22, 20))
line(s, xs[1] + W / 2, Y + H, xs[1] + W / 2, 5.35, BLUE, 3)       # MCP -> fournisseur B : l'agent achète chez les deux
text(s, xs[1] + W / 2 + 0.15, 4.7, 3.6, 0.5, "achète chez les deux", 20, GREY, anchor=MSO_ANCHOR.MIDDLE)
line(s, xs[3] + W / 2, 5.35, xs[3] + W / 2, Y + H, TEAL, 3)       # le paiement de l'agent à B est réglé sur Kaspa
text(s, xs[3] + W / 2 - 2.65, 4.62, 2.5, 0.7, ["paiement de", "l'agent, en KAS"], 20, GREY, align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE)
hv = node(s, xs[0], 1.45, W, 1.0, ["Humain · Vault", "clé jamais vue par l'IA"], RGBColor(0x1b,0x16,0x35), RGBColor(0xa7,0x8b,0xfa), (20, 16))
link(s, hv, 2, n1, 0, RGBColor(0xa7,0x8b,0xfa), 3)
text(s, xs[0] + W / 2 + 0.15, 2.5, 2.4, 0.45, "mandat SKV1", 18, GREY, anchor=MSO_ANCHOR.MIDDLE)
foot(s, 3)

# ---------------------------------------------------------------- 4 x402 flow
s = base(prs, """[0:40-0:55 · 15 s · budget 36 mots] Le paiement, en quatre temps. L'agent demande ; le serveur répond 402 et le prix, 0,2 à 0,3 KAS. Transaction Kaspa signée ; vérification on-chain, six à neuf secondes. Signal livré, 200 OK. Frais : environ 0,002 KAS.
[Geste : rien. Variante native kaspa-x402 évoquée en questions seulement.]""")
title(s, "Le paiement x402 en 4 étapes")
steps = [("1", "402", "le serveur annonce le prix", "Serveur → Agent", ("0,2–0,3", "KAS"), TEAL),
         ("2", "Tx signée", "request_id dans le payload", "Agent → Kaspa", ("~0,002", "KAS de frais"), BLUE),
         ("3", "On-chain", "vérification, indexeur REST", "Serveur → Kaspa", ("6–9", "secondes"), TEAL),
         ("4", "Signal livré", "brief, rejeu refusé", "Serveur → Agent", ("200 OK", "signal reçu"), BLUE)]
W, G = 2.85, 0.24; x = 0.6; prev = None
for num, head_, sub, who, big, col in steps:
    b = node(s, x, 1.7, W, 2.2, [head_, sub], PANEL, col, (24, 20))
    text(s, x + 0.1, 1.75, 0.5, 0.45, num, 22, col, True)
    text(s, x + 0.55, 1.78, W - 0.65, 0.4, who, 18, GREY, align=PP_ALIGN.RIGHT)
    text(s, x, 3.95, W, 0.8, big[0], 44, col, True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    text(s, x, 4.75, W, 0.45, big[1], 20, WHITE, False, align=PP_ALIGN.CENTER)
    if prev is not None: link(s, prev, 3, b, 1, TEAL, 3)
    prev = b; x += W + G
box(s, 0.6, 5.55, 12.1, 1.15, PANEL2, TEAL)
rich(s, 0.8, 5.6, 11.7, 1.05, [[("Non certifié", True, AMBER), (" : aligné sur kaspa-x402,", False, None)],
                              [("PAYMENT-SIGNATURE natif réglé en live, rejeu refusé.", False, None)]], 22)
foot(s, 4)

# ---------------------------------------------------------------- 5 live demo
s = base(prs, """[0:55-1:40 · 45 s · budget ~38 mots, parler PEU] Démo en direct, sur le vrai testnet-10. Un : Réseau Kaspa, données lues en direct. Deux : j'achète un brief à 0,25 KAS ; je me tais, six à neuf secondes. Trois : j'ancre la racine, puis Track record.
[Gestes : /site/ onglet « Réseau Kaspa » -> « Démo killer » / acheter un brief (ouvrir le txid sur l'explorer si le temps le permet) -> « Ancrer la racine » -> « Vérifier ». COUPURE FIXE : si pas VALID à 1:30 (« en attente » ~30 s), annoncer honnêtement REPLAY et lancer ./run.sh stage-replay (bandeau REPLAY / MOCK), puis enchaîner sur la slide suivante.]""")
text(s, 0.6, 0.3, 12.1, 2.3, "DÉMO LIVE", 120, TEAL, True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
text(s, 0.6, 2.55, 12.1, 0.55, "Vrai testnet-10 · vraie transaction à l'écran", 24, GREY, align=PP_ALIGN.CENTER)
clicks = [("①", "Réseau Kaspa", "données WASM en direct"), ("②", "Acheter un brief", "0,25 KAS · 6–9 s · tx sur l'explorer"), ("③", "Track record", "ancrer · VALID · TAMPERED")]
W, G = 3.85, 0.3; x = 0.6
for num, a, b in clicks:
    node(s, x, 3.3, W, 1.9, [num + " " + a, b], PANEL, TEAL, (24, 20))
    x += W + G
box(s, 0.6, 5.45, 12.1, 1.35, PANEL2, AMBER)
rich(s, 0.8, 5.5, 11.7, 1.25, [[("Coupure : pas VALID à 1:30 → REPLAY", True, AMBER)],
                              [("REPLAY (pas du live) : ./run.sh stage-replay · bandeau orange", False, None)]], 24, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)
foot(s, 5)

# ---------------------------------------------------------------- 6 merkle
s = base(prs, """[1:40-2:00 · 20 s · budget 48 mots] Et la preuve. Chaque décision est hachée ; la racine de Merkle est ancrée dans une transaction Kaspa, préfixe SK1. On recalcule la racine depuis le journal et on la compare à la chaîne : VALID. Je modifie une décision : TAMPERED. Toute falsification est détectée.
[Geste : à l'écran, onglet Track record : VALID, puis « Démo de falsification » -> TAMPERED.]""")
title(s, "Toute falsification est détectée")
leaves = []
for i in range(4):
    leaves.append(node(s, 0.5, 1.45 + i * 0.95, 2.1, 0.85, [f"décision {i+1}", "SHA-256"], PANEL, BLUE, (20, 20)))
i1 = node(s, 3.1, 1.925, 1.2, 0.85, ["hash"], PANEL, BLUE, (22, 20))
i2 = node(s, 3.1, 3.825, 1.2, 0.85, ["hash"], PANEL, BLUE, (22, 20))
for a, b in ((leaves[0], i1), (leaves[1], i1), (leaves[2], i2), (leaves[3], i2)): link(s, a, 3, b, 1, BLUE, 2.25)
root = node(s, 4.8, 2.825, 1.7, 0.95, ["Racine", "Merkle"], PANEL, TEAL, (22, 20))
link(s, i1, 3, root, 1, TEAL, 2.5); link(s, i2, 3, root, 1, TEAL, 2.5)
sk1 = node(s, 7.0, 2.825, 2.4, 0.95, ["Tx Kaspa", "SK1 + racine"], RGBColor(0x0b,0x2e,0x2a), TEAL, (22, 20))
link(s, root, 3, sk1, 1, TEAL, 3)
ver = node(s, 6.6, 4.55, 3.3, 1.55, ["Vérification", "racine recalculée = racine on-chain ?"], PANEL, AMBER, (22, 20))
jr = node(s, 2.9, 4.95, 3.0, 0.85, ["journal local", "recalcule la racine"], PANEL2, BLUE, (20, 20))
link(s, sk1, 2, ver, 0, TEAL, 3)
text(s, 8.35, 3.85, 2.0, 0.65, ["racine lue", "on-chain"], 18, GREY, anchor=MSO_ANCHOR.MIDDLE)
link(s, jr, 3, ver, 1, BLUE, 3)
ok = node(s, 10.4, 3.85, 2.6, 0.9, ["VALID"], GREEN_BG, TEAL, (28, 20), (TEAL, TEAL))
ko = node(s, 10.4, 5.3, 2.6, 0.9, ["TAMPERED"], RED_BG, RED, (24, 20), (RED, RED))
link(s, ver, 3, ok, 1, TEAL, 3); link(s, ver, 3, ko, 1, RED, 3)
text(s, 10.4, 3.35, 2.6, 0.45, "oui : racines égales", 18, GREY, align=PP_ALIGN.CENTER)
text(s, 10.2, 6.2, 3.0, 0.7, ["une décision", "modifiée"], 20, RED, align=PP_ALIGN.CENTER)
foot(s, 6)

# ---------------------------------------------------------------- 7 mandat humain (Vault)
s = base(prs, """[2:00-2:15 · 15 s · budget 36 mots] L'humain garde la main : son coffre donne à l'agent un mandat de 2 KAS, ancré sur Kaspa. Un achat à 0,3, au-dessus du plafond de 0,25, est refusé. Coupe-circuit : l'agent s'arrête, le reste revient au coffre.
[Geste : rien. Chiffres du vrai run TN10 du 28/11 : pitch/txids-tn10.txt, bloc « Vault humain↔IA ». Honnêteté si question : la règle est appliquée par le logiciel de l'agent et prouvable on-chain, pas imposée par la chaîne ; covenants Toccata = feuille de route.]""")
title(s, "Mandat humain sur Kaspa")
text(s, 0.6, 1.0, 12.1, 0.4, "Vrai run testnet-10 du 28/11 : 2 KAS accordés, preuves dans txids-tn10", 18, TEAL)
VIO = RGBColor(0xa7,0x8b,0xfa)
cof = node(s, 0.6, 1.45, 3.4, 1.5, ["Humain · coffre", "clé jamais vue par l'IA"], RGBColor(0x1b,0x16,0x35), VIO, (22, 18))
man = node(s, 4.7, 1.45, 3.5, 1.5, ["Mandat SKV1", "2 KAS max · ancré L1"], RGBColor(0x0b,0x2e,0x2a), TEAL, (22, 18))
ia = node(s, 8.9, 1.45, 3.8, 1.5, ["Agent IA", "vérifie avant chaque achat"], PANEL, BLUE, (22, 18))
link(s, cof, 3, man, 1, VIO, 3); link(s, man, 3, ia, 1, TEAL, 3)
okn = node(s, 4.7, 3.55, 3.5, 1.4, ["2 achats de 0,2 KAS", "0,4 KAS utilisés"], GREEN_BG, TEAL, (20, 16))
ref = node(s, 8.9, 3.55, 3.8, 1.4, ["Refus : hors mandat", "0,3 KAS > plafond 0,25"], RED_BG, RED, (22, 18), (RED, GREY))
link(s, man, 2, okn, 0, TEAL, 3); link(s, ia, 2, ref, 0, RED, 3)
kill = node(s, 0.6, 5.4, 3.4, 1.35, ["Coupe-circuit SKV0", "l'humain révoque : stop"], RED_BG, RED, (20, 18), (RED, GREY))
swp = node(s, 4.7, 5.4, 3.5, 1.35, ["Sweep SKV2", "1,6 KAS rendus au coffre"], GREEN_BG, TEAL, (22, 18))
bdg = node(s, 8.9, 5.4, 3.8, 1.35, ["MANDAT VÉRIFIÉ", "= empreinte lue sur Kaspa"], GREEN_BG, TEAL, (24, 18), (TEAL, GREY))
link(s, cof, 2, kill, 0, RED, 3); link(s, kill, 3, swp, 1, TEAL, 3); link(s, swp, 3, bdg, 1, TEAL, 3)
foot(s, 7)

# ---------------------------------------------------------------- 8 pourquoi Kaspa
s = base(prs, """[2:15-2:32 · 17 s · budget 40 mots] Pourquoi Kaspa convient. Dix blocs par seconde. Frais mesurés : environ deux millièmes de KAS par appel, un centième du prix du signal. Et la règle KIP-9 rejette 0,01 et 0,05 KAS, plancher environ 0,15 ; d'où nos prix, 0,2 ou 0,25.
[Geste : rien. Sub-cent via covenants Toccata = au conditionnel, uniquement en feuille de route.]""")
title(s, "Pourquoi Kaspa convient")
tiles = [("~0,002 KAS", "frais mesurés par paiement sur testnet-10", TEAL),
         ("≥ 0,15 KAS", "plancher KIP-9 mesuré : 0,01 et 0,05 KAS rejetés, d'où nos prix 0,2–0,3", BLUE),
         ("10 blocs/s", "protocole Kaspa (spécification, non mesuré ici)", TEAL)]
W, H = 3.9, 2.9
for i, (big, lab, col) in enumerate(tiles):
    x = 0.6 + i * (W + 0.2); y = 1.5
    box(s, x, y, W, H, PANEL, col)
    text(s, x + 0.1, y + 0.15, W - 0.2, 1.0, big, 38, col, True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    text(s, x + 0.2, y + 1.3, W - 0.4, 1.5, lab, 20, WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.TOP)
box(s, 0.6, 4.65, 12.1, 1.2, PANEL2, TEAL)
rich(s, 0.8, 4.7, 11.7, 1.1, [[("Paiement à l'appel : frais ≈ 0,002 KAS", True, TEAL)], [("pour un signal à 0,2 KAS, soit environ 1 % du prix", False, None)]], 24, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)
text(s, 0.6, 6.15, 12.1, 0.5, "Déblocage 6–9 s : lag indexeur REST, pas le consensus", 20, GREY, align=PP_ALIGN.CENTER)
foot(s, 8)

# ---------------------------------------------------------------- 9 kaspa402 + economy
s = base(prs, """[2:32-2:48 · 16 s · budget 38 mots] Pour que tout le monde vende : kaspa402, huit lignes, une API payante en KAS. Notre agent a aussi acheté chez un second fournisseur, 0,2 KAS. Et notre jeton SKC est déployé sur Igra Galleon testnet, source vérifiée.
[Geste : rien. Ne pas lancer ./run.sh hello sur scène. Snippet vérifié à la main le 28/11 (mock, 402 renvoyé) avec return {"alerts": []}.]""")
title(s, "kaspa402 : une API payante en 8 lignes")
box(s, 0.6, 1.45, 5.6, 4.1, PANEL2, TEAL)
code = ["from fastapi import FastAPI", "from kaspa402 import Paywall", "app = FastAPI()", "pay = Paywall(app)",
        "@app.get(\"/whales\")", "@pay(price_kas=0.2)", "async def whales():", "    return {\"alerts\": []}"]
text(s, 0.75, 1.55, 5.35, 3.9, code, 20, WHITE, False, MONO, anchor=MSO_ANCHOR.MIDDLE)
ag = node(s, 6.5, 2.55, 1.6, 1.4, ["Agent", "ADK"], PANEL, BLUE, (22, 20))
pa = node(s, 9.95, 1.45, 3.0, 1.4, ["Fournisseur A", "brief SESAME-K"], PANEL, TEAL, (22, 20))
pb = node(s, 9.95, 3.7, 3.0, 1.7, ["Fournisseur B", "alertes de grosses transactions"], PANEL, BLUE, (22, 20))
link(s, ag, 3, pa, 1, TEAL, 3); link(s, ag, 3, pb, 1, BLUE, 3)
text(s, 8.0, 1.9, 2.1, 0.45, "→ 0,25 KAS", 20, TEAL, True)
text(s, 8.0, 4.3, 2.1, 0.45, "→ 0,2 KAS", 20, BLUE, True)
text(s, 6.25, 4.1, 1.9, 0.8, ["achats réels,", "testnet-10"], 20, GREY, align=PP_ALIGN.CENTER)
box(s, 0.6, 5.75, 12.1, 0.95, PANEL2, TEAL)
rich(s, 0.8, 5.78, 11.7, 0.9, [[("Jeton SKC · déployé (Galleon testnet)", True, TEAL), ("  contrat 0xA5cD…2377", False, None)], [("source vérifiée sur l'explorateur Igra · ancré sur Kaspa L1 · testnet, non audité", False, GREY)]], 20)
foot(s, 9)

# ---------------------------------------------------------------- 10 proofs + roadmap
s = base(prs, """[2:48-3:00 · 12 s · budget 28 mots] Un agent qui paie et prouve, sur Kaspa, sous mandat humain. Quatorze transactions vérifiées, des centaines de tests. Testnet, non audité, tout est vérifiable : scannez.
[Geste : laisser la slide affichée pour les questions ; le QR ouvre la tx d'ancrage SK1 sur l'explorer testnet-10. Preuves de secours : pitch/txids-tn10.txt, pitch/PROOFS.md. Avant la scène : ouvrir ce lien dans un navigateur.]""")
text(s, 0.6, 0.35, 8.0, 0.6, "Tout est vérifiable", 28, TEAL, True)
text(s, 0.6, 0.95, 8.0, 2.5, "Un agent qui paie et prouve, sur Kaspa.", 48, WHITE, True, spacing=1.0)
text(s, 0.6, 3.5, 8.0, 1.0, "Rien à croire : tout est vérifiable on-chain.", 26, GREY)
s.shapes.add_picture(os.path.join(D, "qr-anchor-tn10.png"), Inches(9.05), Inches(0.4), Inches(3.7), Inches(3.7))
text(s, 8.7, 4.15, 4.4, 0.6, "Scannez : tx d'ancrage SK1", 20, WHITE, True, align=PP_ALIGN.CENTER)
cnt = [("14", "tx L1 testnet-10 vérifiées", TEAL), ("448", "tests passent", BLUE), ("0 ¢", "d'argent réel", TEAL)]
W = 3.9; x = 0.6
for big, lab, col in cnt:
    box(s, x, 4.85, W, 1.4, PANEL, col)
    text(s, x, 4.88, W, 0.8, big, 44, col, True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    text(s, x, 5.68, W, 0.45, lab, 20, WHITE, align=PP_ALIGN.CENTER)
    x += W + 0.2
text(s, 0.6, 6.4, 12.1, 0.5, "Suite (conditionnel) : pont SESAME · covenants Toccata · mainnet après audit", 20, GREY)
foot(s, 10)

prs.save(os.path.join(D, "SESAME-K-Pitch-v3.pptx"))

# ================================================================ ONE-PAGER (A4 landscape)
op = new_prs(11.693, 8.268)
s = base(op)
text(s, 0.4, 0.25, 8.0, 0.8, "SESAME-K", 40, TEAL, True)
text(s, 0.4, 0.95, 11.0, 0.45, "Un agent IA qui achète ses signaux en KAS et ancre ses décisions (racine de Merkle) sur Kaspa", 14, WHITE, True)
text(s, 8.0, 0.35, 3.3, 0.6, "Build AI on Kaspa · Finance × IA", 12, GREY, align=PP_ALIGN.RIGHT)
# problem / solution
box(s, 0.4, 1.55, 5.5, 1.55, PANEL, RED); text(s, 0.55, 1.6, 5.2, 0.35, "PROBLÈME", 13, RED, True)
text(s, 0.55, 1.95, 5.2, 1.1, "Un agent IA n'a pas de carte bancaire. HTTP 402 existe depuis 1997 ; il manquait un réseau assez rapide et pas cher pour payer chaque signal à l'appel.", 13, WHITE)
box(s, 6.0, 1.55, 5.3, 1.55, PANEL, TEAL); text(s, 6.15, 1.6, 5.0, 0.35, "SOLUTION", 13, TEAL, True)
text(s, 6.15, 1.95, 5.0, 1.1, "x402 sur Kaspa : le serveur répond 402, l'agent paie 0,2–0,3 KAS (frais ~0,002), le signal est livré. Décisions ancrées par racine de Merkle (SK1).", 14, WHITE)
# proofs
cnt = [("14", "tx L1 testnet-10 vérifiées", TEAL), ("448", "tests", BLUE), ("6–9 s", "déblocage", TEAL), ("0 ¢", "argent réel", BLUE)]
x = 0.4
for big, lab, col in cnt:
    box(s, x, 3.3, 2.65, 1.3, PANEL, col)
    text(s, x, 3.33, 2.65, 0.75, big, 34, col, True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    text(s, x, 4.05, 2.65, 0.4, lab, 13, WHITE, align=PP_ALIGN.CENTER)
    x += 2.75
# mini diagram
text(s, 0.4, 4.8, 6, 0.35, "ARCHITECTURE", 13, TEAL, True)
names = [("Agent ADK", "Gemini", BLUE), ("Outils MCP", "10", TEAL), ("Serveur x402", "SESAME-K", TEAL), ("Kaspa", "testnet-10", TEAL)]
x = 0.4; prev = None
for a, b, col in names:
    n = node(op.slides[0], x, 5.2, 2.3, 0.95, [a, b], PANEL, col, (15, 13)); 
    if prev is not None: link(op.slides[0], prev, 3, n, 1, TEAL, 2.25)
    prev = n; x += 2.3 + 0.55
text(s, 0.4, 6.25, 11.0, 0.4, "+ intel (RSS, CEX, chaîne) · + 2e fournisseur via kaspa402 · ancrage SK1 · native kaspa-x402 réglé en live · Humain/Vault : mandat SKV1, coupe-circuit SKV0", 12, GREY)
# merkle + links
text(s, 0.4, 6.7, 11.0, 0.35, "Décisions → SHA-256 → racine Merkle → tx SK1 → relue on-chain : VALID / falsifiée : TAMPERED", 13, WHITE, True)
text(s, 0.4, 7.1, 11.0, 0.6, ["Liens : explorer-tn10.kaspa.org/txs/08ad45f1e516ceb42999e8ce12f9e2cfb912c5c6387a788d84f1e05fc20ccfce (ancrage SK1)", "Code : build-ai-on-kaspa, dossier sesame-k · preuves : pitch/PROOFS.md (14/14 vérifiées) · équipe SESAME-K"], 10, GREY, False, MONO)
text(s, 0.4, 7.7, 11.0, 0.5, ["Non certifié : aligné sur kaspa-x402 · testnet-10 uniquement · non audité · paper trading", "Jeton SKC déployé (Igra Galleon testnet, 0xA5cD…2377) · mandat humain Vault vérifié · Toccata sub-cent conditionnel"], 12, GREY)
op.save(os.path.join(D, "SESAME-K-OnePager-v3.pptx"))
print("saved")
