"""Kaspa network data as AI features (mainnet READ-ONLY, paper only; no keys, no signing, no tx).

kaspa_features() -> dict with values + plain-French explanations, cached 10-30 s, robust fallbacks.

Features:
  bps          realized blocks/s = delta(virtualDaaScore) / delta(wall time) over a sliding window
  fee          fee pressure = priority/normal feerate vs the 100 sompi/gram floor (research: floor never hard-coded
               as a fact, only as a defensive minimum)
  hashrate     level (H/s) + trend vs earlier samples (history endpoint if parseable, else own samples)
  tx_rate      average tx/s of the last complete UTC day (/transactions/count/{day}); None if unobtainable.
               This is the NETWORK tx count, not strictly "accepted" (the REST count does not say). UNSURE.
  health       0-100 composite; missing parts are excluded and the score is renormalized

Sources (api.kaspa.org openapi, mainnet): /info/blockdag, /info/fee-estimate, /info/hashrate (TH/s, see onchain.py),
/info/hashrate/history and /transactions/count/{day} (response SHAPES NOT VERIFIED: parsed defensively, UNTESTED live).
Optional wRPC is NOT implemented here (REST only); a wRPC DAA sampler can feed record_daa() later (UNTESTED real path).
Mock mode (KASPA_MODE=mock, default) uses the embedded fixture: fully offline, deterministic.
"""
from __future__ import annotations

import math
import os
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import httpx

from . import netutil

MAINNET_API = "https://api.kaspa.org"
FEE_FLOOR = 100            # sompi/gram, defensive minimum (Toccata relay floor per SDK docs; consensus vs policy UNSURE)
NOMINAL_BPS = 10.0         # Crescendo
TERA = 1e12
TIMEOUT = 8.0
WINDOW_S = 120.0           # sliding window for realized BPS
MIN_SPAN_S = 2.0           # minimum span between DAA samples to trust a rate
UA = "sesamek-kaspa-features/0.1 (read-only; paper trading)"
TTL_MIN, TTL_MAX, TTL_DEFAULT = 10.0, 30.0, 20.0

# Embedded offline fixture (mock + last-resort fallback). Values are plausible, NOT live data.
MOCK_FIXTURE = {
    "daa_start": 604_396_941, "bps": 10.0,
    "fee": {"priorityBucket": {"feerate": 100.0, "estimatedSeconds": 0.01},
            "normalBuckets": [{"feerate": 100.0, "estimatedSeconds": 0.01}],
            "lowBuckets": [{"feerate": 100.0, "estimatedSeconds": 0.01}]},
    "hashrate_ths": 600_000.0, "hashrate_trend": [590_000.0, 595_000.0, 598_000.0, 600_000.0],
    "tx_per_day": 864_000,
}

_lock = threading.RLock()
_daa: deque = deque(maxlen=64)       # (monotonic_s, daa)
_hr: deque = deque(maxlen=64)        # (monotonic_s, hashrate H/s)
_cache: dict = {"t": 0.0, "mode": None, "val": None}
_last_good: dict = {"val": None}


def reset() -> None:
    """Clear samples + caches (tests)."""
    with _lock:
        _daa.clear(); _hr.clear()
        _cache.update(t=0.0, mode=None, val=None)
        _last_good["val"] = None


def record_daa(daa: int, t: Optional[float] = None) -> None:
    """Feed a DAA sample (e.g. from a wRPC VirtualDaaScoreChanged subscription; real path UNTESTED)."""
    with _lock:
        _daa.append((time.monotonic() if t is None else t, int(daa)))


def _ttl() -> float:
    try:
        v = float(os.environ.get("KASPA_FEATURES_TTL", TTL_DEFAULT))
    except ValueError:
        v = TTL_DEFAULT
    return min(TTL_MAX, max(TTL_MIN, v))


def _num(x) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


# ---- pure feature computations --------------------------------------------------
def realized_bps(samples, now: Optional[float] = None, window: float = WINDOW_S) -> Optional[dict]:
    """BPS from (t, daa) samples inside the window. None if <2 samples or span < MIN_SPAN_S or DAA went backwards."""
    pts = sorted(samples)
    if now is not None:
        pts = [p for p in pts if now - p[0] <= window]
    if len(pts) < 2:
        return None
    (t0, d0), (t1, d1) = pts[0], pts[-1]
    span = t1 - t0
    if span < MIN_SPAN_S or d1 < d0:
        return None
    return {"bps": (d1 - d0) / span, "span_s": span, "daa_delta": d1 - d0, "samples": len(pts)}


