"""The demo agent: reads pages, pays for premium content with KAS when it is worth it, verifies what it bought.

Budget and hash checks are enforced in code, not left to the model: the model can ask to buy, the tool decides.
With GEMINI_API_KEY the agent is Gemini (function calling); without it a scripted agent drives the same tools."""
import hashlib
import json
import os
import re
import time

import httpx

from kaspa402 import Kaspa402Client
from kaspa402.client import PaymentError

LIMITS = {"per_item": float(os.environ.get("DEMO_MAX_PER_ITEM_KAS", 0.5)),   # changeable from the UI (/api/budget)
          "budget": float(os.environ.get("DEMO_BUDGET_KAS", 1.0))}
MIN_PRICE_KAS = 0.15     # below this, testnet rejects the payment (KIP-9 storage mass)
MAX_BUDGET_KAS = 50.0    # demo safety cap


def set_limits(budget=None, per_item=None):
    if budget is not None:
        LIMITS["budget"] = round(min(max(float(budget), MIN_PRICE_KAS), MAX_BUDGET_KAS), 4)
    if per_item is not None:
        LIMITS["per_item"] = round(min(max(float(per_item), MIN_PRICE_KAS), LIMITS["budget"]), 4)
    LIMITS["per_item"] = min(LIMITS["per_item"], LIMITS["budget"])
    return dict(LIMITS)
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
EXPLORER = "https://explorer-tn10.kaspa.org/txs/{}"
SPENT = {"kas": 0.0}

SYSTEM_PROMPT = """You are a research assistant that can pay for content by itself, in KAS on Kaspa testnet-10.

How you work:
- You can read any public website with read_page (give a full https:// URL). The demo research site
  "DAG Weekly" is at {base}/ and sells premium reports.
- Premium content answers HTTP 402 Payment Required with a price. To get it, call buy with its URL. buy works on
  any site that accepts x402 payments on Kaspa testnet-10; on other sites, say that it cannot be paid in KAS.
- Spending rules, enforced by the buy tool: at most {per_item} KAS per item, {budget} KAS in total.
  Always call buy when the user wants premium content, even if it looks expensive: the tool decides and refuses
  what is over budget. If it refuses, do not try to get around it: tell the user the price and the reason.
- Every purchase returns hash_ok. If hash_ok is false, the content is not what the site announced:
  do not use it, say so plainly, and give the transaction link so the user can dispute it. If hash_ok is null,
  the site publishes no hash: say the content could not be verified.
- You remember the conversation so far; use it for follow-up questions.
- When you used paid content, end your answer with the price, the transaction link, and "content verified" or not.
- Answer in the user's language, briefly. Never invent figures that are not in what you read."""


def _prompt(base):
    return (SYSTEM_PROMPT.replace("{base}", base).replace("{per_item}", f"{LIMITS['per_item']:g}")
            .replace("{budget}", f"{LIMITS['budget']:g}"))


PURCHASES: dict = {}   # txid -> {"url", "body", "sha256", "hash_ok", "price_kas", "ts"}: what the agent bought
HISTORY: list = []     # [{"role": "user"|"assistant", "content": str}], last turns only
MAX_HISTORY = 12


def reset_budget():
    SPENT["kas"] = 0.0


def clear():
    """New chat: forget the conversation and the spending of this session (limits are kept)."""
    HISTORY.clear()
    SPENT["kas"] = 0.0


def _remember(user, answer):
    HISTORY.extend([{"role": "user", "content": user}, {"role": "assistant", "content": answer[:3000]}])
    del HISTORY[:-MAX_HISTORY]


