"""LLM layer. Gemini (on-stage path) -> Ollama -> rules. LLM never touches the deterministic decision hash path
except that the *choice of which signals to buy* is recorded in the decision."""
import json
import re
import time

import httpx

CATALOG = {
    "ticker": {"price_kas": 0.0, "what": "last price and 20m change (free)"},
    "orderbook": {"what": "buy/sell volume imbalance, vetoes weak BUYs"},
    "volatility": {"what": "1m volatility and z-score, halves size when high"},
}


def rules_choose(ctx):
    """ctx: ticker, budget_left_kas, prices{name:kas}, position_qty. ~10 lines fallback."""
    buy, left = [], ctx["budget_left_kas"]
    for name in ("orderbook", "volatility"):
        p = ctx["prices"][name]
        if p > left:
            continue
        if name == "volatility" and abs(ctx["ticker"].get("change_20", 0)) < 0.002 and ctx["position_qty"] == 0:
            continue  # calm market, flat: skip the pricier signal
        buy.append(name)
        left -= p
    return buy, "rules: buy affordable signals, skip volatility when calm and flat"


def rules_explain(dec):
    if dec.get("explanation"):
        return f"{dec['action']} ({dec['reason_code']}): {dec['explanation']} Paper trade only, not financial advice."
    f = dec["features"]
    return (f"{dec['action']} ({dec['reason_code']}): fast MA {f.get('sma_fast')} vs slow MA {f.get('sma_slow')}. "
            f"Paper trade only, not financial advice.")


def _extract_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0)) if m else {}


class LLM:
    def __init__(self, s):
        self.s = s
        self.last_provider = "rules"
        self._down = {}                      # provider -> monotonic time until which it is skipped (circuit breaker)

    def _order(self):
        if self.s.llm == "rules":
            return []
        if self.s.llm in ("gemini", "ollama"):
            return [self.s.llm]
        return (["gemini"] if self.s.gemini_key else []) + ["ollama"]

    async def _gemini(self, prompt, as_json):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.s.gemini_model}:generateContent"
        body = {"contents": [{"parts": [{"text": prompt}]}]}
        if as_json:
            body["generationConfig"] = {"responseMimeType": "application/json"}
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(url, headers={"x-goog-api-key": self.s.gemini_key}, json=body)
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]

    async def _ollama(self, prompt, as_json):
        body = {"model": self.s.ollama_model, "prompt": prompt, "stream": False,
                "options": {"num_predict": 120}}
        if as_json:
            body["format"] = "json"
        async with httpx.AsyncClient(timeout=3) as c:
            r = await c.post(f"{self.s.ollama_url}/api/generate", json=body)
        r.raise_for_status()
        return r.json()["response"]

    BREAKER_S = 60.0                         # after one failure/timeout a provider is skipped for this long

    async def _ask(self, prompt, as_json):
        for prov in self._order():
            if self._down.get(prov, 0) > time.monotonic():
                continue
            try:
                text = await (self._gemini if prov == "gemini" else self._ollama)(prompt, as_json)
                self.last_provider = prov
                return text
            except Exception:
                self._down[prov] = time.monotonic() + self.BREAKER_S
                continue
        return None

    async def choose(self, ctx):
        """Agentic ROI: decide which paid signals are worth their KAS price. Returns (names, reason, provider)."""
        prompt = (
            "You are a trading agent with a KAS budget. Decide which paid signals to buy this cycle.\n"
            f"Catalog and prices (KAS): {json.dumps(ctx['prices'])}. Signals: orderbook=volume imbalance, volatility=1m vol.\n"
            f"Budget left this hour: {ctx['budget_left_kas']} KAS. Ticker: {json.dumps(ctx['ticker'])}. "
            f"Open position qty: {ctx['position_qty']}.\n"
            f"Economic gate (computed, binding): {json.dumps({n: {k: g[k] for k in ('decision', 'reason_code', 'ev_kas', 'cost_kas')} for n, g in ctx.get('econ', {}).items()})}. "
            "You may only drop signals the gate marks BUY; you can never add one the gate marks SKIP, nor exceed the budget.\n"
            'Reply JSON only: {"buy": ["orderbook"|"volatility", ...], "reason": "one short sentence"}')
        text = await self._ask(prompt, True)
        if text:
            try:
                j = _extract_json(text)
                names = [n for n in j.get("buy", []) if n in ctx["prices"]]
                total = sum(ctx["prices"][n] for n in names)
                if total <= ctx["budget_left_kas"]:
                    return names, str(j.get("reason", ""))[:200], self.last_provider
            except Exception:
                pass
        names, reason = rules_choose(ctx)
        self.last_provider = "rules"
        return names, reason, "rules"

    async def explain(self, dec):
        prompt = ("Explain this paper-trading decision in 2 short sentences, no financial advice: "
                  + json.dumps({k: dec[k] for k in ("action", "reason_code", "features")}))
        text = await self._ask(prompt, False)
        if text:
            return text.strip()[:400], self.last_provider
        self.last_provider = "rules"
        return rules_explain(dec), "rules"

    async def explain_brief(self, signal, sentiment):
        """Explanation attached to a paid /v1/brief. Gemini when configured, else the deterministic fused explanation."""
        base = signal["explanation"]
        sent = (sentiment or {}).get("summary", "")
        prompt = ("In 2 short sentences explain this paper-trading signal for a trader, no financial advice. "
                  + json.dumps({"action": signal["action"], "confidence": signal["confidence"],
                                "components": signal["components"], "rule": base, "news": sent[:200]}))
        text = await self._ask(prompt, False)
        if text:
            return {"text": text.strip()[:400], "provider": self.last_provider}
        self.last_provider = "rules"
        return {"text": base, "provider": "rules"}
