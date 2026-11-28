#!/usr/bin/python3
"""SESAME-K animated explainer (cartoon, 22.5 s: ... human mandate scene 10-13 s ..., generated frame by frame with pycairo).

Run (system python3, needs pycairo + Pillow + gst-launch-1.0):
    TMPDIR=sesame-k/.tmp python3 pitch/make_explainer.py            # full build
    python3 pitch/make_explainer.py --stills 1.8,5.6,...  out_dir    # debug stills only
Outputs in pitch/: SESAME-K-explainer-20s.webm, SESAME-K-explainer.gif, explainer-storyboard.png
Frames are written to sesame-k/.tmp/frames and deleted at the end. No ffmpeg: GStreamer encodes.
Everything is stateless (frame = f(t)), so frames render in parallel and nothing is kept in RAM.
"""
import math, os, sys, io, shutil, subprocess
import cairo
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TMP = os.path.join(ROOT, ".tmp")
FRAMES = os.path.join(TMP, "frames")
W, H, FPS, DUR = 1920, 1080, 30, 22.5
SH = 3.0          # the human-mandate scene (10.0-13.0 s) is inserted before the Merkle scene: later scenes run at t - SH
NF = int(round(DUR * FPS))
SANS = "DejaVu Sans"; MONO = "DejaVu Sans Mono"

def hx(s, a=None):
    s = s.lstrip("#"); r = tuple(int(s[i:i+2], 16) / 255 for i in (0, 2, 4))
    return r
BG, BG2 = hx("080C12"), hx("0B1220")
TEAL, BLUE, WHITE, GREY = hx("49EACB"), hx("4DA8FF"), hx("F2F6FA"), hx("C9D1D9")
RED, AMBER, GREEN, PANEL = hx("FF6B6B"), hx("FFC857"), hx("3DDC97"), hx("101B27")
PURPLE, DARK = hx("B07CFF"), hx("0A1624")

# ---------------------------------------------------------------- easing
def cl(u): return 0.0 if u < 0 else 1.0 if u > 1 else u
def prog(t, a, b): return cl((t - a) / (b - a))
def eio(u): u = cl(u); return 4*u**3 if u < .5 else 1 - (-2*u + 2)**3 / 2
def eout(u): u = cl(u); return 1 - (1 - u)**3
def oback(u, s=1.8):
    u = cl(u); return 1 + (s + 1) * (u - 1)**3 + s * (u - 1)**2
def lerp(a, b, u): return a + (b - a) * u
def hh(i, k=0):
    x = (i * 374761393 + k * 668265263 + 12345) & 0xffffffff
    x = ((x ^ (x >> 13)) * 1274126177) & 0xffffffff
    x ^= x >> 16
    return x / 4294967296.0
def pop(t, t0, d=.45): return oback(prog(t, t0, t0 + d))
def fadewin(t, a, b, f=.25): return prog(t, a, a + f) * (1 - prog(t, b - f, b))

