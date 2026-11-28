"""SESAME-K agent demo: a fictional research site with an AI paywall, and a chat with an agent that pays for it.

    GET  /                      the fictional site "DAG Weekly" (humans)
    GET  /premium/catalog.json  free: every premium report with its price and SHA-256
    GET  /premium/{slug}        paid with kaspa402: 402 -> pay KAS -> the report (markdown)
    GET  /demo                  split screen: the site on the left, the agent chat on the right
    GET  /chat                  the agent chat alone (the site stays at /)
    POST /api/chat              {"message": "..."} -> {"answer", "steps", "agent"}
    POST /api/tamper            {"on": true|false} serve a modified report to show the hash check failing

Run: uvicorn demo_chat.app:app --port 8430
  DEMO_MODE=mock (default) or testnet. Testnet needs DEMO_PAY_TO (kaspatest: address that receives payments)
  and DEMO_WALLET_ENV (path to the buyer wallet's .env: KASPA_MODE=testnet, KASPA_PRIVKEY, AGENT_ADDR).
  GEMINI_API_KEY enables the Gemini agent; without it a scripted agent runs the same tools. TESTNET ONLY."""
import hashlib
import os
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from kaspa402 import Paywall

from . import agent as agent_mod

HERE = Path(__file__).resolve().parent
MODE = os.environ.get("DEMO_MODE", "mock").lower()
PORT = int(os.environ.get("DEMO_PORT", 8430))
BASE = os.environ.get("DEMO_BASE", f"http://127.0.0.1:{PORT}")

REPORTS = {   # slug -> (title, price in KAS, teaser)
    "dag-throughput-q4": ("DAG Throughput Report, Q4 2026", 0.2,
                          "Inclusion times, fees and the rise of agent micropayments over the quarter."),
    "dagknight-explained": ("DAGKnight, explained in five minutes", 0.2,
                            "What adaptive consensus changes, in plain words."),
    "institutional-flows-2027": ("Institutional Flows Outlook 2027", 5.0,
                                 "Our 40-page premium outlook on fund flows into proof-of-work assets."),
}
STATE = {"tamper": False}

app = FastAPI(title="SESAME-K agent demo")
if MODE == "testnet":
    pay = Paywall(app, mode="testnet", pay_to=os.environ["DEMO_PAY_TO"])
else:
    pay = Paywall(app, mode="mock")


def report_bytes(slug: str) -> bytes:
    return (HERE / "reports" / f"{slug}.md").read_bytes()


def catalog() -> list[dict]:
    return [{"slug": s, "title": t, "price_kas": p, "teaser": teaser, "url": f"{BASE}/premium/{s}",
             "sha256": hashlib.sha256(report_bytes(s)).hexdigest()} for s, (t, p, teaser) in REPORTS.items()]


@app.get("/premium/catalog.json")
async def premium_catalog():
    return catalog()


def _make_route(slug: str, price: float):
    @pay(price_kas=price)
    async def handler():
        body = report_bytes(slug)
        if STATE["tamper"] and slug == "dag-throughput-q4":
            body = body.replace(b"1.1 s", b"0.1 s").replace(b"+340%", b"+3400%")
        return Response(body, media_type="text/markdown; charset=utf-8")
    handler.__name__ = f"premium_{slug.replace('-', '_')}"
    app.get(f"/premium/{slug}")(handler)


for _slug, (_title, _price, _teaser) in REPORTS.items():
    _make_route(_slug, _price)


@app.get("/", response_class=HTMLResponse)
async def site():
    html = (HERE / "site.html").read_text()
    cards = "\n".join(
        f'<article class="report"><span class="tag">Premium · {p:g} KAS</span><h3>{t}</h3><p>{teaser}</p>'
        f'<a class="agent-link" href="/premium/{s}" rel="payment">/premium/{s}</a></article>'
        for s, (t, p, teaser) in REPORTS.items())
    return html.replace("<!--REPORTS-->", cards).replace("<!--MODE-->", "testnet-10" if MODE == "testnet" else "mock")


@app.get("/demo", response_class=HTMLResponse)
async def demo():
    return (HERE / "chat.html").read_text().replace("<!--MODE-->", "testnet-10" if MODE == "testnet" else "mock")


@app.get("/chat", response_class=HTMLResponse)
async def chat_only():
    """The agent chat alone, full width (open the site at / in another window)."""
    html = (HERE / "chat.html").read_text().replace("<!--MODE-->", "testnet-10" if MODE == "testnet" else "mock")
    html = re.sub(r'<div class="site">[\s\S]*?</div>\s*', "", html, count=1)
    return html.replace("</style>", ".split { grid-template-columns: 1fr; max-width: 860px; width: 100%; margin: 0 auto; }"
                                      " .chat { border-left: 1px solid var(--line); border-right: 1px solid var(--line); }</style>")


@app.post("/api/tamper")
async def tamper(request: Request):
    STATE["tamper"] = bool((await request.json()).get("on"))
    return {"tamper": STATE["tamper"]}


@app.post("/api/chat")
async def chat(request: Request):
    msg = str((await request.json()).get("message", ""))[:2000]
    if not msg.strip():
        return JSONResponse({"error": "empty message"}, status_code=400)
    return await agent_mod.run(msg, base=BASE, mode=MODE)


@app.post("/api/reset")
async def reset():
    agent_mod.reset_budget()
    STATE["tamper"] = False
    return {"ok": True}
