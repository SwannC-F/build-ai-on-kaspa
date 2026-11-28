"""Builds pitch/KASPED-Pitch-Short.pptx: a 6-slide, non-technical pitch (problem -> what we propose).
Reuses the look and helpers of build_deck_v3.py; the 10-slide technical deck stays the backup for questions.
Run: python pitch/build_deck_simple.py"""
import os

D = os.path.dirname(os.path.abspath(__file__))
_src = open(os.path.join(D, "build_deck_v3.py"), encoding="utf-8").read()
exec(compile(_src.split("prs = new_prs()")[0], "build_deck_v3_helpers", "exec"))   # colours, fonts, text/box/node/link

FOOT = "KASPED · Build AI on Kaspa · live on Kaspa testnet-10"
N = 6


def foot(s, n):
    text(s, 0.6, 6.98, 10.5, 0.4, FOOT, 16, GREY)
    text(s, 11.3, 6.98, 1.45, 0.4, f"{n} / {N}", 16, GREY, align=PP_ALIGN.RIGHT)


prs = new_prs()

# 1 ----------------------------------------------------------------- hook
s = base(prs, """[0:00-0:20] AI agents are starting to do real work for us: research, trading, shopping for data. But the moment they need to pay for something, they're stuck. They can't pay. That's the problem we solved.""")
pic = s.shapes.add_picture(os.path.join(D, "01-hero-cover.jpg"), Inches(8.9), 0, Inches(4.433), Inches(7.5))
pic.crop_left = 0.64; pic.crop_right = 0.0
text(s, 0.6, 0.6, 8.0, 0.5, "KASPED", 24, TEAL, True)
text(s, 0.6, 1.9, 8.2, 2.6, ["AI agents", "can't pay."], 72, WHITE, True, spacing=1.0)
text(s, 0.6, 4.7, 8.0, 1.6, ["We let them pay for what they use,", "safely, and prove what they did."], 28, GREY)
foot(s, 1)

# 2 ----------------------------------------------------------------- problem
s = base(prs, """[0:20-0:55] Today, if your AI agent needs data, a human has to sign up, enter a credit card and pick a monthly plan. A card payment costs around 30 cents, so you can't pay a fraction of a cent per use. And once the agent has money, nobody can check how it spent it.""")
title(s, "The problem")
probs = [("No card", "An AI agent can't open an account or hold a credit card. A human has to do it for every service."),
         ("Too expensive to pay small", "A card payment costs about $0.30. Paying per use, a cent at a time, is impossible."),
         ("No way to check", "Give an agent money and you can't verify what it bought, or why it decided what it did.")]
x = 0.6
for head_, body, in probs:
    box(s, x, 1.6, 3.9, 4.6, PANEL, RED)
    text(s, x + 0.3, 1.85, 3.3, 1.2, head_, 28, RED, True)
    text(s, x + 0.3, 3.1, 3.3, 3.0, body, 22, WHITE)
    x += 4.1
foot(s, 2)

# 3 ----------------------------------------------------------------- solution
s = base(prs, """[0:55-1:25] KASPED gives the agent its own wallet in KAS. It pays per use, in seconds. It can never spend more than the budget you set. And every decision it makes is recorded on Kaspa, so anyone can check it later.""")
title(s, "What we propose")
text(s, 0.6, 1.25, 12.1, 0.6, "Give your AI agent a wallet, with rules you control.", 26, TEAL)
sols = [("Pays per use", "A few cents of KAS per report or API call, settled in seconds. No account, no card.", TEAL),
        ("Stays in budget", "You set the limits. Anything too expensive is refused before a single coin moves.", BLUE),
        ("Proves everything", "What it bought and what it decided is recorded on Kaspa. Change one entry and it shows.", TEAL)]
x = 0.6
for head_, body, col in sols:
    box(s, x, 2.15, 3.9, 4.1, PANEL, col)
    text(s, x + 0.3, 2.35, 3.3, 1.2, head_, 26, col, True)
    text(s, x + 0.3, 3.75, 3.3, 2.4, body, 22, WHITE)
    x += 4.1
