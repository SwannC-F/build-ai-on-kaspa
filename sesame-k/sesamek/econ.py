"""Economic gate: the agent only pays for a signal when it is worth its price.

    notional_kas = cash * size_frac / price_usd          (paper position the signal could move, in KAS)
    move         = vol_1m * sqrt(HORIZON_MIN)            (expected 1-sigma move over the holding horizon)
    edge         = move * SKILL[name] * (0.5 + conf) * novelty
    EV (KAS)     = notional_kas * edge
    cost (KAS)   = signal price + measured fee (~0.002)
    BUY  iff  EV > cost * margin (default 1.5)  and  cost <= hourly budget left, else SKIP with a reason code.

Order of checks: skip_budget, skip_redundant, skip_flat_market, skip_ev_below_cost. Pure functions, no I/O: the
result goes into the hashed decision, so skipped purchases are anchored like any other decision."""
import math

HORIZON_MIN = 30.0
REFRESH_S = 600.0                      # novelty reaches ~63 % after 10 minutes without buying that signal
SKILL = {"orderbook": 0.010, "volatility": 0.010, "sentiment": 0.015, "brief": 0.020, "funding": 0.015}
DEFAULT_SKILL = 0.010
FRESH_NEWS_MULT = 3.0                  # a headline younger than 10 min makes the brief far more valuable
REASONS = ("skip_ev_below_cost", "skip_redundant", "skip_budget", "skip_flat_market")


def fr(x, nd=2):
    return f"{x:.{nd}f}".replace(".", ",")


def confidence_prior(ticker=None):
    """Prior confidence before buying: a moving market (|change_20|) makes any signal more actionable."""
    ch = abs((ticker or {}).get("change_20", 0.0) or 0.0)
    return round(min(0.9, 0.5 + min(0.4, ch * 40)), 4)


def notional_kas(position, price_usd, size_frac=0.25):
    """Paper notional in KAS: what the next BUY would put at risk (or the open position if already long)."""
    price = price_usd if price_usd and price_usd > 0 else 1.0
    q = position.get("qty", 0.0) or 0.0
    usd = q * price if q > 0 else (position.get("cash", 0.0) or 0.0) * size_frac
    return usd / price


def evaluate(name, price_kas, *, vol, conf, notional, budget_left_kas, age_s=None, fee_kas=0.002, margin=1.5,
             redundant_min=3.0, flat_vol=0.0004, fresh_news=False):
    cost = price_kas + fee_kas
    novelty = 1.0 if age_s is None else 1.0 - math.exp(-max(age_s, 0.0) / REFRESH_S)
    edge = vol * math.sqrt(HORIZON_MIN) * SKILL.get(name, DEFAULT_SKILL) * (0.5 + conf) * novelty
    if fresh_news and name == "brief":
        edge *= FRESH_NEWS_MULT
    ev = notional * edge
    base = {"signal": name, "price_kas": round(price_kas, 6), "fee_kas": round(fee_kas, 6), "cost_kas": round(cost, 6),
            "ev_kas": round(ev, 6), "margin": margin, "vol": round(vol, 6), "confidence": round(conf, 4),
            "novelty": round(novelty, 4), "age_s": None if age_s is None else round(age_s, 1),
            "notional_kas": round(notional, 2), "budget_left_kas": round(budget_left_kas, 6)}
    code = None
    if cost > budget_left_kas + 1e-9:
        code = "skip_budget"
        msg = f"SKIP : coût {fr(cost)} KAS > budget horaire restant {fr(max(budget_left_kas, 0))} KAS"
    elif age_s is not None and age_s < redundant_min * 60:
        code = "skip_redundant"
        msg = (f"SKIP : {name} déjà acheté il y a {fr(age_s / 60, 1)} min (< {fr(redundant_min, 0)} min), "
               f"information redondante, gain attendu {fr(ev)} KAS pour un coût de {fr(cost)} KAS")
    elif vol < flat_vol:
        code = "skip_flat_market"
        msg = f"SKIP : coût {fr(cost)} KAS > gain attendu {fr(ev)} KAS (marché plat, vol {fr(vol * 100)} %)"
    elif ev <= cost * margin:
        code = "skip_ev_below_cost"
        msg = (f"SKIP : coût {fr(cost)} KAS (x{fr(margin, 1)} = {fr(cost * margin)}) > gain attendu {fr(ev)} KAS "
               f"(vol {fr(vol * 100)} %)")
    else:
        msg = (f"ACHAT : gain attendu {fr(ev)} KAS > coût {fr(cost)} KAS x{fr(margin, 1)} "
               f"(vol {fr(vol * 100)} %, confiance {fr(conf)}, budget restant {fr(budget_left_kas)} KAS)")
    return {**base, "decision": "SKIP" if code else "BUY", "reason_code": code or "buy_ev_above_cost", "message": msg}


def summarize(gates):
    """Decision-level block stored (and hashed) in the decision: verdict BUY / SKIP / NONE plus every gate result."""
    if not gates:
        return {"verdict": "NONE", "n_buy": 0, "n_skip": 0, "saved_kas": 0.0, "message": "aucun signal payant envisagé", "gates": []}
    nb = sum(g["decision"] == "BUY" for g in gates)
    saved = round(sum(g["cost_kas"] for g in gates if g["decision"] == "SKIP"), 6)
    return {"verdict": "BUY" if nb else "SKIP", "n_buy": nb, "n_skip": len(gates) - nb, "saved_kas": saved,
            "message": " | ".join(f"{g['signal']}: {g['message']}" for g in gates), "gates": gates}