def _public_url(url):
    """True for http(s) URLs on public hosts. Local and private addresses are refused (the agent runs on a laptop)."""
    import ipaddress
    import socket
    from urllib.parse import urlparse
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    try:
        infos = socket.getaddrinfo(u.hostname, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return True


def _step(steps, kind, text, link=None, **detail):
    steps.append({"t": round(time.time(), 3), "kind": kind, "text": text, **({"link": link} if link else {}),
                  **({"detail": detail} if detail else {})})


def _strip_html(html: str) -> str:
    links = re.findall(r'<a[^>]*href="([^"]+)"[^>]*>', html)
    text = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", html)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:3000] + "\nLinks: " + ", ".join(dict.fromkeys(links))


class Tools:
    def __init__(self, base, mode, steps):
        self.base, self.mode, self.steps = base.rstrip("/"), mode, steps

    def _abs(self, url):
        url = url.strip()
        return url if url.startswith("http") else self.base + "/" + url.lstrip("/")

    async def read_page(self, url: str) -> dict:
        url = self._abs(url)
        if not (url.startswith(self.base) or _public_url(url)):
            _step(self.steps, "error", f"Blocked: {url} is not a public website")
            return {"error": "only public websites (and the demo site) can be read"}
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=True,
                                         headers={"User-Agent": "SESAME-K demo agent (hackathon)"}) as h:
                r = await h.get(url)
        except httpx.HTTPError as e:
            _step(self.steps, "error", f"Could not open {url}: {type(e).__name__}")
            return {"error": f"could not open the page ({type(e).__name__})"}
        if r.status_code == 402 and "accepts" in r.text[:2000]:
            acc = r.json()["accepts"][0]
            _step(self.steps, "402", f"402 Payment Required: {acc['amountKAS']} KAS", None,
                  url=url.replace(self.base, ''), pay_to=acc["payTo"], request_id=acc["extra"]["request_id"])
            return {"status": 402, "price_kas": float(acc["amountKAS"]), "note": "premium: call buy to pay for it"}
        _step(self.steps, "read", f"Read {url.replace(self.base, '') or '/'}", http=r.status_code, bytes=len(r.content))
        body = r.text
        is_html = "html" in r.headers.get("content-type", "") or "<html" in body[:500].lower()
        return {"status": r.status_code, "content": _strip_html(body) if is_html else body[:4000]}

    async def buy(self, url: str) -> dict:
        url = self._abs(url)
        if not (url.startswith(self.base) or _public_url(url)):
            return {"error": "only public websites (and the demo site) can be paid"}
        cat = {}
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as h:
            r = await h.get(url)
            if url.startswith(self.base):
                cat = {c["url"]: c for c in (await h.get(self.base + "/premium/catalog.json")).json()}
        if r.status_code != 402:
            return {"error": f"not a paid item (HTTP {r.status_code}): nothing to pay"}
        try:
            acc = r.json()["accepts"][0]
            assert acc.get("network") == "kaspa-testnet-10"
        except (ValueError, KeyError, IndexError, AssertionError):
            _step(self.steps, "refuse", "This site asks for a payment, but not in KAS on Kaspa testnet-10")
            return {"bought": False, "reason": "the site's paywall does not accept KAS on Kaspa testnet-10"}
        price = float(acc["amountKAS"])
        _step(self.steps, "402", f"402 Payment Required: {price:g} KAS for {url.replace(self.base, '')}",
              pay_to=acc["payTo"], request_id=acc["extra"]["request_id"], network=acc["network"],
              expires_at=acc["extra"].get("expires_at"))
        per_item, budget = LIMITS["per_item"], LIMITS["budget"]
        _step(self.steps, "policy", "Budget check", price_kas=price, max_per_item_kas=per_item,
              spent_kas=round(SPENT["kas"], 4), budget_kas=budget)
        if price > per_item or SPENT["kas"] + price > budget + 1e-9:
            why = (f"price {price:g} KAS is above the {per_item:g} KAS per-item limit" if price > per_item
                   else f"would exceed the {budget:g} KAS budget ({SPENT['kas']:g} KAS already spent)")
            _step(self.steps, "refuse", f"Refused to pay: {why}")
            return {"bought": False, "reason": why, "price_kas": price}
        client = (Kaspa402Client.from_env(env_path=os.environ["DEMO_WALLET_ENV"], max_price_kas=per_item)
                  if self.mode == "testnet" else Kaspa402Client.mock(self.base, max_price_kas=per_item))
        _step(self.steps, "pay", f"Paying {price:g} KAS on Kaspa {'testnet-10' if self.mode == 'testnet' else '(mock)'}…")
        try:
            async with client as c:
                r2 = await c.get(url)
                p = c.payments[-1]
        except PaymentError as e:
            _step(self.steps, "error", f"Payment failed: {e}")
            return {"bought": False, "reason": f"payment failed: {e}"}
        SPENT["kas"] += price
        link = EXPLORER.format(p["txid"]) if self.mode == "testnet" else None
        _step(self.steps, "paid", f"Paid · tx {p['txid'][:12]}… · unlocked in {p['unlock_ms'] / 1000:.1f} s", link,
              txid=p["txid"], sign_and_submit_ms=p["pay_ms"], unlock_ms=p["unlock_ms"], retries=p["tries"],
              request_id=p["request_id"], spent_total_kas=round(SPENT["kas"], 4))
        got = hashlib.sha256(r2.content).hexdigest()
        expected = cat.get(url, {}).get("sha256")
        if expected is None:
            ok = None
            _step(self.steps, "hash-none", "This site publishes no hash: content received but not verifiable",
                  received_sha256=got, bytes=len(r2.content))
        else:
            ok = got == expected
            _step(self.steps, "hash-ok" if ok else "hash-bad",
                  "Content matches the hash the site announced" if ok
                  else "Content does NOT match the announced hash: tampered",
                  expected_sha256=expected, received_sha256=got, bytes=len(r2.content))
        PURCHASES[p["txid"]] = {"url": url, "body": r2.content, "sha256": got, "hash_ok": ok, "price_kas": price,
                                "ts": int(time.time()), "type": r2.headers.get("content-type", "application/octet-stream")}
        _step(self.steps, "file", "Saved: you can download what was bought", f"/api/purchase/{p['txid']}",
              file=url.rsplit("/", 1)[-1] or "content", sha256=got, verified=ok)
        out = {"bought": True, "price_kas": price, "txid": p["txid"], "tx_link": link, "hash_ok": ok,
               "spent_total_kas": round(SPENT["kas"], 4)}
        if ok is not False:
            out["content"] = r2.text[:4000]
        else:   # tampered: the content is withheld from the model, so it cannot repeat it
            out["content_withheld"] = "content does not match the announced hash; not passed on"
        return out