# ---------------------------------------------------------------- drawing helpers
def rr(c, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    c.new_sub_path()
    c.arc(x + w - r, y + r, r, -math.pi/2, 0); c.arc(x + w - r, y + h - r, r, 0, math.pi/2)
    c.arc(x + r, y + h - r, r, math.pi/2, math.pi); c.arc(x + r, y + r, r, math.pi, 1.5*math.pi)
    c.close_path()

def glow(c, x, y, r, col, a=.5, sy=1.0):
    c.save(); c.translate(x, y); c.scale(1, sy)
    g = cairo.RadialGradient(0, 0, 0, 0, 0, r)
    g.add_color_stop_rgba(0, *col, a); g.add_color_stop_rgba(.4, *col, a * .35); g.add_color_stop_rgba(1, *col, 0)
    c.set_source(g); c.arc(0, 0, r, 0, 2*math.pi); c.fill(); c.restore()

def vgrad(y0, y1, c0, c1, a0=1, a1=1):
    g = cairo.LinearGradient(0, y0, 0, y1)
    g.add_color_stop_rgba(0, *c0, a0); g.add_color_stop_rgba(1, *c1, a1); return g

def card(c, x, y, w, h, r=28, fill=PANEL, border=TEAL, ba=.7, gl=True, fa=.96, lw=3):
    if gl:
        for k in range(4, 0, -1):
            rr(c, x - k*6, y - k*6, w + k*12, h + k*12, r + k*6)
            c.set_source_rgba(*border, .045); c.fill()
    rr(c, x, y, w, h, r); c.set_source(vgrad(y, y + h, fill, BG2, fa, fa)); c.fill_preserve()
    c.set_source_rgba(*border, ba); c.set_line_width(lw); c.stroke()

def txt(c, s, x, y, size, col=WHITE, a=1, align="c", mono=False, maxw=None, bold=True):
    c.select_font_face(MONO if mono else SANS, cairo.FONT_SLANT_NORMAL,
                       cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    c.set_font_size(size); e = c.text_extents(s)
    if maxw and e.x_advance > maxw:
        size *= maxw / e.x_advance; c.set_font_size(size); e = c.text_extents(s)
    x0 = x - e.x_advance / 2 if align == "c" else (x - e.x_advance if align == "r" else x)
    c.move_to(x0, y + size * .35); c.set_source_rgba(*col, a); c.show_text(s)
    return e.x_advance

def twidth(c, s, size, mono=False):
    c.select_font_face(MONO if mono else SANS, 0, cairo.FONT_WEIGHT_BOLD); c.set_font_size(size)
    return c.text_extents(s).x_advance

def pill(c, s, x, y, size, col=TEAL, a=1, fill=None, pad=34, mono=False):
    w = twidth(c, s, size, mono) + pad * 2; h = size * 1.75
    rr(c, x - w/2, y - h/2, w, h, h/2); c.set_source_rgba(*(fill or DARK), .92 * a); c.fill_preserve()
    c.set_source_rgba(*col, .85 * a); c.set_line_width(3); c.stroke()
    txt(c, s, x, y, size, col, a, mono=mono); return w

def shadow_text(c, s, x, y, size, col=WHITE, a=1, **kw):
    txt(c, s, x + 3, y + 5, size, (0, 0, 0), a * .5, **kw); return txt(c, s, x, y, size, col, a, **kw)

class alpha_group:
    def __init__(s, c, a): s.c, s.a = c, a
    def __enter__(s): s.c.push_group(); return s
    def __exit__(s, *e): s.c.pop_group_to_source(); s.c.paint_with_alpha(s.a)

def check(c, x, y, s, col, a=1, p=1, lw=14):
    c.save(); c.translate(x, y); c.scale(s, s)
    pts = [(-34, 2), (-10, 28), (36, -26)]
    c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_join(cairo.LINE_JOIN_ROUND)
    c.set_source_rgba(*col, a); c.set_line_width(lw)
    c.move_to(*pts[0])
    if p < .4: u = p / .4; c.line_to(lerp(pts[0][0], pts[1][0], u), lerp(pts[0][1], pts[1][1], u))
    else:
        c.line_to(*pts[1]); u = (p - .4) / .6; c.line_to(lerp(pts[1][0], pts[2][0], u), lerp(pts[1][1], pts[2][1], u))
    c.stroke(); c.restore()

def cross(c, x, y, s, col, a=1, p=1, lw=16):
    c.save(); c.translate(x, y); c.scale(s, s); c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_source_rgba(*col, a); c.set_line_width(lw)
    u = cl(p * 2); c.move_to(-30, -30); c.line_to(lerp(-30, 30, u), lerp(-30, 30, u)); c.stroke()
    if p > .5:
        u = (p - .5) * 2; c.move_to(30, -30); c.line_to(lerp(30, -30, u), lerp(-30, 30, u)); c.stroke()
    c.restore()

def sparkle(c, x, y, r, col, a):
    c.save(); c.translate(x, y); c.set_source_rgba(*col, a)
    c.move_to(0, -r)
    for k in range(4):
        ang = k * math.pi / 2
        c.curve_to(0, 0, 0, 0, 0, 0)
    c.new_path()
    for k in range(4):
        a0 = k * math.pi / 2
        c.line_to(math.sin(a0) * r, -math.cos(a0) * r)
        c.line_to(math.sin(a0 + math.pi/4) * r * .28, -math.cos(a0 + math.pi/4) * r * .28)
    c.close_path(); c.fill(); c.restore()

def burst(c, x, y, t, t0, n=14, rad=150, col=TEAL, dur=.9, size=7):
    u = (t - t0) / dur
    if u < 0 or u > 1: return
    for k in range(n):
        ang = 2*math.pi*k/n + hh(k, 5) * .6; d = rad * (.55 + .45 * hh(k, 6)) * eout(u)
        c.set_source_rgba(*col, (1 - u) * .9)
        c.arc(x + math.cos(ang) * d, y + math.sin(ang) * d, size * (1 - u) + 1, 0, 2*math.pi); c.fill()

# ---------------------------------------------------------------- characters
def robot(c, t, cx, cy, s, mood, look=1.0, hop=0.0, wave=0.0):
    """mood: 'sad' | 'neutral' | 'happy' | 'shock'"""
    c.save(); c.translate(cx, cy + math.sin(t * 2.4) * 7 - hop); c.scale(s, s)
    glow(c, 0, 262, 150, TEAL, .32 + .08 * math.sin(t * 5), .28)
    # arms (behind)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    for sd in (-1, 1):
        sw = math.sin(t * 9 + sd) * (28 if mood == "happy" else 0) * (1 if sd > 0 or wave else .6)
        if mood == "happy": ex, ey = sd * 150, 40 + sw
        elif mood == "sad": ex, ey = sd * 108, 205
        elif mood == "shock": ex, ey = sd * 150, 70 + math.sin(t * 25) * 6
        else: ex, ey = sd * 128, 175 + math.sin(t * 3 + sd) * 6
        c.set_source_rgb(*hx("9FB3C8")); c.set_line_width(24)
        c.move_to(sd * 82, 135); c.line_to(ex, ey); c.stroke()
        c.set_source_rgb(*hx("DCE7F3")); c.arc(ex, ey, 20, 0, 2*math.pi); c.fill()
    # antenna
    c.set_source_rgb(*hx("8FA3B8")); c.set_line_width(8); c.move_to(0, -88); c.line_to(0, -128); c.stroke()
    pulse = .55 + .45 * math.sin(t * 6)
    glow(c, 0, -142, 46, TEAL if mood != "shock" else RED, .5 * pulse + .2)
    c.set_source_rgb(*(TEAL if mood != "shock" else RED)); c.arc(0, -142, 14, 0, 2*math.pi); c.fill()
    # body
    rr(c, -82, 96, 164, 128, 46); c.set_source(vgrad(96, 224, hx("DCE7F3"), hx("9FB3C8"))); c.fill()
    glow(c, 0, 160, 34, TEAL, .6); c.set_source_rgb(*TEAL); c.arc(0, 160, 12, 0, 2*math.pi); c.fill()
    # head
    for k in (-1, 1):
        rr(c, k * 128 - 12, -30, 24, 62, 12); c.set_source_rgb(*TEAL); c.fill()
    rr(c, -122, -92, 244, 188, 66); c.set_source(vgrad(-92, 96, hx("F0F6FC"), hx("B7C9DD"))); c.fill()
    rr(c, -100, -58, 200, 118, 46); c.set_source_rgb(*DARK); c.fill_preserve()
    c.set_source_rgba(*TEAL, .35); c.set_line_width(3); c.stroke()
    # eyes
    ph = t % 2.7; bl = 1 - .92 * max(0, 1 - abs(ph - .08) / .08)
    lx = look * 7
    for sd in (-1, 1):
        ex, ey = sd * 44 + lx, -6
        if mood == "happy":
            c.set_source_rgb(*TEAL); c.set_line_width(11); c.arc(ex, ey + 12, 22, math.pi * 1.1, math.pi * 1.9); c.stroke()
        else:
            ry = 27 * bl * (1.12 if mood == "shock" else 1)
            glow(c, ex, ey, 44, TEAL, .35)
            c.save(); c.translate(ex, ey); c.scale(1, max(.05, ry / 22)); c.set_source_rgb(*TEAL)
            c.arc(0, 0, 21 if mood != "shock" else 15, 0, 2*math.pi); c.fill(); c.restore()
            if mood == "sad":      # drooping lids
                c.set_source_rgb(*DARK); c.move_to(ex - sd * 30, ey - 34); c.line_to(ex + sd * 30, ey - 34)
                c.line_to(ex + sd * 30, ey - 8); c.close_path(); c.fill()
    if mood == "sad":
        tp = (t * .9) % 1; c.set_source_rgba(*BLUE, .9 * (1 - tp))
        c.arc(-44 + lx - 6, 18 + tp * 40, 6, 0, 2*math.pi); c.fill()
    # mouth
    c.set_source_rgb(*TEAL); c.set_line_width(8); c.set_line_cap(cairo.LINE_CAP_ROUND)
    if mood == "happy": c.arc(lx, 14, 22, .15 * math.pi, .85 * math.pi); c.stroke()
    elif mood == "sad": c.arc(lx, 52, 20, 1.15 * math.pi, 1.85 * math.pi); c.stroke()
    elif mood == "shock": c.arc(lx, 38, 9, 0, 2*math.pi); c.stroke()
    else: c.move_to(lx - 14, 36); c.line_to(lx + 14, 36); c.stroke()
    if mood == "happy":
        for sd in (-1, 1): glow(c, sd * 76, 30, 22, hx("FF8FA3"), .55)
    c.restore()

def server(c, t, cx, cy, led=TEAL, boost=0.0):
    x, y = cx - 130, cy - 190
    glow(c, cx, cy, 300, BLUE, .12 + .1 * boost)
    for i in range(3):
        yy = y + i * 128
        card(c, x, yy, 260, 118, 26, hx("14243A"), BLUE, .75, gl=(i == 1))
        for k in range(3):
            c.set_source_rgba(*WHITE, .16); rr(c, x + 30, yy + 28 + k * 24, 120, 8, 4); c.fill()
        on = (math.sin(t * 7 + i * 2) > -.2) or boost > .5
        col = led if on else hx("33465C")
        glow(c, x + 214, yy + 59, 26, col, .6 if on else 0)
        c.set_source_rgb(*col); c.arc(x + 214, yy + 59, 10, 0, 2*math.pi); c.fill()
    return

def gremlin(c, t, cx, cy, s=1.0, poke=0.0, laugh=0.0):
    c.save(); c.translate(cx, cy); c.scale(s, s)
    c.set_source_rgb(*PURPLE)
    for sd in (-1, 1):   # horns + ears
        c.move_to(sd * 34, -58); c.line_to(sd * 52, -108); c.line_to(sd * 8, -66); c.close_path(); c.fill()
        c.move_to(sd * 58, -10); c.line_to(sd * 104, -34 + laugh * 4); c.line_to(sd * 62, 22); c.close_path(); c.fill()
    c.arc(0, 0, 62, 0, 2*math.pi); c.fill()
    c.save(); c.translate(0, 74); c.scale(1, 1.1); c.arc(0, 0, 38, 0, 2*math.pi); c.fill(); c.restore()
    for sd in (-1, 1):
        c.arc(sd * 24, -8, 14, 0, 2*math.pi); c.set_source_rgb(*AMBER); c.fill()
        c.set_source_rgb(*DARK); c.arc(sd * 24 + 3, -6, 6, 0, 2*math.pi); c.fill(); c.set_source_rgb(*PURPLE)
    c.set_source_rgb(*DARK); c.arc(0, 26, 30, .05 * math.pi, .95 * math.pi); c.close_path(); c.fill()
    c.set_source_rgb(*WHITE)
    for k in (-14, 14): c.move_to(k - 6, 30); c.line_to(k + 6, 30); c.line_to(k, 44); c.close_path(); c.fill()
    # pencil arm
    c.set_source_rgb(*PURPLE); c.set_line_width(18); c.set_line_cap(cairo.LINE_CAP_ROUND)
    ax, ay = -52, 70; tx, ty = -62 - poke * 22, -58 - poke * 40 + math.sin(t * 30) * 3 * poke
    c.move_to(30, 70); c.line_to(ax, ay); c.line_to(tx, ty + 20); c.stroke()
    c.set_source_rgb(*AMBER); c.set_line_width(10); c.move_to(tx, ty + 14); c.line_to(tx - 4, ty - 36); c.stroke()
    c.set_source_rgb(*WHITE); c.arc(tx - 4, ty - 40, 6, 0, 2*math.pi); c.fill()
    c.restore()

def padlock(c, x, y, s, col, a=1, shake=0.0, t=0, broken=0.0):
    c.save(); c.translate(x + math.sin(t * 60) * shake * 6, y); c.scale(s, s)
    glow(c, 0, 0, 90, col, .45 * a)
    c.set_source_rgba(*col, a); c.set_line_width(14); c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.arc(0, -20 - broken * 8, 26, math.pi, 2*math.pi); c.stroke()
    c.move_to(-26, -20); c.line_to(-26, -4); c.stroke()
    if not broken: c.move_to(26, -20); c.line_to(26, -4); c.stroke()
    rr(c, -42, -8, 84, 64, 14); c.set_source_rgba(*col, a); c.fill()
    c.set_source_rgba(*DARK, a); c.arc(0, 16, 9, 0, 2*math.pi); c.fill(); rr(c, -4, 18, 8, 22, 3); c.fill()
    c.restore()

def shield(c, x, y, s, col, a=1, shake=0.0, t=0, mark="check", p=1.0):
    c.save(); c.translate(x + math.sin(t * 55) * shake * 7, y); c.scale(s, s)
    glow(c, 0, 0, 170, col, .45 * a)
    c.move_to(0, -100); c.curve_to(34, -78, 66, -74, 88, -78); c.line_to(88, -10)
    c.curve_to(88, 50, 44, 84, 0, 104); c.curve_to(-44, 84, -88, 50, -88, -10); c.line_to(-88, -78)
    c.curve_to(-66, -74, -34, -78, 0, -100); c.close_path()
    c.set_source(vgrad(-100, 104, col, tuple(v * .45 for v in col), .92 * a, .92 * a)); c.fill_preserve()
    c.set_source_rgba(*WHITE, .8 * a); c.set_line_width(6); c.stroke()
    if mark == "check": check(c, 0, 0, 1.45, WHITE, a, p, 15)
    else: cross(c, 0, -4, 1.4, WHITE, a, p, 15)
    c.restore()

def coin(c, x, y, r, spin, a=1):
    glow(c, x, y, r * 3, TEAL, .5 * a)
    k = max(.18, abs(math.cos(spin)))
    c.save(); c.translate(x, y); c.scale(k, 1)
    g = cairo.RadialGradient(-r * .3, -r * .3, 2, 0, 0, r)
    g.add_color_stop_rgba(0, 0.8, 1, .95, a); g.add_color_stop_rgba(.5, *TEAL, a); g.add_color_stop_rgba(1, .1, .55, .5, a)
    c.set_source(g); c.arc(0, 0, r, 0, 2*math.pi); c.fill_preserve()
    c.set_source_rgba(1, 1, 1, .85 * a); c.set_line_width(5); c.stroke()
    c.set_source_rgba(.03, .25, .22, .9 * a); c.set_line_width(3); c.arc(0, 0, r * .72, 0, 2*math.pi); c.stroke()
    c.restore()
    if k > .55: txt(c, "K", x, y, r * 1.15, hx("07332E"), a * (k - .55) * 2.2)

# ---------------------------------------------------------------- DAG (stateless)
def dag(c, t, x0, x1, yt, yb, speed, rate, bw, bh, alpha, lanes, seed, hl=None, ecol=BLUE, bcol=TEAL):
    span = (x1 - x0) / speed
    imax = int(math.floor(t * rate)); imin = int(math.floor((t - span) * rate)) - 3
    pts = {}
    for i in range(imin, imax + 1):
        age = t - i / rate; x = x0 + age * speed
        lane = int(hh(i, seed) * lanes)
        y = yt + (yb - yt) * lane / max(1, lanes - 1) + (hh(i, seed + 9) - .5) * bh * .8
        pts[i] = (x, y, age)
    def fd(x): return cl((x - x0) / 90) * cl((x1 - x) / 90)
    c.set_line_width(max(1.5, bw / 20))
    for i in range(imin + 3, imax + 1):
        x, y, age = pts[i]
        f = fd(x)
        if f <= 0: continue
        for k in (1, 2, 3):
            j = i - k
            if j in pts and (k <= 2 or hh(i, k + 20) < .4):
                px, py, _ = pts[j]
                c.set_source_rgba(*ecol, alpha * .55 * min(f, fd(px)) * cl(age / .25))
                c.move_to(x, y); c.line_to(px, py); c.stroke()
    for i in range(imin + 3, imax + 1):
        x, y, age = pts[i]; f = fd(x)
        if f <= 0: continue
        sc = oback(age / .22) if age < .22 else 1
        gl = max(0, 1 - math.hypot(x - hl[0], y - hl[1]) / 130) if hl else 0
        a = alpha * f
        if gl > 0: glow(c, x, y, bw * 1.6, TEAL, .55 * gl * f)
        w, h_ = bw * sc, bh * sc
        rr(c, x - w/2, y - h_/2, w, h_, bh * .3); c.set_source_rgba(*DARK, .9 * a); c.fill_preserve()
        c.set_source_rgba(*(WHITE if gl > .3 else bcol), (.55 + .45 * gl) * a); c.set_line_width(max(1.5, bw / 16)); c.stroke()
        if bw > 30:
            rr(c, x - w/2 + w * .2, y - h_/2 + h_ * .3, w * .4, h_ * .14, 2); c.set_source_rgba(*bcol, .5 * a); c.fill()
        c.set_line_width(max(1.5, bw / 20))

def particles(c, t, n=60):
    for i in range(n):
        x = (hh(i, 1) * W + (hh(i, 2) - .3) * 30 * t) % W
        y = (hh(i, 3) * H - (8 + hh(i, 4) * 30) * t) % H
        tw = .5 + .5 * math.sin(t * (1 + hh(i, 5) * 2) + i)
        col = TEAL if hh(i, 6) > .35 else BLUE
        r = 1.5 + hh(i, 7) * 3
        c.set_source_rgba(*col, (.12 + .3 * tw) * (.4 + hh(i, 8) * .6)); c.arc(x, y, r, 0, 2*math.pi); c.fill()

# ---------------------------------------------------------------- scenes
RX0, RY0 = 700, 610
def robot_state(t):
    """position/scale/mood of the persistent robot over the whole video"""
    x, y, s = RX0, RY0, 1.1
    u = eio(prog(t, 2.6, 3.5)); x, y, s = lerp(x, 330, u), lerp(y, 640, u), lerp(s, 1.0, u)
    u = eio(prog(t, 9.7, 10.5)); x, y, s = lerp(x, 250, u), lerp(y, 570, u), lerp(s, .8, u)
    u = eio(prog(t, 15.0, 15.9)); x, y, s = lerp(x, 960, u), lerp(y, 290, u), lerp(s, .85, u)
    if t < 3.0: m = "sad"
    elif t < 7.9: m = "neutral"
    elif t < 9.9: m = "happy"
    elif t < 12.8: m = "neutral"
    elif t < 13.9: m = "happy"
    elif t < 15.2: m = "shock"
    else: m = "happy"
    hop = 0.0
    if 7.9 <= t < 9.6: hop = abs(math.sin((t - 7.9) * 7.5)) * 38 * (1 - prog(t, 7.9, 9.6))
    if t >= 15.4: hop = abs(math.sin((t - 15.4) * 4)) * 14
    return x, y, s, m, hop

def caption(c, t, s, a0, a1, y=110, size=62, col=WHITE):
    a = fadewin(t, a0, a1, .3)
    if a <= 0: return
    off = (1 - eout(prog(t, a0, a0 + .4))) * 24
    shadow_text(c, s, W/2, y + off, size, col, a, maxw=1760)

def scene1(c, t):
    # title word by word
    words = "Un agent IA n'a pas de carte bancaire.".split()
    c.select_font_face(SANS, 0, cairo.FONT_WEIGHT_BOLD); size = 70; c.set_font_size(size)
    sp = c.text_extents(" ").x_advance; ws = [c.text_extents(w).x_advance for w in words]
    tot = sum(ws) + sp * (len(words) - 1); x = W/2 - tot/2
    fo = 1 - prog(t, 2.5, 2.95)
    for k, w in enumerate(words):
        t0 = .25 + .13 * k; u = prog(t, t0, t0 + .4)
        if u > 0:
            col = TEAL if w.startswith("IA") else WHITE
            txt(c, w, x + ws[k]/2, 150 + (1 - eout(u)) * 36, size, (0, 0, 0), u * .45 * fo, bold=True)
            txt(c, w, x + ws[k]/2 - 3, 145 + (1 - eout(u)) * 36, size, col, u * fo)
        x += ws[k] + sp
    # empty wallet
    wx, wy = 1360, 700
    bob = math.sin(t * 2) * 8
    glow(c, wx, wy + 40, 260, BLUE, .1)
    sc = pop(t, .5, .6)
    c.save(); c.translate(wx, wy); c.scale(sc, sc)
    rr(c, -160, -80, 320, 200, 36); c.set_source(vgrad(-80, 120, hx("2A3F58"), hx("14212F"))); c.fill_preserve()
    c.set_source_rgba(*BLUE, .6); c.set_line_width(4); c.stroke()
    rr(c, -160, -80, 320, 74, 36); c.set_source_rgba(*BLUE, .22); c.fill()
    c.save(); c.translate(0, -6); c.scale(1, .26); c.arc(0, 0, 120, 0, 2*math.pi); c.set_source_rgb(*hx("060A10")); c.fill(); c.restore()
    rr(c, 100, 20, 70, 56, 16); c.set_source_rgb(*hx("1E3249")); c.fill_preserve(); c.set_source_rgba(*BLUE, .7); c.stroke()
    c.set_source_rgb(*TEAL); c.arc(128, 48, 8, 0, 2*math.pi); c.fill()
    txt(c, "0,00", 0, 70, 54, GREY, .85, mono=True)
    c.restore()
    for i in range(7):   # dust motes
        px = wx - 110 + (t * 24 + i * 47) % 220; py = wy - 60 - ((t * 30 + i * 33) % 110)
        c.set_source_rgba(*GREY, .35 * (1 - ((t * 30 + i * 33) % 110) / 110)); c.arc(px, py, 3 + (i % 3), 0, 2*math.pi); c.fill()
    # crossed card
    cu = pop(t, .9, .6); cy2 = wy - 250 + bob
    c.save(); c.translate(wx, cy2); c.rotate(math.sin(t * 1.6) * .06 - .1); c.scale(cu, cu)
    for k in range(3):
        rr(c, -150 - k*6, -95 - k*6, 300 + k*12, 190 + k*12, 30 + k*6); c.set_source_rgba(*BLUE, .05); c.fill()
    rr(c, -150, -95, 300, 190, 30)
    g = cairo.LinearGradient(-150, -95, 150, 95); g.add_color_stop_rgb(0, *hx("2B6DD8")); g.add_color_stop_rgb(1, *hx("1FB8A0"))
    c.set_source(g); c.fill()
    rr(c, -150, -52, 300, 40, 0); c.set_source_rgba(0, 0, 0, .35); c.fill()
    rr(c, -118, 8, 58, 44, 10); c.set_source_rgb(*hx("F0C85A")); c.fill()
    for k in range(4): rr(c, -118 + k * 56, 62, 44, 10, 5); c.set_source_rgba(1, 1, 1, .6); c.fill()
    cross(c, 0, 0, 2.0, RED, 1, eout(prog(t, 1.35, 1.8)), 20)
    c.restore()
    burst(c, wx, cy2, t, 1.7, 12, 190, RED, .8, 8)
    # question bubble above robot
    rx, ry, rs, _, _ = robot_state(t)
    bu = pop(t, 1.9, .5) * (1 - prog(t, 2.6, 2.9))
    if bu > .02:
        c.save(); c.translate(rx + 190, ry - 190 + math.sin(t * 4) * 5); c.scale(bu, bu)
        card(c, -60, -52, 120, 104, 52, hx("14243A"), AMBER, .9)
        txt(c, "?", 0, 4, 74, AMBER); c.restore()
    txt(c, "Testnet-10 uniquement · non audité · paper trading", W/2, 1030, 26, GREY, .5 * fo, bold=False)

# DAG band & server geometry
SX, SY = 1590, 650
DAGX0, DAGX1, DAGY0, DAGY1 = 480, 1430, 500, 830
def coinpos(u):
    e = eio(u); x = lerp(480, 1430, e)
    y = 650 - math.sin(e * math.pi) * 130 + math.sin(e * math.pi * 6) * 16 * math.sin(e * math.pi)
    return x, y

def scene23(c, t):
    rx, ry, rs, _, _ = robot_state(t)
    # captions
    caption(c, t, "Il demande un signal à un serveur.", 3.2, 4.8)
    caption(c, t, "Il paie en KAS, directement sur Kaspa.", 5.0, 7.0)
    caption(c, t, "Il reçoit son signal. Il peut aussi dire non.", 7.2, 10.0)
    # DAG
    CS, CE = 4.9, 6.7
    cu = prog(t, CS, CE); cp = coinpos(cu) if CS <= t <= CE + .05 else None
    da = fadewin(t, 3.1, 10.0, .5) * (1 - .62 * prog(t, 7.4, 8.2))
    c.save()
    dag(c, t, DAGX0, DAGX1, DAGY0, DAGY1, 540, 10, 46, 30, min(1, da * 1.25), 10, 3, hl=cp)
    c.restore()
    txt(c, "BlockDAG Kaspa", 960, 440, 34, BLUE, .9 * da * (1 - prog(t, 7.2, 7.6)))
    # server
    su = pop(t, 3.2, .6) * (1 - prog(t, 9.7, 10.0))
    boost = prog(t, 6.6, 6.8) * (1 - prog(t, 7.4, 7.7))
    if su > .01:
        c.save(); c.translate(SX, SY); c.scale(su, su); c.translate(-SX, -SY)
        ok = prog(t, 6.9, 7.1)
        server(c, t, SX, SY, led=(GREEN if ok > .5 else TEAL), boost=boost); c.restore()
        txt(c, "SERVEUR", SX, 905, 36, BLUE, su)
        txt(c, "AGENT IA", rx, 910, 36, TEAL, su)
    # robot speech bubble
    bu = pop(t, 3.4, .5) * (1 - prog(t, 4.8, 5.1))
    if bu > .02:
        c.save(); c.translate(rx + 30, ry - 250); c.scale(bu, bu)
        card(c, -190, -50, 380, 100, 50, hx("14243A"), TEAL, .9)
        c.move_to(-40, 50); c.line_to(-70, 90); c.line_to(0, 50); c.close_path(); c.set_source_rgb(*hx("12213A")); c.fill()
        txt(c, "Un signal ?", 0, 0, 52, WHITE); c.restore()
    # 402 bubble
    b = pop(t, 4.0, .6) * (1 - prog(t, 6.75, 7.0))
    if b > .02:
        c.save(); c.translate(1290, 300); c.scale(b, b)
        card(c, -400, -105, 800, 210, 40, hx("2A1418"), RED, .95, lw=4)
        c.move_to(250, 105); c.line_to(300, 175); c.line_to(330, 105); c.close_path(); c.set_source_rgb(*hx("221419")); c.fill()
        c.set_source_rgba(*RED, .95); c.set_line_width(4); c.move_to(250, 105); c.line_to(300, 175); c.line_to(330, 105); c.stroke()
        wob = 1 + .03 * math.sin(t * 12)
        c.save(); c.scale(wob, wob); txt(c, "402", -245, -4, 138, RED); c.restore()
        txt(c, "Paiement requis :", 140, -42, 44, WHITE, maxw=470)
        txt(c, "0,25 KAS", 140, 28, 70, AMBER)
        c.restore()
    # counter
    ca = fadewin(t, 3.5, 7.2, .4)
    if ca > 0:
        w = pill(c, "10 blocs/s", 960, 890, 58, TEAL, ca, pad=40)
        n = int(t * 10) % 10
        for k in range(3):
            on = ((t * 10) % 1) < .5
            c.set_source_rgba(*TEAL, ca * (1 if (k == int(t * 10) % 3) else .25)); c.arc(960 - w/2 - 36 + k * 20, 890, 6, 0, 2*math.pi); c.fill()
    # coin
    if cp:
        for k in range(1, 14):
            tt = t - k * .026
            if tt >= CS:
                p2 = coinpos(prog(tt, CS, CE)); r = 30 * (1 - k / 15)
                c.set_source_rgba(*TEAL, (1 - k / 14) * .55); c.arc(p2[0], p2[1], r, 0, 2*math.pi); c.fill()
        for k in range(10):   # sparks
            tt = t - hh(k, 30) * .5
            if tt >= CS:
                p2 = coinpos(prog(tt, CS, CE)); a = 1 - (t - tt) / .5
                c.set_source_rgba(*WHITE, a * .8); c.arc(p2[0] + (hh(k, 31) - .5) * 60, p2[1] + (hh(k, 32) - .5) * 60 + (t - tt) * 60, 3, 0, 2*math.pi); c.fill()
        coin(c, cp[0], cp[1], 34, t * 9 + cu * 6)
        pill(c, "0,25 KAS", cp[0], cp[1] - 78, 32, AMBER, .95 * (1 - prog(t, 6.5, 6.7)), pad=22)
    burst(c, SX - 100, SY - 10, t, 6.7, 18, 200, TEAL, .9, 8)
    # robot "pay" arm pose handled by mood; coin launch flash
    burst(c, rx + 110, ry + 10, t, CS, 10, 120, TEAL, .6, 6)
    # check badge
    ku = pop(t, 7.0, .55) * (1 - prog(t, 9.2, 9.6))
    if ku > .02:
        c.save(); c.translate(1230, 300); c.scale(ku, ku)
        card(c, -330, -70, 660, 140, 70, hx("0F3D2E"), GREEN, .95, lw=4)
        c.set_source_rgb(*GREEN); c.arc(-250, 0, 44, 0, 2*math.pi); c.fill()
        check(c, -250, 2, .85, DARK, 1, eout(prog(t, 7.15, 7.5)), 14)
        txt(c, "Vérifié on-chain", 70, 0, 56, WHITE, maxw=500)
        c.restore()
    # signal card flight (server -> robot)
    FS, FE = 7.7, 9.0
    if t >= FS:
        u = eio(prog(t, FS, FE)); x = lerp(SX - 120, rx + 20, u)
        y = lerp(SY - 20, ry - 245, u) - math.sin(u * math.pi) * 150 + (math.sin(t * 3) * 6 if u >= 1 else 0)
        sc = lerp(.7, 1.0, u) * (1 - prog(t, 9.7, 10.0))
        a = prog(t, FS, FS + .15) * (1 - prog(t, 9.6, 9.95))
        if a > 0:
            for k in range(1, 9):
                tt = t - k * .03
                if tt > FS:
                    uu = eio(prog(tt, FS, FE)); px = lerp(SX - 120, rx + 20, uu)
                    py = lerp(SY - 20, ry - 245, uu) - math.sin(uu * math.pi) * 150
                    c.set_source_rgba(*GREEN, (1 - k / 9) * .4 * a); c.arc(px, py, 18 * (1 - k / 10), 0, 2*math.pi); c.fill()
            c.save(); c.translate(x, y); c.rotate((1 - u) * .25); c.scale(sc, sc)
            card(c, -140, -88, 280, 176, 28, hx("102A2A"), GREEN, .95 * a, fa=a)
            txt(c, "SIGNAL", -78, -58, 28, GREEN, a, mono=True)
            c.set_source_rgba(*GREEN, a); c.set_line_width(9); c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_join(cairo.LINE_JOIN_ROUND)
            P = [(-100, 50), (-50, 20), (-15, 34), (30, -12), (62, -6), (96, -50)]
            dp = prog(t, FS + .5, FE + .3) * (len(P) - 1)
            c.move_to(*P[0])
            for i in range(1, len(P)):
                if dp >= i: c.line_to(*P[i])
                elif dp > i - 1:
                    f = dp - (i - 1); c.line_to(lerp(P[i-1][0], P[i][0], f), lerp(P[i-1][1], P[i][1], f))
            c.stroke()
            if dp >= len(P) - 1:
                c.move_to(96, -50); c.line_to(70, -50); c.line_to(96, -24); c.close_path(); c.fill()
            c.restore()
        burst(c, rx + 20, ry - 245, t, FE, 16, 170, GREEN, .9, 7)
    if 9.0 < t < 9.9:
        for k in range(6):
            sparkle(c, rx + (hh(k, 40) - .5) * 300, ry - 150 - hh(k, 41) * 150 + (t - 9) * -40, 16 + hh(k, 42) * 14, AMBER, .9 * math.sin(math.pi * cl((t - 9.0 - hh(k, 43) * .3) / .6)))
    # SKIP inset
    ip = pop(t, 8.5, .55) * (1 - prog(t, 9.7, 10.0))
    if ip > .02:
        c.save(); c.translate(960, 905); c.scale(ip, ip)
        card(c, -340, -125, 680, 250, 36, hx("14243A"), AMBER, .85)
        # mini robot
        c.save(); c.restore()
        mrx = -230; mrt = t
        c.save(); c.translate(mrx, -12); c.scale(.36, .36)
        c.restore()
        rb = ("neutral" if t < 9.15 else "happy")
        # offered card with price
        slide = eio(prog(t, 9.0, 9.5))
        cx_ = lerp(-60, 150, slide); a = 1 - prog(t, 9.45, 9.65)
        c.save(); c.translate(cx_, -35); c.rotate(slide * .25)
        rr(c, -88, -50, 176, 100, 18); c.set_source_rgba(*hx("2A1418"), a); c.fill_preserve()
        c.set_source_rgba(*RED, a); c.set_line_width(4); c.stroke()
        txt(c, "coût 0,90", 0, -18, 28, RED, a, mono=True); txt(c, "gain 0,10", 0, 20, 28, GREY, a, mono=True)
        c.restore()
        cross(c, 150, -35, 1.5, RED, prog(t, 9.2, 9.35) * .0 + (1 if slide > .5 else 0), eout(prog(t, 9.4, 9.65)), 12)
        txt(c, "SKIP : coût > gain", 0, 70, 50, AMBER, maxw=620)
        c.restore()
        # mini robot drawn separately (needs own coordinates)
        rb = "neutral" if t < 9.15 else "happy"
        robot(c, t, 960 - 235 * ip, 905 - 30 * ip, .30 * ip, rb, 1.0, 0)

def scene4(c, t):
    rx, ry, rs, _, _ = robot_state(t)
    caption(c, t, "Chaque décision devient une feuille.", 10.0, 12.0)
    caption(c, t, "La racine est ancrée sur Kaspa.", 12.0, 13.9)
    LX = [560, 760, 960, 1160]; LY = 710
    MX = [660, 1060]; MY = 540; RTX, RTY = 860, 385
    BX, BY = 1620, 770
    tam = prog(t, 13.75, 14.1)
    redp = tam
    labels = ["BUY", "SKIP", "BUY", "SKIP"]
    def nodecol(path_i):   # tampered path: leaf2 -> mid0 -> root
        return RED if (tam > 0 and path_i) else TEAL
    # edges
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    e1 = prog(t, 10.9, 11.4); e2 = prog(t, 11.4, 11.9)
    def edge(x0_, y0_, x1_, y1_, u, col, a=.8):
        if u <= 0: return
        c.set_source_rgba(*col, a); c.set_line_width(5)
        c.move_to(x0_, y0_); c.line_to(lerp(x0_, x1_, u), lerp(y0_, y1_, u)); c.stroke()
    for i in range(4):
        m = i // 2; bad = (i == 1)
        edge(LX[i], LY - 40, MX[m], MY + 34, e1, nodecol(bad), .75)
    for m in range(2):
        edge(MX[m], MY - 34, RTX, RTY + 44, e2, nodecol(m == 0), .75)
    # leaves flying from robot
    for i in range(4):
        t0 = 10.15 + .2 * i; u = eio(prog(t, t0, t0 + .7))
        if t < t0: continue
        x = lerp(rx + 90, LX[i], u); y = lerp(ry + 30, LY, u) - math.sin(u * math.pi) * 170
        sc = lerp(.5, 1, u) * (oback(prog(t, t0 + .65, t0 + 1.05), 3) if u >= 1 else 1) if u >= 1 else lerp(.5, 1, u)
        if u >= 1: sc = 1 + .12 * math.sin(math.pi * prog(t, t0 + .7, t0 + 1.0))
        bad = (i == 1 and tam > 0)
        col = RED if bad else (GREEN if labels[i] == "BUY" else AMBER)
        shk = math.sin(t * 70) * 6 * (1 - prog(t, 13.8, 14.5)) * (1 if bad and t > 13.75 else 0)
        c.save(); c.translate(x + shk, y); c.scale(sc, sc)
        card(c, -75, -38, 150, 76, 22, hx("14243A") if not bad else hx("3A1418"), col, .95)
        txt(c, "BUY" if (bad) else labels[i], 0, 0, 36, col, mono=True)
        c.restore()
        if u >= 1:
            txt(c, "décision %d" % (i + 1), LX[i], LY + 62, 22, GREY, .6 * (1 - prog(t, 12.9, 13.2)), bold=False)
    # hash nodes
    for m in range(2):
        u = pop(t, 11.3 + m * .06, .45)
        if u > .01:
            bad = (m == 0 and tam > 0)
            c.save(); c.translate(MX[m], MY); c.scale(u, u)
            card(c, -34, -34, 68, 68, 34, hx("14243A") if not bad else hx("3A1418"), RED if bad else BLUE, .95)
            txt(c, "#", 0, 2, 38, RED if bad else BLUE); c.restore()
    ru = pop(t, 11.85, .55)
    root_col = RED if tam > 0 else TEAL
    flash = 0
    if 13.8 < t < 14.9: flash = .5 + .5 * math.sin((t - 13.8) * 22)
    if ru > .01:
        c.save(); c.translate(RTX, RTY); c.scale(ru, ru)
        glow(c, 0, 0, 120, root_col, .35 + .35 * flash)
        card(c, -46, -46, 92, 92, 46, hx("0F3D2E") if tam == 0 else hx("3A1418"), root_col, .95)
        txt(c, "#", 0, 2, 52, root_col); c.restore()
        txt(c, "racine", RTX, RTY - 76, 28, root_col, .9 * ru, bold=False)
    # block SK1
    bu = pop(t, 11.8, .6)
    if bu > .01:
        c.save(); c.translate(BX, BY); c.scale(bu, bu)
        for sd in (-1, 1):
            rr(c, sd * 230 - 38, -30, 76, 60, 14); c.set_source_rgba(*DARK, .9); c.fill_preserve()
            c.set_source_rgba(*TEAL, .4); c.set_line_width(3); c.stroke()
            c.set_source_rgba(*TEAL, .35); c.set_line_width(4); c.move_to(sd * 155, 0); c.line_to(sd * 192, 0); c.stroke()
        bcol = RED if tam > .5 else TEAL
        card(c, -135, -85, 270, 170, 34, hx("0B2A2A") if tam < .5 else hx("2A1418"), bcol, .95, lw=4)
        txt(c, "SK1", 0, -14, 70, bcol if tam < .5 else RED, mono=True)
        txt(c, "bloc Kaspa", 0, 50, 28, GREY, .9, bold=False)
        c.restore()
    # root -> block dashed link
    if t > 12.0:
        la = prog(t, 12.0, 12.3) * .6
        c.set_dash([14, 14], -t * 40); c.set_source_rgba(*(RED if tam > 0 else TEAL), la); c.set_line_width(4)
        c.move_to(RTX + 50, RTY); c.curve_to(1150, 290, 1400, 470, BX - 160, BY - 60); c.stroke(); c.set_dash([])
    # padlock flight
    PS, PE = 12.2, 12.95
    if PS <= t:
        u = eio(prog(t, PS, PE))
        px = lerp(RTX, BX, u); py = lerp(RTY, BY - 105, u) - math.sin(u * math.pi) * 180
        # morph: root -> padlock (scale in), land bounce
        sc = lerp(.45, 1.0, prog(t, PS, PS + .3))
        if u >= 1: sc *= 1 + .18 * math.sin(math.pi * prog(t, PE, PE + .35)) * (1 - prog(t, PE, PE + .4))
        if t < PS + .12:
            px, py = RTX, RTY
        bad = tam > .5
        padlock(c, px, py, sc * (.9 if u >= 1 else 1), RED if bad else AMBER, 1,
                shake=(1 - prog(t, 13.9, 14.6)) if tam > 0 else 0, t=t, broken=1 if (tam > .9 and t > 14.1) else 0)
    burst(c, BX, BY, t, PE, 16, 170, AMBER, .8, 7)
    # shield
    SHP = (BX, 385)
    su = pop(t, 12.95, .55)
    if su > .01:
        bad = t > 13.95
        sh = 0
        if bad: sh = 1 - prog(t, 13.95, 14.6)
        col = RED if bad else GREEN
        shield(c, SHP[0], SHP[1], .95 * su * (1 + (.08 * math.sin((t - 13.95) * 18) * sh if bad else 0)), col, 1, sh, t,
               "x" if bad else "check", eout(prog(t, 13.05 if not bad else 13.97, 13.5 if not bad else 14.3)))
        pill(c, "TAMPERED" if bad else "VALID", SHP[0], 540, 44, RED if bad else GREEN, su,
             fill=hx("2A1418") if bad else hx("0F3D2E"), pad=28, mono=True)
    burst(c, SHP[0], SHP[1], t, 12.95, 16, 190, GREEN, .9, 7)
    burst(c, SHP[0], SHP[1], t, 13.95, 18, 200, RED, .9, 8)
    # gremlin
    gu = eio(prog(t, 13.05, 13.65))
    if t >= 13.05:
        gx = lerp(1850, 765, gu); gy = 858 - abs(math.sin(t * 14)) * 18 * (1 - gu)
        out = eio(prog(t, 14.9, 15.3)); gx = lerp(gx, 700, 0)
        poke = prog(t, 13.65, 13.8) * (1 - prog(t, 14.1, 14.3)) if t < 14.4 else 0
        ga = 1 - prog(t, 15.0, 15.35)
        if ga > 0:
            with alpha_group(c, ga):
                gremlin(c, t, gx, gy + (1 - gu) * 0, .8, poke, 1 if t > 14.0 else 0)
                if t > 14.05:
                    txt(c, "hé hé !", gx + 150, gy - 40 + math.sin(t * 8) * 4, 32, PURPLE, bold=True)
    # tamper flash on whole tree
    if 13.8 < t < 14.4:
        f = math.sin(math.pi * prog(t, 13.8, 14.4)) * .16
        rr(c, 0, 0, W, H, 0); c.set_source_rgba(*RED, f); c.fill()
    # final line
    caption(c, t, "L'IA ne peut pas réécrire son histoire.", 14.0, 15.6, y=1012, size=56, col=WHITE)

def scene5(c, t):
    ft = t - 15.4
    pulse = .5 + .5 * math.sin(t * 3)
    glow(c, 960, 640, 760, TEAL, .16 + .08 * pulse, .55)
    glow(c, 1300, 520, 600, BLUE, .08)
    ca = lambda d: pop(t, 15.5 + d, .6)
    tu = ca(.25)
    parts = [("SESAME-K ×", WHITE), (" Kaspa", TEAL)]
    size = 124
    w0 = twidth(c, parts[0][0], size); w1 = twidth(c, parts[1][0], size); x = 960 - (w0 + w1) / 2
    c.save(); c.translate(960, 620); c.scale(tu, tu); c.translate(-960, -620)
    glow(c, 960, 620, 520, TEAL, .1 + .12 * pulse, .35)
    txt(c, parts[0][0], x, 620 + 5, size, (0, 0, 0), .5, align="l")
    txt(c, parts[0][0], x - 3, 620, size, WHITE, 1, align="l")
    txt(c, parts[1][0], x + w0, 620, size, TEAL, 1, align="l")
    c.restore()
    su = prog(t, 16.2, 16.7)
    txt(c, "Un agent qui paie et prouve.", 960, 760 + (1 - eout(su)) * 30, 60, GREY, su, maxw=1500)
    names = ["x402", "Google ADK", "MCP", "testnet-10"]
    size = 38; ws = [twidth(c, n, size, True) + 68 for n in names]; gap = 26
    x = 960 - (sum(ws) + gap * 3) / 2
    for i, n in enumerate(names):
        u = pop(t, 16.9 + .13 * i, .5)
        if u > .01:
            c.save(); c.translate(x + ws[i]/2, 890); c.scale(u, u)
            pill(c, n, 0, 0, size, TEAL if i % 2 == 0 else BLUE, 1, pad=34, mono=True); c.restore()
        x += ws[i] + gap
    burst(c, 960, 620, t, 15.5, 26, 560, TEAL, 1.2, 8)
    burst(c, 960, 620, t, 15.6, 22, 420, BLUE, 1.2, 6)
    txt(c, "Testnet-10 uniquement · non audité · paper trading", 960, 1030, 26, GREY, .5 * prog(t, 17.4, 18), bold=False, mono=False)


# ---------------------------------------------------------------- scene: human mandate (Vault), 10.0 - 13.0 s
VX, VY = 1250, 620          # robot position during the mandate scene

def robot_state_v(t):
    """Robot over the whole video, with the mandate scene (10-13 s) inserted: it walks to the middle, then walks back."""
    if t < 10.0: return robot_state(t)
    if t >= 10.0 + SH: return robot_state(t - SH)
    x0, y0, s0, _, _ = robot_state(10.0)
    w = eio(prog(t, 10.0, 10.6)) * (1 - eio(prog(t, 12.4, 13.0)))
    u = t - 10.0
    m = "happy" if 0.45 <= u < 1.3 else "shock" if 1.85 <= u < 2.5 else "sad" if u >= 2.5 else "neutral"
    return lerp(x0, VX, w), lerp(y0, VY, w), lerp(s0, .85, w), m, 0.0

def human(c, t, cx, cy, s, hand=None, a=1.0):
    """simple cartoon human (bust); hand = absolute (x, y) of the reaching hand or None"""
    skin, sleeve = hx("F2C9A5"), hx("7C5CFF")
    c.save(); c.translate(cx, cy + math.sin(t * 2.0) * 5); c.scale(s, s)
    glow(c, 0, 200, 170, PURPLE, .25 * a, .3)
    rr(c, -78, -20, 156, 190, 50); c.set_source(vgrad(-20, 170, sleeve, hx("4B34B8"), a, a)); c.fill()
    c.set_source_rgba(*skin, a); c.arc(0, -96, 66, 0, 2*math.pi); c.fill()
    c.set_source_rgba(*hx("2B2140"), a); c.arc(0, -112, 68, math.pi * 1.02, math.pi * 1.98); c.fill()      # hair
    c.set_source_rgba(*hx("2B2140"), a)
    for sd in (-1, 1): c.arc(sd * 25, -92, 7, 0, 2*math.pi); c.fill()
    c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_width(7); c.arc(0, -78, 24, .2 * math.pi, .8 * math.pi); c.stroke()
    c.restore()
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    hx_, hy_ = hand if hand else (cx - 95 * s, cy + 150 * s)       # resting hand: down by the side
    sx, sy = cx + (62 * s if hand else -62 * s), cy + 25 * s
    c.set_source_rgba(*sleeve, a); c.set_line_width(30 * s); c.move_to(sx, sy); c.line_to(hx_, hy_); c.stroke()
    c.set_source_rgba(*skin, a); c.arc(hx_, hy_, 21 * s, 0, 2*math.pi); c.fill()

def mandate_card(c, x, y, k, t, a=1.0):
    w, h = 470 * k, 200 * k
    glow(c, x, y, 420 * k, AMBER, .5 * a + .1 * math.sin(t * 10))
    c.save(); c.translate(x - w / 2, y - h / 2)
    card(c, 0, 0, w, h, 26 * k, hx("1B1535"), AMBER, .95 * a, True, .97 * a, 4)
    txt(c, "MANDAT", w / 2, h * .22, 30 * k, AMBER, a)
    txt(c, "2 KAS max", w / 2, h * .54, 58 * k, WHITE, a)
    txt(c, "ancré sur Kaspa · SKV1", w / 2, h * .83, 22 * k, GREY, a * .9, bold=False)
    c.restore()

def scene_vault(c, t):
    u = t - 10.0
    caption(c, t, "Mandat humain : 2 KAS max", 10.1, 11.3, 110, 62, AMBER)
    caption(c, t, "Hors mandat", 11.85, 12.45, 110, 70, RED)
    caption(c, t, "Coupe-circuit", 12.45, 13.0, 110, 74, RED)
    # the human, the safe key that the AI never sees
    hp = pop(t, 10.05, .5)
    hand = None; hxy = (470, 600)
    if .15 <= u < 1.25: hand = (lerp(300 + 62, 560, eio(prog(u, .15, .55))) if u < .9 else lerp(560, 362, eio(prog(u, .9, 1.25))), 620 - 10 * math.sin(prog(u, .15, 1.25) * math.pi))
    if 2.05 <= u: hand = (lerp(362, 640, eio(prog(u, 2.05, 2.35))), lerp(640, 800 + 20 * pop(t, 12.4, .15) * 0 + 14 * math.sin(prog(u, 2.35, 2.55) * math.pi) * 0, eio(prog(u, 2.05, 2.35))) + 18 * prog(u, 2.4, 2.5) * (1 - prog(u, 2.5, 2.7)))
    if hp > .01:
        c.save(); c.translate(300, 650); c.scale(hp, hp); c.translate(-300, -650)
        human(c, t, 300, 650, 1.0, hand, 1.0); c.restore()
        pill(c, "clé jamais vue par l'IA", 300, 905, 28, PURPLE, min(1, hp))
    # mandate card: human -> robot, then a small badge above the robot head
    if .2 <= u < 1.0:
        k = lerp(1.0, .62, eio(prog(u, .55, 1.0))); p = eio(prog(u, .2, .85))
        mandate_card(c, lerp(560, VX - 20, p), lerp(560, 430, p), k, t)
    elif u >= 1.0:
        a = 1 - prog(u, 2.85, 3.0)
        mandate_card(c, VX - 20, 430, .62, t, a)
    # too-expensive signal, the robot reaches for it, the mandate blocks it
    tg = pop(t, 11.3, .4)
    if tg > .01 and u < 2.95:
        c.save(); c.translate(1700, 700); c.scale(tg, tg)
        card(c, -150, -62, 300, 124, 24, PANEL, BLUE, .9, True, .96, 3)
        txt(c, "Signal", 0, -22, 30, GREY, 1, bold=False); txt(c, "0,3 KAS", 0, 22, 50, WHITE, 1)
        c.restore()
    ext = eio(prog(u, 1.45, 1.85)) * (1 - eio(prog(u, 2.0, 2.35)))
    if ext > .01:
        sx, sy = VX + 70, VY + 115 * .85
        ax, ay = lerp(sx, 1560, ext), lerp(sy, 700, ext)
        c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_source_rgb(*hx("9FB3C8")); c.set_line_width(22)
        c.move_to(sx, sy); c.line_to(ax, ay); c.stroke()
        c.set_source_rgb(*hx("DCE7F3")); c.arc(ax, ay, 19, 0, 2*math.pi); c.fill()
    if u >= 1.85:
        bp = pop(t, 11.85, .4); sh = max(0, 1 - prog(u, 1.9, 2.5))
        a = 1 - prog(u, 2.8, 3.0)
        shield(c, 1470, 690, .9 * bp, RED, a, sh, t, "cross", prog(u, 1.9, 2.2))
        pill(c, "Hors mandat", 1500, 520, 38, RED, min(1, bp) * a)
    # kill switch
    kp = pop(t, 11.95, .4)
    if kp > .01:
        press = prog(u, 2.4, 2.5) * (1 - prog(u, 2.62, 2.8))
        c.save(); c.translate(640, 880); c.scale(kp, kp)
        rr(c, -170, 12, 340, 56, 18); c.set_source_rgb(*hx("2A3340")); c.fill()
        glow(c, 0, -16, 200 + 60 * press, RED, .35 + .4 * press)
        c.set_source(vgrad(-110 + 24 * press, 20, hx("FF8A8A"), hx("B71C1C"))); rr(c, -100, -90 + 26 * press, 200, 104 - 26 * press, 40); c.fill()
        c.set_source_rgba(1, 1, 1, .5); c.set_line_width(5); c.arc(0, -70 + 26 * press, 70, math.pi * 1.15, math.pi * 1.7); c.stroke()
        c.restore()
        pill(c, "Coupe-circuit SKV0", 640, 985, 28, RED, min(1, kp))
    if u >= 2.45:   # the cut: red shock rings from the button, the agent stops
        for k in range(3):
            r = prog(u, 2.45 + k * .12, 3.0)
            if 0 < r < 1:
                c.set_source_rgba(*RED, .8 * (1 - r)); c.set_line_width(10 * (1 - r) + 2); c.arc(640, 800, 60 + 900 * eout(r), 0, 2*math.pi); c.stroke()

# ---------------------------------------------------------------- frame
_cache = {}
def caches(fx):
    if "bg" in _cache and _cache.get("fx") == fx: return
    bg = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H); c = cairo.Context(bg)
    c.set_source(vgrad(0, H, BG2, BG)); c.paint()
    glow(c, 1500, 120, 900, TEAL, .09); glow(c, 260, 980, 800, BLUE, .08)
    v = cairo.RadialGradient(W/2, H/2, H * .45, W/2, H/2, H * 1.05)
    v.add_color_stop_rgba(0, 0, 0, 0, 0); v.add_color_stop_rgba(1, 0, 0, 0, .55); c.set_source(v); c.paint()
    _cache["bg"] = bg; _cache["fx"] = fx
    if fx:
        sl = cairo.ImageSurface(cairo.FORMAT_A8, W, H); d = cairo.Context(sl)
        d.set_source_rgba(0, 0, 0, .10)
        for y in range(0, H, 4): d.rectangle(0, y, W, 1.6)
        d.fill(); _cache["sl"] = sl
        tiles = []
        for k in range(4):   # coarse 3x3 grain, 3 levels: cheap to PNG-compress
            gw, gh = W // 3, H // 3
            im = Image.effect_noise((gw, gh), 40).point(lambda v: 0 if v < 128 else (7 if v < 160 else 14))
            im = im.resize((W, H), Image.NEAREST)
            data = bytearray(im.tobytes()); tiles.append((cairo.ImageSurface.create_for_data(data, cairo.FORMAT_A8, W, H, W), data))
        _cache["gr"] = tiles

def render(t, frame_idx=0, scale=1.0, fx=True, lite=False):
    caches(fx)
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, int(W * scale), int(H * scale))
    c = cairo.Context(surf); c.scale(scale, scale)
    c.set_source_surface(_cache["bg"], 0, 0); c.paint()
    # parallax DAG layers
    if not lite:   # lite = GIF: skip the busy parallax background to keep the file small
        dag(c, t, -100, W + 100, 80, H - 80, 45, 1.3, 20, 14, .10, 9, 100)
        dag(c, t, -100, W + 100, 60, H - 60, 95, 2.0, 30, 20, .14, 9, 200)
        dag(c, t, -100, W + 100, 100, H - 100, 170, 2.6, 42, 28, .12, 8, 300)
        particles(c, t)
    sec = lambda a, b: fadewin(t, a, b, .3)
    s4 = lambda c, t: scene4(c, t - SH); s5 = lambda c, t: scene5(c, t - SH)
    for (a, b, fn) in ((0, 3.05, scene1), (3.0, 10.05, scene23), (10.0, 10.0 + SH + .05, scene_vault), (10.0 + SH, 15.6 + SH, s4), (15.4 + SH, DUR + .1, s5)):
        if a <= t <= b:
            al = prog(t, a, a + .3) * (1 - prog(t, b - .3, b)) if a > 0 else (1 - prog(t, b - .3, b))
            if fn is s5: al = prog(t, a, a + .35)
            with alpha_group(c, al): fn(c, t)
    rx, ry, rs, m, hop = robot_state_v(t)
    # the robot is drawn above the scenes; look direction
    robot(c, t, rx, ry, rs, m, 1.0, hop)
    if t < 3.0:
        pass
    if fx:
        c.save(); c.set_source_rgba(1, 1, 1, 1)
        c.set_source_rgba(1, 1, 1, 1); c.mask_surface(_cache["gr"][frame_idx % 4][0], 0, 0)
        c.set_source_rgba(0, 0, 0, 1); c.mask_surface(_cache["sl"], 0, 0)
        yb = (t * 220) % (H + 500) - 250
        g = cairo.LinearGradient(0, yb, 0, yb + 240); g.add_color_stop_rgba(0, 1, 1, 1, 0)
        g.add_color_stop_rgba(.5, 1, 1, 1, .035); g.add_color_stop_rgba(1, 1, 1, 1, 0)
        c.set_source(g); c.rectangle(0, yb, W, 240); c.fill(); c.restore()
    # fade in from black at start and out at end
    return surf