def fee_pressure(fee: dict, floor: float = FEE_FLOOR) -> Optional[dict]:
    """Feerates from /info/fee-estimate buckets vs the floor. ratio=1 means empty mempool."""
    if not isinstance(fee, dict):
        return None
    def rate(b):
        return _num(b.get("feerate")) if isinstance(b, dict) else None
    pri = rate(fee.get("priorityBucket"))
    nor = [r for r in (rate(b) for b in (fee.get("normalBuckets") or [])) if r is not None]
    low = [r for r in (rate(b) for b in (fee.get("lowBuckets") or [])) if r is not None]
    if pri is None and not nor:
        return None
    normal = min(nor) if nor else pri
    priority = pri if pri is not None else max(nor)
    ratio = max(priority, normal) / floor if floor > 0 else None
    if ratio is None:
        return None
    level = "calme" if ratio < 1.5 else "modere" if ratio < 5 else "eleve" if ratio < 20 else "sature"
    pressure = min(1.0, max(0.0, math.log10(max(ratio, 1.0)) / 2.0))   # 1x -> 0, 100x -> 1
    return {"priority": priority, "normal": normal, "low": min(low) if low else None, "floor": floor,
            "ratio": round(ratio, 3), "level": level, "pressure": round(pressure, 3)}


def hashrate_trend(series: list[float]) -> Optional[dict]:
    """Last value vs mean of the earlier ones. Needs >=2 positive points."""
    s = [v for v in series if v is not None and v > 0]
    if len(s) < 2:
        return None
    base = sum(s[:-1]) / len(s[:-1])
    pct = (s[-1] - base) / base * 100.0
    d = "hausse" if pct > 2 else "baisse" if pct < -2 else "stable"
    return {"pct": round(pct, 2), "direction": d, "points": len(s)}


def health_score(parts: dict) -> dict:
    """Composite 0-100 from available parts {name: (score01, weight)}; None score parts are ignored."""
    avail = {k: v for k, v in parts.items() if v[0] is not None}
    if not avail:
        return {"score": None, "label": "inconnu", "used": [], "missing": sorted(parts)}
    tw = sum(w for _, w in avail.values())
    score = round(100.0 * sum(s * w for s, w in avail.values()) / tw, 1)
    label = "excellent" if score >= 85 else "bon" if score >= 65 else "degrade" if score >= 40 else "critique"
    return {"score": score, "label": label, "used": sorted(avail), "missing": sorted(set(parts) - set(avail))}


# ---- network ---------------------------------------------------------------------
def _get(client: httpx.Client, path: str):
    r = client.get(MAINNET_API + path, timeout=TIMEOUT, headers={"User-Agent": UA})
    r.raise_for_status()
    return r.json()


def _series_from_history(js) -> list[float]:
    """Defensive parse of /info/hashrate/history (shape unverified): list of numbers or of dicts."""
    out: list[float] = []
    if isinstance(js, dict):
        for k in ("data", "history", "items", "result"):
            if isinstance(js.get(k), list):
                js = js[k]
                break
    if not isinstance(js, list):
        return out
    for it in js:
        v = None
        if isinstance(it, dict):
            for k in ("hashrate", "hashrate_ths", "value"):
                if k in it:
                    v = _num(it[k]); break
            if v is None and _num(it.get("hashrate_kh")) is not None:
                v = _num(it["hashrate_kh"]) / 1e9    # KH/s -> TH/s
        else:
            v = _num(it)
        if v is not None:
            out.append(v)
    return out


def _tx_per_day(js) -> Optional[float]:
    v = _num(js)
    if v is None and isinstance(js, dict):
        for k in ("count", "total", "tx_count", "value"):
            if _num(js.get(k)) is not None:
                v = _num(js[k]); break
    if v is None and isinstance(js, list) and js:
        return _tx_per_day(js[-1])
    return v if v is not None and v >= 0 else None


def _collect_live(client: httpx.Client, clock: Callable[[], float], sleep: Callable[[float], None], errors: list) -> dict:
    raw: dict = {}
    def grab(name, path):
        try:
            raw[name] = _get(client, path)
        except Exception as e:                         # network / HTTP / JSON: degrade, never raise
            errors.append(f"{path}: {type(e).__name__}")
    grab("blockdag", "/info/blockdag")
    d = _num(_d(raw.get("blockdag")).get("virtualDaaScore"))
    if d is not None:
        record_daa(int(d), clock())
    # first call: need a second sample to measure a rate
    with _lock:
        have = realized_bps(list(_daa), clock()) is not None
    if d is not None and not have:
        sleep(MIN_SPAN_S + 0.5)
        grab("blockdag2", "/info/blockdag")
        d2 = _num(_d(raw.get("blockdag2")).get("virtualDaaScore"))
        if d2 is not None:
            record_daa(int(d2), clock())
    grab("fee", "/info/fee-estimate")
    grab("hashrate", "/info/hashrate")
    grab("history", "/info/hashrate/history")
    day = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    grab("txday", f"/transactions/count/{day}")
    return raw