DECLS = [
    {"name": "read_page", "description": "Read a page of the research site. Premium pages answer 402 with a price.",
     "parameters": {"type": "OBJECT", "properties": {"url": {"type": "STRING"}}, "required": ["url"]}},
    {"name": "buy", "description": "Pay for a premium /premium/ URL in KAS and get its content. Enforces the budget "
                                   "and checks the content hash against the site's catalogue.",
     "parameters": {"type": "OBJECT", "properties": {"url": {"type": "STRING"}}, "required": ["url"]}},
]


async def _gemini_agent(msg, tools, key):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                for m in HISTORY] + [{"role": "user", "parts": [{"text": msg}]}]
    sys_prompt = _prompt(tools.base)
    async with httpx.AsyncClient(timeout=60) as h:
        for _ in range(8):
            r = await h.post(url, headers={"x-goog-api-key": key}, json={
                "systemInstruction": {"parts": [{"text": sys_prompt}]}, "contents": contents,
                "tools": [{"functionDeclarations": DECLS}]})
            r.raise_for_status()
            cand = r.json()["candidates"][0]["content"]
            _step(tools.steps, "llm", "Model → " + (", ".join(p["functionCall"]["name"] for p in cand.get("parts", []) if "functionCall" in p) or "final answer"), model=GEMINI_MODEL)
            contents.append(cand)
            calls = [p["functionCall"] for p in cand.get("parts", []) if "functionCall" in p]
            if not calls:
                return "".join(p.get("text", "") for p in cand.get("parts", [])).strip()
            responses = []
            for call in calls:
                fn = getattr(tools, call["name"], None)
                out = await fn(**call.get("args", {})) if fn else {"error": "unknown tool"}
                responses.append({"functionResponse": {"name": call["name"], "response": out}})
            contents.append({"role": "user", "parts": responses})
    return "I stopped after too many steps."


def _openai_config():
    """OpenAI-compatible endpoint (Featherless, OpenRouter, OpenAI...). From env, or from the .env file at
    DEMO_LLM_ENV (read here, never printed): LLM_BASE_URL, LLM_API_KEY (or FEATHERLESS_API_KEY), LLM_MODEL."""
    env = dict(os.environ)
    path = os.environ.get("DEMO_LLM_ENV")
    if path and os.path.isfile(path):
        for k, v in re.findall(r"^([A-Z_]+)=(.*)$", open(path, encoding="utf-8").read(), re.M):
            env.setdefault(k, v.strip().strip('"'))
    key = env.get("LLM_API_KEY") or env.get("FEATHERLESS_API_KEY")
    if not key:
        return None
    return {"base": env.get("LLM_BASE_URL", "https://api.featherless.ai/v1").rstrip("/"), "key": key,
            "model": env.get("LLM_MODEL") or env.get("FEATHERLESS_MODEL") or "zai-org/GLM-5.2"}