def render_job(i):
    s = render(i / FPS, i, 1.0, True)
    s.write_to_png(os.path.join(FRAMES, "f%04d.png" % i))
    return i

def gif_job(n):
    i = int(round(n * FPS / 12)); s = render(i / FPS, i, .5, False, True)
    b = io.BytesIO(); s.write_to_png(b); b.seek(0)
    im = Image.open(b).convert("RGB")
    return im.quantize(colors=24, method=Image.MEDIANCUT, dither=Image.NONE)

def font(sz):
    return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", sz)

def main():
    from multiprocessing import Pool
    os.makedirs(FRAMES, exist_ok=True)
    out = lambda n: os.path.join(HERE, n)
    if len(sys.argv) > 1 and sys.argv[1] == "--stills":
        ts = [float(x) for x in sys.argv[2].split(",")]; d = sys.argv[3]; os.makedirs(d, exist_ok=True)
        for t in ts: render(t, int(t * 30), 1.0, True).write_to_png(os.path.join(d, "s%05.2f.png" % t))
        return
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    webm = out("SESAME-K-explainer-20s.webm")
    if only not in ("--gif-only", "--sheet-only"):
      shutil.rmtree(FRAMES, ignore_errors=True); os.makedirs(FRAMES)
      with Pool(4) as p:
        for k, _ in enumerate(p.imap(render_job, range(NF), chunksize=4)):
            if k % 60 == 0: print("frame", k, "/", NF, flush=True)
      cmd = ["gst-launch-1.0", "-e", "multifilesrc", "location=%s/f%%04d.png" % FRAMES, "index=0",
           "caps=image/png,framerate=%d/1" % FPS, "!", "pngdec", "!", "videoconvert", "!",
           "vp8enc", "deadline=1", "target-bitrate=4000000", "cpu-used=4", "threads=4", "!", "webmmux", "!", "filesink", "location=" + webm]
      subprocess.run(cmd, check=True)
      shutil.rmtree(FRAMES, ignore_errors=True)
    if only == "--gif-only": return gif(out)
    # contact sheet from the PNG frames
    keys = [(1.9, "1 · Pas de carte"), (5.6, "2 · 402 + KAS sur le DAG"), (9.0, "3 · Vérifié, signal, SKIP"),
            (11.2, "4 · Mandat humain : 2 KAS max"), (12.15, "4 · Hors mandat"), (12.8, "4 · Coupe-circuit"),
            (16.3, "5 · Merkle + SK1 : VALID"), (17.4, "5 · TAMPERED"), (20.6, "6 · SESAME-K × Kaspa")]
    tw, th = 640, 360; sheet = Image.new("RGB", (3 * tw + 4 * 20, 3 * (th + 54) + 20), (8, 12, 18)); d = ImageDraw.Draw(sheet)
    for k, (t, lab) in enumerate(keys):
        b = io.BytesIO(); render(t, int(round(t * FPS)), 1.0, True).write_to_png(b); b.seek(0)
        im = Image.open(b).convert("RGB").resize((tw, th), Image.LANCZOS)
        x = 20 + (k % 3) * (tw + 20); y = 20 + (k // 3) * (th + 54)
        sheet.paste(im, (x, y)); d.rectangle((x - 1, y - 1, x + tw, y + th), outline=(73, 234, 203))
        d.text((x, y + th + 8), "%.1fs  %s" % (t, lab), fill=(242, 246, 250), font=font(22))
    sheet.save(out("explainer-storyboard.png"), optimize=True)
    if only == "--sheet-only": return
    gif(out)

def gif(out):
    from multiprocessing import Pool
    ng = int(DUR * 12)
    with Pool(4) as p: frs = p.map(gif_job, range(ng), chunksize=4)
    frs[0].save(out("SESAME-K-explainer.gif"), save_all=True, append_images=frs[1:], duration=int(1000 / 12), loop=0, optimize=True, disposal=1)
    print("done")

if __name__ == "__main__":
    main()
