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
    """The agent alone: conversation, live budget and wallet, and the full event log (the site stays at /)."""
    return (HERE / "agent.html").read_text().replace("<!--MODE-->", "testnet-10" if MODE == "testnet" else "mock")


@app.get("/api/wallet")
async def wallet():
    return await agent_mod.wallet(MODE)


@app.post("/api/budget")
async def set_budget(request: Request):
    """{"budget_kas": 2, "max_per_item_kas": 0.5}: the agent's limits, clamped to 0.15 KAS (KIP-9) .. 50 KAS."""
    j = await request.json()
    try:
        limits = agent_mod.set_limits(j.get("budget_kas"), j.get("max_per_item_kas"))
    except (TypeError, ValueError):
        return JSONResponse({"error": "numbers expected"}, status_code=400)
    return {"budget_kas": limits["budget"], "max_per_item_kas": limits["per_item"]}


@app.get("/api/purchases")
async def purchases():
    return [{"txid": t, "file": v["url"].rsplit("/", 1)[-1], "price_kas": v["price_kas"], "sha256": v["sha256"],
             "verified": v["hash_ok"], "ts": v["ts"], "download": f"/api/purchase/{t}"}
            for t, v in sorted(agent_mod.PURCHASES.items(), key=lambda kv: -kv[1]["ts"])]


@app.get("/api/purchase/{txid}")
async def purchase(txid: str):
    """Download what the agent paid for. The file name says whether its hash was verified."""
    v = agent_mod.PURCHASES.get(txid)
    if not v:
        return JSONResponse({"error": "unknown purchase"}, status_code=404)
    name = re.sub(r"[^A-Za-z0-9._-]", "_", v["url"].rsplit("/", 1)[-1] or "content")
    if "markdown" in v["type"] and not name.endswith(".md"):
        name += ".md"
    prefix = "" if v["hash_ok"] else ("TAMPERED-" if v["hash_ok"] is False else "UNVERIFIED-")
    return Response(v["body"], media_type=v["type"], headers={
        "Content-Disposition": f'attachment; filename="{prefix}{name}"', "X-Content-SHA256": v["sha256"],
        "X-Kaspa-Txid": txid})


@app.post("/api/clear")
async def clear_chat():
    """New chat: the agent forgets the conversation, spending restarts at 0, the site serves genuine reports."""
    agent_mod.clear()
    STATE["tamper"] = False
    return {"ok": True}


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