def _mock_raw(fx: dict, now_mono: float) -> dict:
    """Synthesize deterministic samples from the fixture (no network)."""
    with _lock:
        _daa.clear()
        _daa.append((now_mono - 30.0, fx["daa_start"]))
        _daa.append((now_mono, fx["daa_start"] + int(fx["bps"] * 30)))
    return {"blockdag": {"virtualDaaScore": str(fx["daa_start"] + int(fx["bps"] * 30))}, "fee": fx["fee"],
            "hashrate": {"hashrate": fx["hashrate_ths"]}, "history": fx["hashrate_trend"], "txday": fx["tx_per_day"]}


def _d(x) -> dict:
    return x if isinstance(x, dict) else {}


def _fmt_h(h: float) -> str:
    for u, d in (("EH/s", 1e18), ("PH/s", 1e15), ("TH/s", 1e12)):
        if h >= d:
            return f"{h / d:.2f} {u}"
    return f"{h:.0f} H/s"


def _build(raw: dict, now_mono: float, mode: str, errors: list, ts: float) -> dict:
    # BPS
    with _lock:
        b = realized_bps(list(_daa), now_mono)
    bps_ratio = None
    if b:
        bps_ratio = b["bps"] / NOMINAL_BPS
        # score: 1 at nominal, falls to 0 at <=50% or >=150% of nominal
        bps_score = max(0.0, 1.0 - abs(bps_ratio - 1.0) / 0.5)
        bps_expl = (f"Le reseau produit {b['bps']:.2f} blocs/s mesures sur {b['span_s']:.0f} s "
                    f"({b['daa_delta']} de score DAA), pour {NOMINAL_BPS:.0f} attendus ({bps_ratio * 100:.0f} %).")
    else:
        bps_score = None
        bps_expl = "Cadence non mesurable (pas assez d'echantillons du score DAA); valeur nominale 10 blocs/s non utilisee dans le score."
    # fees
    fee = fee_pressure(raw.get("fee"))
    fee_score = None
    if fee:
        fee_score = 1.0 - fee["pressure"]
        fee_expl = (f"Frais {fee['level']}: priorite {fee['priority']:.0f} sompi/gramme pour un plancher de {fee['floor']:.0f} "
                    f"(x{fee['ratio']:.2f}); {'mempool quasi vide' if fee['ratio'] < 1.5 else 'le mempool se remplit'}.")
    else:
        fee_expl = "Estimation de frais indisponible."
    # hashrate
    hr = _num((raw.get("hashrate") or {}).get("hashrate")) if isinstance(raw.get("hashrate"), dict) else None
    hr_h = hr * TERA if hr is not None and hr > 0 else None
    if hr_h:
        with _lock:
            _hr.append((now_mono, hr_h))
    hist = [v * TERA for v in _series_from_history(raw.get("history"))]
    if len(hist) < 2:
        with _lock:
            hist = [v for _, v in _hr]
    elif hr_h:
        hist = hist + [hr_h]
    tr = hashrate_trend(hist)
    if hr_h and tr:
        hr_score = 1.0 if tr["pct"] >= -5 else max(0.0, 1.0 + (tr["pct"] + 5) / 25.0)   # -30% -> 0
        hr_expl = f"Puissance de calcul {_fmt_h(hr_h)}, tendance {tr['direction']} ({tr['pct']:+.1f} % vs la moyenne precedente)."
    elif hr_h:
        hr_score = None
        hr_expl = f"Puissance de calcul {_fmt_h(hr_h)}; tendance inconnue (historique insuffisant)."
    else:
        hr_score = None
        hr_expl = "Puissance de calcul indisponible."
    # tx rate
    tpd = _tx_per_day(raw.get("txday"))
    tx_rate = tpd / 86400.0 if tpd is not None else None
    tx_expl = (f"Environ {tx_rate:.1f} transactions/s en moyenne sur le dernier jour complet ({tpd:,.0f} tx). ".replace(",", " ")
               + "Compte reseau, pas garanti 'accepte' (a verifier)."
               if tx_rate is not None else "Debit de transactions indisponible.")
    # freshness: fraction of sources that answered
    got = sum(1 for k in ("blockdag", "fee", "hashrate", "txday") if raw.get(k) is not None)
    reach = got / 4.0
    health = health_score({"cadence": (bps_score, 0.45), "frais": (fee_score, 0.2), "hashrate": (hr_score, 0.2),
                           "sources": (reach, 0.15)})
    health["explanation"] = _health_expl(health, bps_score, fee_score, hr_score)
    return {
        "mode": mode, "network": "mainnet (lecture seule)" if mode == "live" else "mock-fixture",
        "timestamp": ts, "cached": False, "stale": False, "errors": errors,
        "values": {"bps": round(b["bps"], 3) if b else None, "bps_ratio": round(bps_ratio, 3) if bps_ratio is not None else None,
                   "fee_ratio": fee["ratio"] if fee else None, "fee_level": fee["level"] if fee else None,
                   "fee_priority_sompi_per_gram": fee["priority"] if fee else None,
                   "fee_normal_sompi_per_gram": fee["normal"] if fee else None,
                   "hashrate_hs": hr_h, "hashrate_trend_pct": tr["pct"] if tr else None,
                   "hashrate_trend": tr["direction"] if tr else None, "tx_per_s": round(tx_rate, 3) if tx_rate is not None else None,
                   "health_score": health["score"], "health_label": health["label"]},
        "explanations": {"bps": bps_expl, "fee": fee_expl, "hashrate": hr_expl, "tx_rate": tx_expl, "health": health["explanation"]},
        "health": {k: health[k] for k in ("score", "label", "used", "missing")},
    }


