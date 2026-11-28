"""M5 sentiment: NewsItem batch -> SentimentScore.

Chain: Gemini 2.5 Flash (REST, structured JSON, key from env GEMINI_API_KEY, never logged)
-> local Ollama qwen2.5:1.5b (127.0.0.1:11434, inference only) -> keyword lexicon rules.
Default (llm=None or KASPA_MODE=mock) is deterministic rules, zero network.
Aggregate = time-decayed, confidence-weighted mean of per-item scores.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Optional

from . import netutil
from .contracts import Catalyst, NewsItem, SentimentScore

GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
OLLAMA_MODEL = "qwen2.5:1.5b"
HALF_LIFE_S = 6 * 3600
TIMEOUT = 10
CATALYSTS = ("listing", "hack", "upgrade", "macro", "partnership", "regulation", "other")
DEFAULT_CACHE = Path(__file__).resolve().parents[2] / "data" / "cache" / "sentiment"

POS = {"surge": 1, "rally": 1, "bullish": 1.5, "soar": 1, "gain": .7, "gains": .7, "adopt": .8, "adoption": .8,
       "upgrade": .8, "launch": .6, "launches": .6, "ships": .6, "listing": .9, "listed": .9, "partnership": .8,
       "record": .6, "breakout": 1, "approval": .8, "approved": .8, "growth": .6, "inflow": .7, "inflows": .7,
       "milestone": .6, "integration": .5, "etf": .5, "buy": .4, "rises": .6, "jumps": .8, "high": .3}
NEG = {"hack": -1.5, "hacked": -1.5, "exploit": -1.2, "drain": -1.2, "drains": -1.2, "plunge": -1.2, "plunges": -1.2,
       "crash": -1.3, "bearish": -1.5, "ban": -1, "lawsuit": -1, "sues": -.9, "fraud": -1.3, "scam": -1.3,
       "delist": -1.2, "delisted": -1.2, "outflow": -.7, "outflows": -.7, "dump": -1, "selloff": -1,
       "decline": -.7, "falls": -.7, "drops": -.7, "fear": -.6, "fud": -.8, "bug": -.6, "outage": -.7,
       "crackdown": -1, "sec": -.3, "liquidation": -.8, "liquidations": -.8}
CAT_WORDS: dict[str, tuple[str, ...]] = {
    "hack": ("hack", "hacked", "exploit", "drain", "drains", "breach", "stolen"),
    "listing": ("listing", "listed", "delist", "delisted", "lists"),
    "upgrade": ("upgrade", "hardfork", "fork", "release", "ships", "launch", "launches", "mainnet"),
    "partnership": ("partnership", "partners", "integration", "collaboration"),
    "regulation": ("sec", "regulation", "regulator", "ban", "lawsuit", "law", "compliance", "etf", "crackdown"),
    "macro": ("fed", "inflation", "rates", "cpi", "bitcoin", "btc", "market", "recession", "dollar"),
}
_WORD = re.compile(r"[a-z0-9]+")


_is_mock = netutil.is_mock


def _label(score: float) -> str:
    return "BULLISH" if score > 0.15 else "BEARISH" if score < -0.15 else "NEUTRAL"


def _clamp(x: Any, lo: float, hi: float, default: float = 0.0) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    if math.isnan(v):
        return default
    return max(lo, min(hi, v))


def _text(it: NewsItem) -> str:
    return f"{it.get('title', '')}. {it.get('summary', '')}"


# ---------------------------------------------------------------- rules
def rules_score_item(it: NewsItem) -> dict:
    words = _WORD.findall(_text(it).lower())
    total = 0.0
    hits = 0
    for w in words:
        v = POS.get(w, 0) + NEG.get(w, 0)
        if v:
            total += v
            hits += 1
    score = math.tanh(total / 2) if hits else 0.0
    best, best_n = "other", 0
    for cat, ws in CAT_WORDS.items():
        n = sum(1 for w in words if w in ws)
        if n > best_n:
            best, best_n = cat, n
    return {"id": it["id"], "score": score, "catalyst": best,
            "confidence": min(0.6, 0.2 + 0.1 * hits) if hits else 0.1}


# ---------------------------------------------------------------- LLM backends
def _prompt(items: list[NewsItem]) -> str:
    lines = [f'{i}|{it["id"]}|{it.get("title", "")[:200]}|{it.get("summary", "")[:200]}' for i, it in enumerate(items)]
    return ("Score each crypto news item for short-term impact on the KAS (Kaspa) price. Reply JSON only: "
            '{"items":[{"id":"<id>","score":-1..1,"catalyst":"listing|hack|upgrade|macro|partnership|regulation|other",'
            '"confidence":0..1}]}\nItems (index|id|title|summary):\n' + "\n".join(lines))


_RESP_SCHEMA = {"type": "OBJECT", "properties": {"items": {"type": "ARRAY", "items": {
    "type": "OBJECT", "properties": {
        "id": {"type": "STRING"}, "score": {"type": "NUMBER"},
        "catalyst": {"type": "STRING", "enum": list(CATALYSTS)}, "confidence": {"type": "NUMBER"}},
    "required": ["id", "score", "catalyst", "confidence"]}}}, "required": ["items"]}


def _parse(text: str, items: list[NewsItem]) -> list[dict]:
    m = re.search(r"\{.*\}", text, re.S)
    data = json.loads(m.group(0) if m else text)
    rows = data["items"] if isinstance(data, dict) else data
    ids = {it["id"] for it in items}
    out = {}
    for r in rows:
        if r.get("id") in ids:
            cat = r.get("catalyst") if r.get("catalyst") in CATALYSTS else "other"
            out[r["id"]] = {"id": r["id"], "score": _clamp(r.get("score"), -1, 1),
                            "catalyst": cat, "confidence": _clamp(r.get("confidence"), 0, 1, 0.5)}
    if not out:
        raise ValueError("no usable rows")
    return list(out.values())


def _client(http):
    if http is not None:
        return http, False
    import httpx
    return httpx.Client(timeout=TIMEOUT), True


def gemini_score(items: list[NewsItem], http=None, api_key: Optional[str] = None,
                 model: str = GEMINI_MODEL) -> list[dict]:
    key = api_key or os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise RuntimeError("GEMINI_API_KEY not set")
    body = {"contents": [{"parts": [{"text": _prompt(items)}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": _RESP_SCHEMA,
                                 "temperature": 0}}
    c, own = _client(http)
    try:
        r = c.post(GEMINI_URL.format(model=model), headers={"x-goog-api-key": key}, json=body, timeout=TIMEOUT)
        r.raise_for_status()
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:  # never leak key: re-raise with type only
        raise RuntimeError(f"gemini failed: {type(e).__name__}") from None
    finally:
        if own:
            c.close()
    return _parse(text, items)


def ollama_score(items: list[NewsItem], http=None, url: str = OLLAMA_URL, model: str = OLLAMA_MODEL) -> list[dict]:
    body = {"model": model, "stream": False, "format": "json", "options": {"temperature": 0},
            "messages": [{"role": "user", "content": _prompt(items)}]}
    c, own = _client(http)
    try:
        r = c.post(url, json=body, timeout=TIMEOUT)
        r.raise_for_status()
        text = r.json()["message"]["content"]
    finally:
        if own:
            c.close()
    return _parse(text, items)


# ---------------------------------------------------------------- cache
def _ckey(it: NewsItem) -> str:
    return it["id"] + "-" + hashlib.sha1(_text(it).encode()).hexdigest()[:8]


def _cache_get(d: Optional[Path], it: NewsItem) -> Optional[dict]:
    if not d:
        return None
    try:
        return json.loads((d / f"{_ckey(it)}.json").read_text())
    except Exception:
        return None


CACHE_MAX_FILES = 500
CACHE_MAX_AGE_S = 7 * 86400
LLM_BACKOFF_AFTER = 2             # consecutive all-backend failures before backing off
LLM_BACKOFF_S = 300.0
_llm_state = {"fails": 0, "until": 0.0}


def prune_cache(d: Path, max_files: int = CACHE_MAX_FILES, max_age_s: float = CACHE_MAX_AGE_S) -> int:
    """Delete cache files older than max_age_s, then the oldest beyond max_files. Returns number removed."""
    removed = 0
    try:
        files = sorted(((f.stat().st_mtime, f) for f in d.glob("*.json")), key=lambda x: x[0])
    except OSError:
        return 0
    now = time.time()
    keep = []
    for mt, f in files:
        if now - mt > max_age_s:
            try:
                f.unlink(); removed += 1
            except OSError:
                pass
        else:
            keep.append(f)
    for f in keep[:max(0, len(keep) - max_files)]:
        try:
            f.unlink(); removed += 1
        except OSError:
            pass
    return removed


def _cache_put(d: Optional[Path], it: NewsItem, row: dict) -> None:
    if not d:
        return
    try:
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{_ckey(it)}.json").write_text(json.dumps(row))
        prune_cache(d)
    except OSError:
        pass


# ---------------------------------------------------------------- aggregate
def decay_weight(age_s: float, half_life_s: float = HALF_LIFE_S) -> float:
    return 0.5 ** (max(0.0, age_s) / half_life_s)


def aggregate(items: list[NewsItem], rows: list[dict], now: Optional[int] = None,
              half_life_s: float = HALF_LIFE_S) -> SentimentScore:
    if not items or not rows:
        return {"score": 0.0, "label": "NEUTRAL", "catalyst": "other", "confidence": 0.0,
                "summary": "No news to score.", "source_ids": []}
    now = int(now if now is not None else time.time())
    by_id = {it["id"]: it for it in items}
    num = den = cw = 0.0
    cat_w: dict[str, float] = {}
    for r in rows:
        it = by_id.get(r["id"])
        if not it:
            continue
        w = decay_weight(now - it.get("published_ts", now), half_life_s) * max(r["confidence"], 0.05)
        num += w * r["score"]
        den += w
        cw += decay_weight(now - it.get("published_ts", now), half_life_s) * r["confidence"]
        if r["catalyst"] != "other":
            cat_w[r["catalyst"]] = cat_w.get(r["catalyst"], 0) + w * abs(r["score"])
    score = _clamp(num / den if den else 0.0, -1, 1)
    catalyst: Catalyst = max(cat_w, key=cat_w.get) if cat_w else "other"  # type: ignore[assignment]
    conf = _clamp(cw / len(rows), 0, 1)
    top = max((by_id[r["id"]] for r in rows if r["id"] in by_id),
              key=lambda i: abs(next(r["score"] for r in rows if r["id"] == i["id"])))
    summary = f"{_label(score).title()} ({score:+.2f}) over {len(rows)} items; top: {top.get('title', '')}"[:280]
    return {"score": round(score, 4), "label": _label(score), "catalyst": catalyst,  # type: ignore[typeddict-item]
            "confidence": round(conf, 4), "summary": summary, "source_ids": [r["id"] for r in rows]}


# ---------------------------------------------------------------- entry
def score_items(items: list[NewsItem], llm: Any = None, mock: Optional[bool] = None, http=None,
                now: Optional[int] = None, cache_dir: Any = None) -> SentimentScore:
    """llm: None -> rules; "auto"/True -> Gemini -> Ollama -> rules; callable(items)->rows -> custom backend.
    mock (or KASPA_MODE=mock with mock=None) forces rules. cache_dir: path, or None for default when LLM used."""
    items = list(items or [])[:50]
    if not items:
        return aggregate([], [], now)
    if llm is None or _is_mock(mock):
        return aggregate(items, [rules_score_item(i) for i in items], now)
    cdir = Path(cache_dir) if cache_dir else DEFAULT_CACHE
    rows: dict[str, dict] = {}
    todo = []
    for it in items:
        c = _cache_get(cdir, it)
        if c and c.get("id") == it["id"]:
            rows[it["id"]] = c
        else:
            todo.append(it)
    if todo:
        chain: list[Callable[[], list[dict]]]
        if callable(llm):
            chain = [lambda: _parse(json.dumps({"items": llm(todo)}), todo)]
        else:
            chain = []
            if os.environ.get("GEMINI_API_KEY"):
                chain.append(lambda: gemini_score(todo, http))
            chain.append(lambda: ollama_score(todo, http))
        got: list[dict] = []
        backoff = (not callable(llm)) and time.time() < _llm_state["until"]
        for step in ([] if backoff else chain):
            try:
                got = step()
                break
            except Exception:
                continue
        if not callable(llm) and not backoff:
            if got:
                _llm_state.update(fails=0, until=0.0)
            else:
                _llm_state["fails"] += 1
                if _llm_state["fails"] >= LLM_BACKOFF_AFTER:
                    _llm_state["until"] = time.time() + LLM_BACKOFF_S
        if not got:
            got = [rules_score_item(i) for i in todo]
        else:
            for it in todo:
                r = next((x for x in got if x["id"] == it["id"]), None)
                if r:
                    _cache_put(cdir, it, r)
                else:
                    got.append(rules_score_item(it))
        for r in got:
            rows[r["id"]] = r
    return aggregate(items, [rows[i["id"]] for i in items if i["id"] in rows], now)
