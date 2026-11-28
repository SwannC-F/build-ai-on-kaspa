"""M6: explainable signal fusion. Weighted rule, no ML, no tuning (AGY review).

score = 0.5*momentum + 0.35*sentiment + 0.15*onchain, each component in [-1, 1].
BUY if score > 0.3, SELL if score < -0.3, else HOLD. confidence = |score| scaled so that
|score| >= 0.6 -> 1.0, and shrunk when the sentiment itself has low confidence.
`onchain` is the on-chain flag: net accumulation vs distribution of watched whale addresses
(+ fee-pressure proxy when no whale events). Paper only.
"""
from __future__ import annotations

from typing import Optional

from .backtest import FAST, SLOW, THRESH, W_CHAIN, W_MOM, W_SENT, _clamp, _momentum, _onchain
from .contracts import Candle, ChainPulse, FusedSignal, SentimentScore, WhaleEvent
from .onchain import onchain_score

WEIGHTS = {"momentum": W_MOM, "sentiment": W_SENT, "onchain": W_CHAIN}


def onchain_flag(chain: Optional[ChainPulse], whales: Optional[list[WhaleEvent]]) -> float:
    """-1..1: whale net flow when events exist, else the fee-pressure proxy."""
    if whales:
        return _clamp(onchain_score(chain, whales))
    return _onchain(chain)


def fuse(candles: list[Candle], sentiment: Optional[SentimentScore], chain: Optional[ChainPulse],
         whales: Optional[list[WhaleEvent]] = None) -> FusedSignal:
    mom = _momentum([c["c"] for c in candles or []])
    s_conf = float(sentiment.get("confidence", 1.0)) if sentiment else 0.0
    sent = _clamp(float(sentiment["score"]) * s_conf) if sentiment else 0.0
    onc = onchain_flag(chain, whales)
    score = W_MOM * mom + W_SENT * sent + W_CHAIN * onc
    action = "BUY" if score > THRESH else "SELL" if score < -THRESH else "HOLD"
    conf = min(1.0, abs(score) / 0.6)
    if sentiment and s_conf < 0.3:
        conf *= 0.7                       # weak sentiment evidence lowers confidence, not the action
    parts = [f"{W_MOM}*momentum({mom:+.2f}, SMA{FAST}/{SLOW})",
             f"{W_SENT}*sentiment({sent:+.2f}=score*confidence)", f"{W_CHAIN}*onchain({onc:+.2f})"]
    expl = (" + ".join(parts) + f" = {score:+.3f}; BUY > {THRESH}, SELL < -{THRESH} -> {action}")
    return {"action": action, "confidence": round(conf, 4),
            "components": {"momentum": round(mom, 4), "sentiment": round(sent, 4), "onchain": round(onc, 4)},
            "explanation": expl}


def to_decision(sig: FusedSignal) -> dict:
    """Map a FusedSignal onto the Strategy.decide() dict used by PaperBroker/Agent."""
    a = sig["action"]
    size = round(0.1 + 0.4 * sig["confidence"], 4) if a == "BUY" else (1.0 if a == "SELL" else 0.0)
    return {"action": a, "size_frac": size, "reason_code": "FUSED_" + a, "features": {**sig["components"],
            "confidence": sig["confidence"]}}


class FusedStrategy:
    """Strategy adapter: decide(candles, position, signals) with signals optionally holding
    'sentiment' / 'chain' / 'whales' (fed from the collectors)."""
    name = "fused_v1"

    def decide(self, candles, position, signals=None):
        sg = signals or {}
        sig = fuse(candles, sg.get("sentiment"), sg.get("chain"), sg.get("whales"))
        dec = to_decision(sig)
        q = position.get("qty", 0)
        if dec["action"] == "BUY" and q > 0:
            dec.update(action="HOLD", size_frac=0.0, reason_code="ALREADY_LONG")
        if dec["action"] == "SELL" and q == 0:
            dec.update(action="HOLD", size_frac=0.0, reason_code="FLAT")
        dec["explanation"] = sig["explanation"]
        return dec