def _health_expl(h: dict, bps_s, fee_s, hr_s) -> str:
    if h["score"] is None:
        return "Sante du reseau inconnue: aucune source n'a repondu."
    bad = [n for n, s in (("cadence des blocs", bps_s), ("frais", fee_s), ("puissance de calcul", hr_s)) if s is not None and s < 0.6]
    base = f"Sante du reseau {h['label']} ({h['score']:.0f}/100)."
    if bad:
        base += " Points faibles: " + ", ".join(bad) + "."
    if h["missing"]:
        base += " Donnees manquantes ignorees: " + ", ".join(h["missing"]) + "."
    return base


def kaspa_features(mock: Optional[bool] = None, client: Optional[httpx.Client] = None, ttl: Optional[float] = None,
                   sleep: Callable[[float], None] = time.sleep, force: bool = False,
                   clock: Callable[[], float] = time.monotonic) -> dict:
    """Return Kaspa network features with French explanations. Never raises. Cached 10-30 s (KASPA_FEATURES_TTL)."""
    mode = "mock" if netutil.is_mock(mock) else "live"
    ttl = min(TTL_MAX, max(TTL_MIN, ttl)) if ttl is not None else _ttl()
    now = time.time()
    with _lock:
        c = _cache
        if not force and c["val"] is not None and c["mode"] == mode and now - c["t"] < ttl:
            return {**c["val"], "cached": True}
    errors: list = []
    mono = clock()
    try:
        if mode == "mock":
            raw = _mock_raw(MOCK_FIXTURE, mono)
        else:
            own = client is None
            cl = client or httpx.Client()
            try:
                raw = _collect_live(cl, clock, sleep, errors)
            finally:
                if own:
                    cl.close()
        if mode == "live" and not any(isinstance(raw.get(k), dict) for k in ("blockdag", "fee", "hashrate")):
            raise RuntimeError("no source answered")
        val = _build(raw, clock() if mode == "live" else mono, mode, errors, now)
    except Exception as e:                              # robust fallback chain: last good (stale) -> fixture
        errors.append(f"collect: {type(e).__name__}")
        with _lock:
            lg = _last_good["val"]
        if lg is not None:
            return {**lg, "stale": True, "cached": True, "errors": errors,
                    "explanations": {**lg["explanations"], "health": "Donnees perimees (reseau injoignable): " + lg["explanations"]["health"]}}
        with _lock:
            val = _build(_mock_raw(MOCK_FIXTURE, mono), mono, "mock", errors, now)
        val["mode"] = "fallback"
        val["network"] = "fallback-fixture (reseau injoignable, valeurs de demonstration)"
        val["stale"] = True
        val["explanations"]["health"] = "Reseau injoignable: valeurs de repli de demonstration, ne pas decider dessus."
        val["values"]["health_score"] = None
        val["values"]["health_label"] = "inconnu"
        val["health"]["score"] = None
        val["health"]["label"] = "inconnu"
        return val
    with _lock:
        _cache.update(t=now, mode=mode, val=val)
        if mode == "live":
            _last_good["val"] = val
    return val
