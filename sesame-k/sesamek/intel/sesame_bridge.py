"""SESAME bridge (M8): plug the external SESAME paper bot in later. Paper only, TN10 only, offline.

Strategy protocol: decide(features) -> FusedSignal-compatible dict.
  features = {"candles": [Candle], "sentiment": SentimentScore|None, "chain": ChainPulse|None,
              "whales": [WhaleEvent], "context": dict}
Loader: env SESAME_STRATEGY="pkg.module" or "pkg.module:Attr" (class, instance, factory or function),
else the built-in fused strategy. Bad external output never crashes: it degrades to HOLD.
CLI: python -m sesamek.intel.sesame_bridge --demo [--brief FILE|-]
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import time
from typing import Any, Optional, Protocol, runtime_checkable

from .contracts import DISCLAIMER, validate

ENV_VAR = "SESAME_STRATEGY"
_ACTIONS = ("BUY", "SELL", "HOLD")


@runtime_checkable
class Strategy(Protocol):
    name: str

    def decide(self, features: dict) -> dict: ...


def _clamp(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _momentum(candles: list[dict]) -> float:
    c = [float(x["c"]) for x in candles or []]
    if len(c) < 21:
        return 0.0
    fast, slow = sum(c[-5:]) / 5, sum(c[-20:]) / 20
    return _clamp((fast / slow - 1.0) * 50) if slow else 0.0


def _onchain(chain: Optional[dict], whales: Optional[list]) -> float:
    s = 0.0
    for w in whales or []:
        # exchange outflow / accumulation = mildly bullish, inflow = mildly bearish
        s += (1 if w.get("direction") == "out" else -1) * min(float(w.get("amount_kas", 0)) / 1e6, 0.5)
    return _clamp(s)


class FusedStrategy:
    """Built-in weighted, explainable rule: 0.5*momentum + 0.35*sentiment + 0.15*onchain."""
    name = "fused_builtin"
    W = (0.5, 0.35, 0.15)
    THRESH = 0.3

    def decide(self, features: dict) -> dict:
        sent = features.get("sentiment") or {}
        comp = {"momentum": round(_momentum(features.get("candles") or []), 4),
                "sentiment": round(_clamp(float(sent.get("score", 0.0))), 4),
                "onchain": round(_onchain(features.get("chain"), features.get("whales")), 4)}
        score = self.W[0] * comp["momentum"] + self.W[1] * comp["sentiment"] + self.W[2] * comp["onchain"]
        action = "BUY" if score > self.THRESH else "SELL" if score < -self.THRESH else "HOLD"
        return {"action": action, "confidence": round(min(1.0, abs(score) / 0.6), 4), "components": comp,
                "explanation": f"{self.W[0]}*mom+{self.W[1]}*sent+{self.W[2]}*chain={score:.3f} (thr {self.THRESH})"}


def normalize_signal(raw: Any, source: str = "external") -> dict:
    """Coerce an external decision into a valid FusedSignal; invalid -> HOLD with the reason."""
    try:
        if not isinstance(raw, dict):
            raise ValueError("decision is not a dict")
        action = str(raw.get("action", "")).upper()
        if action not in _ACTIONS:
            raise ValueError(f"bad action {raw.get('action')!r}")
        conf = float(raw.get("confidence", 0.0))
        if conf != conf:
            raise ValueError("confidence NaN")
        c = raw.get("components") or {}
        comp = {k: _clamp(float(c.get(k, 0.0))) for k in ("momentum", "sentiment", "onchain")}
        expl = str(raw.get("explanation") or raw.get("reason") or f"{source} decision")
        sig = {"action": action, "confidence": max(0.0, min(1.0, conf)), "components": comp, "explanation": expl}
    except (ValueError, TypeError) as e:
        sig = {"action": "HOLD", "confidence": 0.0,
               "components": {"momentum": 0.0, "sentiment": 0.0, "onchain": 0.0},
               "explanation": f"{source} invalid output ({e}); HOLD"}
    assert not validate("FusedSignal", sig)
    return sig


class _Guarded:
    """Wraps any strategy: exceptions and malformed output become HOLD, output is always a FusedSignal."""

    def __init__(self, inner: Any, label: str):
        self.inner, self.name = inner, getattr(inner, "name", label)

    def decide(self, features: dict) -> dict:
        try:
            return normalize_signal(self.inner.decide(features), self.name)
        except Exception as e:  # noqa: BLE001 - external code, never crash the paper loop
            return normalize_signal(None, f"{self.name} raised {type(e).__name__}")


class ContractAdapter:
    """Contract-form view (PHASE2_CONTRACTS): decide(candles, context)->{action, confidence, reason}."""

    def __init__(self, strategy: Strategy):
        self.strategy, self.name = strategy, getattr(strategy, "name", "sesame")

    def decide(self, candles: list, context: Optional[dict] = None) -> dict:
        ctx = context or {}
        sig = self.strategy.decide({"candles": candles, "sentiment": ctx.get("sentiment"), "chain": ctx.get("chain"),
                                    "whales": ctx.get("whales") or [], "context": ctx})
        return {"action": sig["action"], "confidence": sig["confidence"], "reason": sig["explanation"]}


def _resolve(spec: str) -> Any:
    mod_name, _, attr = spec.partition(":")
    mod = importlib.import_module(mod_name)
    obj = None
    for a in ([attr] if attr else ["Strategy", "STRATEGY", "get_strategy", "decide"]):
        if hasattr(mod, a):
            obj = getattr(mod, a)
            break
    if obj is None:
        raise ImportError(f"{spec}: no strategy attribute found")
    if not hasattr(obj, "decide") or isinstance(obj, type):
        if isinstance(obj, type) or attr == "get_strategy" or getattr(mod, "get_strategy", None) is obj:
            obj = obj()  # class or factory
        else:  # bare function decide(features)
            obj = type("FnStrategy", (), {"name": mod_name, "decide": staticmethod(obj)})()
    if not callable(getattr(obj, "decide", None)):
        raise TypeError(f"{spec}: object has no decide()")
    return obj


def load_strategy(spec: Optional[str] = None) -> Strategy:
    """External strategy from `spec` or env SESAME_STRATEGY, else built-in. Load errors fall back to built-in."""
    spec = spec if spec is not None else os.environ.get(ENV_VAR, "").strip()
    if not spec:
        return FusedStrategy()
    try:
        return _Guarded(_resolve(spec), spec)
    except Exception as e:  # noqa: BLE001
        print(f"[sesame_bridge] cannot load {spec!r} ({type(e).__name__}); using built-in", file=sys.stderr)
        return FusedStrategy()


def load_sesame(path: Optional[str] = None) -> ContractAdapter:
    return ContractAdapter(load_strategy(path))


def features_from_brief(brief: dict) -> dict:
    return {"candles": (brief.get("market") or {}).get("candles", []), "sentiment": brief.get("sentiment"),
            "chain": brief.get("chain"), "whales": brief.get("whales", []),
            "context": {"symbol": brief.get("symbol"), "mode": brief.get("mode"), "ts": brief.get("ts")}}


def _mock_brief(ts: int) -> dict:
    candles = [{"t": ts - (60 - i) * 3600, "o": 0.12 + i * 1e-4, "h": 0.121 + i * 1e-4, "l": 0.119 + i * 1e-4,
                "c": 0.12 + i * 1e-4, "v": 1500.0} for i in range(60)]
    sent = {"score": 0.82, "label": "BULLISH", "catalyst": "upgrade", "confidence": 0.7,
            "summary": "Upgrade news.", "source_ids": []}
    chain = {"hashrate": 1.2e18, "daa_score": 123456789, "difficulty": 3.4e15, "fee_estimate": 1.0,
             "price": candles[-1]["c"], "ts": ts, "network": "testnet-10"}
    last = candles[-1]["c"]
    market = {"exchange": "synthetic", "symbol": "KASUSDT", "interval": "1h", "candles": candles,
              "ticker": {"bid": last * 0.9999, "ask": last * 1.0001, "last": last, "spread_bps": 2.0},
              "ts": ts, "source": "synthetic"}
    return {"ts": ts, "symbol": "KASUSDT", "mode": "mock", "market": market, "chain": chain, "whales": [],
            "news": [], "sentiment": sent, "signal": FusedStrategy().decide({"candles": candles, "sentiment": sent}),
            "backtest": None, "disclaimer": DISCLAIMER}


def build_brief(mock: Optional[bool] = None) -> dict:
    """Glue: assemble a Brief from sibling modules when present, else self-contained mock data."""
    if mock is None:
        mock = os.environ.get("KASPA_MODE", "mock") == "mock"
    ts = int(time.time())
    if not mock:
        try:  # live glue only if every sibling exists; any failure -> mock (paper, offline-safe)
            from . import market_data, news, onchain, sentiment
            snap = market_data.fetch_market(mock=False)
            items = news.fetch_news(mock=False)[:10]
            sent = sentiment.score_items(items, mock=False)
            chain = onchain.fetch_chain_pulse(mock=False)
            whales = onchain.watch_whales(mock=False)
            brief = {"ts": ts, "symbol": snap["symbol"], "mode": "live", "market": snap, "chain": chain,
                     "whales": whales, "news": items, "sentiment": sent, "signal": None, "backtest": None,
                     "disclaimer": DISCLAIMER}
            brief["signal"] = load_strategy().decide(features_from_brief(brief))
            return brief
        except Exception as e:  # noqa: BLE001
            print(f"[sesame_bridge] live build failed ({type(e).__name__}); mock brief", file=sys.stderr)
    brief = _mock_brief(ts)
    brief["signal"] = load_strategy().decide(features_from_brief(brief))
    return brief


def paper_decision(brief: dict, strategy: Optional[Strategy] = None) -> dict:
    strat = strategy or load_strategy()
    sig = strat.decide(features_from_brief(brief))
    return {"strategy": getattr(strat, "name", "?"), "symbol": brief.get("symbol"), "action": sig["action"],
            "confidence": sig["confidence"], "explanation": sig["explanation"], "paper": True,
            "network": "testnet-10", "disclaimer": DISCLAIMER}


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m sesamek.intel.sesame_bridge")
    p.add_argument("--demo", action="store_true", help="print the paper decision for a /v1/brief response")
    p.add_argument("--brief", help="JSON file of a paid /v1/brief response, or - for stdin (default: mock brief)")
    a = p.parse_args(argv)
    if not a.demo:
        p.print_help()
        return 0
    if a.brief:
        raw = sys.stdin.read() if a.brief == "-" else open(a.brief, encoding="utf-8").read()
        brief = json.loads(raw)
        errs = validate("Brief", brief)
        if errs:
            print("invalid brief: " + "; ".join(errs[:5]), file=sys.stderr)
            return 2
    else:
        brief = build_brief(mock=True)
    print(json.dumps(paper_decision(brief), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
