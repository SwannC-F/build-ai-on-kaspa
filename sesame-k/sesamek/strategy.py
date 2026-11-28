"""Trivial, deterministic strategy: 5/20 MA cross with optional paid-signal filters.
Swappable: any class with decide(candles, position, signals)->dict (SESAME later)."""


def sma(xs, n):
    w = xs[-n:]
    return sum(w) / len(w)


class MACross:
    name = "ma_cross_5_20"

    def __init__(self, fast=5, slow=20, size=0.25, imb_veto=-0.2, vol_high=0.004):
        self.fast, self.slow, self.size = fast, slow, size
        self.imb_veto, self.vol_high = imb_veto, vol_high

    def decide(self, candles, position, signals=None):
        signals = signals or {}
        c = [x["c"] for x in candles]
        if len(c) < self.slow + 1:
            return {"action": "HOLD", "size_frac": 0.0, "reason_code": "WARMUP", "features": {}}
        f, s = sma(c, self.fast), sma(c, self.slow)
        pf, ps = sma(c[:-1], self.fast), sma(c[:-1], self.slow)
        feats = {"sma_fast": round(f, 8), "sma_slow": round(s, 8), "price": c[-1]}
        action, reason = "HOLD", "NO_CROSS"
        if pf <= ps and f > s:
            action, reason = "BUY", "GOLDEN_CROSS"
        elif pf >= ps and f < s:
            action, reason = "SELL", "DEATH_CROSS"
        elif f > s and position.get("qty", 0) == 0:
            action, reason = "BUY", "TREND_UP_FLAT"
        elif f < s and position.get("qty", 0) > 0:
            action, reason = "SELL", "TREND_DOWN_LONG"
        size = self.size
        ob = signals.get("orderbook")
        if ob is not None:
            feats["imbalance"] = round(ob["imbalance"], 4)
            if action == "BUY" and ob["imbalance"] < self.imb_veto:
                action, reason = "HOLD", "ORDERBOOK_VETO"
        vo = signals.get("volatility")
        if vo is not None:
            feats["vol"] = round(vo["vol"], 6)
            if vo["vol"] > self.vol_high:
                size /= 2
        if action == "BUY" and position.get("qty", 0) > 0:
            action, reason = "HOLD", "ALREADY_LONG"
        if action == "SELL" and position.get("qty", 0) == 0:
            action, reason = "HOLD", "FLAT"
        return {"action": action, "size_frac": size if action == "BUY" else (1.0 if action == "SELL" else 0.0),
                "reason_code": reason, "features": feats}