async def _openai_agent(msg, tools, cfg):
    fns = [{"type": "function", "function": {"name": d["name"], "description": d["description"],
                                              "parameters": {"type": "object", "properties": {"url": {"type": "string"}},
                                                             "required": ["url"]}}} for d in DECLS]
    messages = [{"role": "system", "content": _prompt(tools.base)}, *HISTORY, {"role": "user", "content": msg}]
    async with httpx.AsyncClient(timeout=120) as h:
        for _ in range(8):
            t_llm = time.time()
            r = await h.post(cfg["base"] + "/chat/completions", headers={"Authorization": f"Bearer {cfg['key']}"},
                             json={"model": cfg["model"], "messages": messages, "tools": fns, "max_tokens": 900})
            r.raise_for_status()
            j = r.json()
            m = j["choices"][0]["message"]
            calls = m.get("tool_calls") or []
            u = j.get("usage") or {}
            _step(tools.steps, "llm", f"Model → {', '.join(c['function']['name'] + '(' + c['function'].get('arguments', '') + ')' for c in calls) or 'final answer'}",
                  model=cfg["model"], latency_ms=int((time.time() - t_llm) * 1000),
                  prompt_tokens=u.get("prompt_tokens"), completion_tokens=u.get("completion_tokens"))
            messages.append({"role": "assistant", "content": m.get("content") or "", **({"tool_calls": calls} if calls else {})})
            if not calls:
                return re.sub(r"<think>[\s\S]*?</think>", "", m.get("content") or "").strip()
            for call in calls:
                fn = getattr(tools, call["function"]["name"], None)
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                except ValueError:
                    args = {}
                out = await fn(**args) if fn else {"error": "unknown tool"}
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(out)[:6000]})
    return "I stopped after too many steps."


async def _scripted_agent(msg, tools):
    """Same tools, fixed reasoning: used when no Gemini key is configured (labelled as such in the UI)."""
    await tools.read_page("/")
    m = msg.lower()
    slug = ("institutional-flows-2027" if any(w in m for w in ("institution", "flow", "outlook", "5 kas"))
            else "dagknight-explained" if "dagknight" in m or "consensus" in m else "dag-throughput-q4")
    res = await tools.buy(f"/premium/{slug}")
    if not res.get("bought"):
        return f"I did not buy it: {res.get('reason')}."
    if not res["hash_ok"]:
        return ("I paid, but the content does not match the hash the site announced, so I won't use it. "
                f"Transaction: {res['tx_link'] or res['txid']}")
    bullets = [l.strip() for l in res["content"].splitlines() if re.match(r"^\d\.|^- ", l.strip())][:4]
    return ("Here is what the premium report says:\n" + "\n".join(bullets) +
            f"\n\nPaid {res['price_kas']:g} KAS · {res['tx_link'] or res['txid']} · content verified")


async def wallet(mode):
    """Buyer wallet for the UI: address and live balance (testnet REST), plus the agent budget. Never the key."""
    out = {"mode": mode, "budget_kas": LIMITS["budget"], "max_per_item_kas": LIMITS["per_item"], "spent_kas": round(SPENT["kas"], 4)}
    path = os.environ.get("DEMO_WALLET_ENV")
    if mode == "testnet" and path and os.path.isfile(path):
        addr = dict(re.findall(r"^([A-Z_]+)=(.*)$", open(path).read(), re.M)).get("AGENT_ADDR", "")
        out["address"] = addr
        try:
            async with httpx.AsyncClient(timeout=8) as h:
                r = await h.get(f"https://api-tn10.kaspa.org/addresses/{addr}/balance")
            out["balance_kas"] = int(r.json()["balance"]) / 1e8
        except Exception:
            out["balance_kas"] = None
        out["explorer"] = f"https://explorer-tn10.kaspa.org/addresses/{addr}"
    return out


async def run(msg, *, base, mode):
    steps = []
    tools = Tools(base, mode, steps)
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    oai = None if key else _openai_config()
    t0 = time.time()
    try:
        if key:
            answer, who = await _gemini_agent(msg, tools, key), f"Gemini ({GEMINI_MODEL})"
        elif oai:
            answer, who = await _openai_agent(msg, tools, oai), oai["model"]
        else:
            answer, who = await _scripted_agent(msg, tools), "scripted agent (no Gemini key)"
    except httpx.HTTPError as e:
        answer, who = f"The model call failed ({type(e).__name__}). Check the LLM key.", "error"
    if who != "error":
        _remember(msg, answer)
    return {"memory_turns": len(HISTORY) // 2,"answer": answer, "steps": steps, "agent": who, "spent_kas": round(SPENT["kas"], 4),
            "budget_kas": LIMITS["budget"], "max_per_item_kas": LIMITS["per_item"], "seconds": round(time.time() - t0, 1)}