foot(s, 3)

# 4 ----------------------------------------------------------------- the story / demo
s = base(prs, """[1:25-2:15] Let me show you. I give my agent 1 KAS. I ask it about a premium report: it pays 0.2 KAS and answers. I ask for a 5 KAS report: it refuses, over budget. And if the website cheats and sends a fake report, the agent notices and won't use it. [Switch to the live demo here: /chat, buttons 1, 2, 3.]""")
title(s, "How it works for you")
steps = [("1", "You set a budget", "e.g. 1 KAS, max 0.5 per item"),
         ("2", "It buys what it needs", "a report for 0.2 KAS, paid in seconds"),
         ("3", "It says no", "a 5 KAS report: over budget, refused"),
         ("4", "It can't be fooled", "a fake report is spotted and rejected")]
W, G = 2.85, 0.24; x = 0.6; prev = None
cols = [BLUE, TEAL, RED, TEAL]
for (num, head_, sub), col in zip(steps, cols):
    b = node(s, x, 1.9, W, 2.6, [head_, sub], PANEL, col, (24, 18))
    text(s, x + 0.15, 1.95, 0.6, 0.5, num, 24, col, True)
    if prev is not None: link(s, prev, 3, b, 1, TEAL, 3)
    prev = b; x += W + G
box(s, 0.6, 5.0, 12.1, 1.3, PANEL2, AMBER)
text(s, 0.6, 5.05, 12.1, 1.2, "Live demo: a real AI agent, real payments on Kaspa", 28, AMBER, True,
     align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
foot(s, 4)

# 5 ----------------------------------------------------------------- why kaspa
s = base(prs, """[2:15-2:40] Why Kaspa? Because paying per use only works if payments are fast and almost free. Kaspa makes a block every tenth of a second, fees are tiny, and it has Bitcoin-style security with no company in the middle that could block or reorder the agent's payments.""")
title(s, "Why Kaspa")
tiles = [("Fast", "10 blocks per second: the agent pays and moves on in seconds.", TEAL),
         ("Almost free", "A payment costs a fraction of a cent, so paying per use makes sense.", BLUE),
         ("Nobody in the middle", "Bitcoin-style security. No company can block the agent's payments or rewrite its record.", TEAL)]
x = 0.6
for head_, body, col in tiles:
    box(s, x, 1.6, 3.9, 4.6, PANEL, col)
    text(s, x + 0.3, 1.85, 3.3, 1.2, head_, 28, col, True)
    text(s, x + 0.3, 3.35, 3.3, 2.8, body, 22, WHITE)
    x += 4.1
foot(s, 5)

# 6 ----------------------------------------------------------------- who + next
s = base(prs, """[2:40-3:00] Who is it for? Anyone who sells data or an API can now sell to AI agents, with two lines of code. And anyone running an agent keeps control and gets a record they can trust. It works today on Kaspa testnet. Next: limits enforced by Kaspa itself, then mainnet. Thank you.""")
title(s, "Who it's for")
who = [("Data & API sellers", "Sell to AI agents per use, with no accounts or subscriptions to manage.", TEAL),
       ("AI agent owners", "Let agents spend on their own, within your limits, with a record you can check.", BLUE)]
x = 0.6
for head_, body, col in who:
    box(s, x, 1.55, 5.95, 2.6, PANEL, col)
    text(s, x + 0.3, 1.8, 5.4, 0.8, head_, 30, col, True)
    text(s, x + 0.3, 2.65, 5.4, 1.4, body, 22, WHITE)
    x += 6.15
text(s, 0.6, 4.45, 12.1, 0.6, "Working today on Kaspa testnet: real payments, real records.", 22, WHITE, True)
text(s, 0.6, 5.1, 12.1, 0.6, "Next: limits enforced by Kaspa itself, then mainnet after an audit.", 20, GREY)
text(s, 0.6, 5.85, 12.1, 0.7, "Thank you!", 30, TEAL, True)
foot(s, 6)

prs.save(os.path.join(D, "KASPED-Pitch-Short.pptx"))
print("saved")
