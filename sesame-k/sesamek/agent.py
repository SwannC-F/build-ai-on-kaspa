"""Agent loop: ticker (free) -> LLM chooses paid signals -> pay over HTTP 402 -> decide -> paper trade -> explain -> log.
Decisions are anchored in batches (merkle root, 32 bytes) on Kaspa."""
import asyncio
import hashlib
import time

from . import anchor as A
from . import econ
from . import vault as V
from . import market as M
from .config import SOMPI, guard_address
from .intel import fusion
from .server import route, freshest_age_s, price_kas as srv_price_kas


PENDING_RETRY_S = 60.0


def _err(r):
    try:
        return r.json().get("error")
    except Exception:
        return None


class Agent:
    def __init__(self, sk, client):
        self.sk, self.client = sk, client
        self.auto = False
        self._task = None
        self.n = 0
        self.last_buy = {}                  # signal name -> time of the last purchase (redundancy check of the econ gate)
        self.lock = asyncio.Lock()
        self.vault = V.from_env()           # Vault mandate guard (None unless VAULT_STATE is set); enforced in the buy path itself
        self.buy_lock = asyncio.Lock()      # serializes budget check -> pay -> verify so concurrent buys cannot overspend

    async def buy(self, name):
        """Full x402 dance. Returns (signal_json, info). The hourly cap is checked and the spend recorded
        (server add_payment) under one lock: concurrent callers queue instead of all seeing the same budget."""
        async with self.buy_lock:
            return await self._buy(name)

    async def _buy(self, name):
        sk = self.sk
        t0 = time.time()
        r = await self.client.get(route(name))
        if r.status_code != 402:
            raise RuntimeError(f"expected 402, got {r.status_code}")
        t_402 = time.time()
        acc = r.json()["accepts"][0]
        guard_address(acc["payTo"])
        sompi = int(acc["maxAmountRequired"])
        if self.vault:
            self.vault.require(name, sompi, "self")      # Vault: mandate checked before any payment (no LLM can skip this)
        budget = sk.s.max_kas_per_hour * SOMPI - sk.store.spent_last_hour()
        if sompi > budget:
            raise RuntimeError("budget exhausted")
        txid = await sk.chain.pay(acc["payTo"], sompi, bytes.fromhex(acc["extra"]["payload_hex"]))
        t_pay = time.time()
        r2 = await self.client.get(route(name), headers={"X-PAYMENT": txid})
        deadline, delay = time.time() + PENDING_RETRY_S, 2.0
        while r2.status_code == 402 and _err(r2) == "payment_pending" and time.time() < deadline:
            await asyncio.sleep(delay)            # indexer lag: retry the SAME X-PAYMENT with backoff
            delay = min(delay * 1.5, 8.0)
            r2 = await self.client.get(route(name), headers={"X-PAYMENT": txid})
        if r2.status_code != 200:
            raise RuntimeError(f"payment rejected: {r2.json().get('error')}")
        total_ms = int((time.time() - t0) * 1000)
        unlock_ms = int((time.time() - t_pay) * 1000)
        try:   # server-reported verify latency excludes the LLM explanation wait (see server.serve_v1)
            unlock_ms = int(r2.headers.get("x-sk-unlock-ms", unlock_ms))
        except (TypeError, ValueError):
            pass
        self.sk.broker.kas_spent += sompi / SOMPI
        if self.vault:
            self.vault.record(name, sompi, txid, "self")
        info = {"name": name, "txid": txid, "request_id": acc["extra"]["request_id"], "sompi": sompi, "payTo": acc["payTo"], "challenge_ms": int((t_402 - t0) * 1000), "pay_ms": int((t_pay - t_402) * 1000),
                "total_ms": total_ms, "unlock_ms": unlock_ms, "url": sk.s.explorer_tx(txid)}
        sk.store.emit("paid_call", info)
        return r2.json(), info

    async def buy_external(self, url, max_price_kas=1.0):
        """Buy from an external kaspa402 provider (PROVIDERS): 402 -> pay (this agent's wallet) -> 200. Same hourly budget.
        Mock mode pays with the provider's own mock wallet (separate process); testnet pays from the agent key."""
        from kaspa402 import Kaspa402Client
        from urllib.parse import urlsplit
        base = "{0.scheme}://{0.netloc}".format(urlsplit(url))
        if self.sk.s.providers and base.rstrip("/") not in self.sk.s.providers:
            raise RuntimeError("provider not in PROVIDERS")
        if self.vault:
            self.vault.require("ext", 0, base)           # whitelist / revoked / expired now; the price cap is applied below
            max_price_kas = min(max_price_kas, self.vault.cap_sompi(base) / SOMPI)
        async with self.buy_lock:
            left = self.sk.s.max_kas_per_hour * SOMPI - self.sk.store.spent_last_hour()
            c = (Kaspa402Client.mock(base, max_price_kas=max_price_kas) if self.sk.s.mode == "mock"
                 else Kaspa402Client(self.sk.chain, max_price_kas=min(max_price_kas, left / SOMPI)))
            async with c:
                r = await c.get(url)
                p = c.payments[-1]
            self.sk.broker.kas_spent += p["sompi"] / SOMPI
            if self.vault:
                self.vault.record("ext:" + urlsplit(url).path, p["sompi"], p["txid"], base)
            self.sk.store.add_payment(p["txid"], p["request_id"], "ext:" + urlsplit(url).path, p["sompi"], p["unlock_ms"],
                                      self.sk.s.mode, True)
            info = {"name": "ext:" + urlsplit(url).path, "provider": base, "txid": p["txid"], "sompi": p["sompi"],
                    "request_id": p["request_id"], "pay_ms": p["pay_ms"], "unlock_ms": p["unlock_ms"],
                    "url": self.sk.s.explorer_tx(p["txid"])}
            self.sk.store.emit("paid_call", info)
            return r.json(), info

    def gate(self, name, candles, tk, now=None, fresh_news=False):
        """Economic gate for ONE paid signal (sesamek/econ.py). Free, read-only: used before every buy and by /api/econ/preview."""
        sk, s = self.sk, self.sk.s
        now = time.time() if now is None else now
        vol = M.volatility(candles)["vol"]
        left = max(0.0, s.max_kas_per_hour - sk.store.spent_last_hour() / SOMPI)
        last = self.last_buy.get(name)
        pos = sk.broker.position()
        price = tk.get("price") if tk else candles[-1]["c"]
        notional = econ.notional_kas(pos, price, getattr(sk.strategy, "size", 0.25))
        g = econ.evaluate(name, srv_price_kas(s, name, getattr(sk, "collectors", None)), vol=vol,
                             conf=econ.confidence_prior(tk), notional=notional, budget_left_kas=left,
                             age_s=None if last is None else now - last, fee_kas=s.econ_fee_kas, margin=s.econ_margin,
                             redundant_min=s.econ_redundant_min, flat_vol=s.econ_flat_vol, fresh_news=fresh_news)
        if self.vault:                      # Vault mandate: a violation overrides to SKIP, with the policy hash it ran under
            v = self.vault.check(name, int(round(srv_price_kas(s, name, getattr(sk, "collectors", None)) * SOMPI)), "self")
            g["vault_policy_hash"] = v["policy_hash"]
            if not v["ok"]:
                g.update(decision="SKIP", reason_code=V.REASON, message=v["message"], vault_why=v["why"])
        return g

    def _log_gate(self, g):
        self.sk.store.emit("econ", {k: g[k] for k in ("signal", "decision", "reason_code", "ev_kas", "cost_kas", "message")})

    async def burst(self, n=5, name="orderbook"):
        out = []
        for _ in range(n):
            try:
                _, info = await self.buy(name)
                out.append(info)
            except Exception as e:
                out.append({"error": str(e)})
                break
        ok = [o["total_ms"] for o in out if "total_ms" in o]
        res = {"calls": out, "avg_ms": sum(ok) / len(ok) if ok else None}
        self.sk.store.emit("burst", {"n": n, "avg_ms": res["avg_ms"], "ok": len(ok)})
        return res

    async def cycle(self):
        async with self.lock:
            sk = self.sk
            candles, src = await sk.market.candles()
            tk = (await self.client.get("/signal/ticker")).json()["data"]
            price = tk["price"]
            spent = sk.store.spent_last_hour() / SOMPI
            ctx = {"ticker": tk, "budget_left_kas": max(0.0, sk.s.max_kas_per_hour - spent),
                   "prices": sk.s.prices, "position_qty": sk.broker.qty}
            ctx["econ"] = {n: self.gate(n, candles, tk) for n in sk.s.prices}          # numbers handed to the LLM
            names, why, prov = await sk.llm.choose(ctx)
            names = [n for n in names if n in sk.s.prices]
            signals, bought, gates = {}, [], []
            for n in names:
                g = self.gate(n, candles, tk)       # re-evaluated per signal: budget and redundancy move after each purchase
                gates.append(g)
                self._log_gate(g)
                if g["decision"] != "BUY":
                    continue
                try:
                    sig, info = await self.buy(n)
                    signals[n] = sig["data"]
                    self.last_buy[n] = time.time()
                    bought.append({"name": n, "request_id": info["request_id"], "txid": info["txid"], "sompi": info["sompi"]})
                except Exception as e:
                    sk.store.emit("error", {"where": f"buy {n}", "msg": str(e)[:200]})
            if prov != "rules":                     # an LLM may only override toward SKIP: record what it declined to buy
                for n, g in ctx["econ"].items():
                    if n not in names and g["decision"] == "BUY":
                        gates.append({**g, "decision": "SKIP", "reason_code": "skip_llm",
                                      "message": f"SKIP : {n} écarté par le LLM (gain attendu {econ.fr(g['ev_kas'])} KAS, coût {econ.fr(g['cost_kas'])} KAS)"})
            if sk.s.strategy == "fused":
                await sk.collectors.ensure()
                signals = {**signals, **sk.collectors.signals_for_strategy()}
            dec = sk.strategy.decide(candles, sk.broker.position(), signals)
            return await self._finish(dec, price, bought, why, prov, econ_block=econ.summarize(gates))

    async def brief_cycle(self):
        """Killer demo: buy /v1/brief (402 -> pay -> verify) -> fused signal + explanation -> paper rebalance -> log."""
        async with self.lock:
            sk = self.sk
            t0 = time.time()
            await sk.collectors.ensure()
            candles, _ = await sk.market.candles()
            tk = M.ticker(candles)
            age = freshest_age_s(sk.collectors)
            g = self.gate("brief", candles, tk, fresh_news=age is not None and age < 600)
            self._log_gate(g)
            if g["decision"] != "BUY":
                out = await self._finish({"action": "HOLD", "size_frac": 0.0, "reason_code": "ECON_SKIP", "features": {},
                                          "explanation": g["message"]}, candles[-1]["c"], [], "econ gate: " + g["reason_code"],
                                         "econ", econ_block=econ.summarize([g]))
                out["total_ms"] = int((time.time() - t0) * 1000)
                return out
            sig, info = await self.buy("brief")
            self.last_buy["brief"] = time.time()
            brief = sig["data"]
            fs = brief["signal"]
            dec = fusion.to_decision(fs)
            q = sk.broker.qty
            if dec["action"] == "BUY" and q > 0:
                dec.update(action="HOLD", size_frac=0.0, reason_code="ALREADY_LONG")
            if dec["action"] == "SELL" and q == 0:
                dec.update(action="HOLD", size_frac=0.0, reason_code="FLAT")
            dec["explanation"] = fs["explanation"]
            price = (await sk.market.candles())[0][-1]["c"]       # same price feed as the rest of the paper broker
            bought = [{"name": "brief", "request_id": info["request_id"], "txid": info["txid"], "sompi": info["sompi"]}]
            out = await self._finish(dec, price, bought, "killer demo: buy the full brief", "demo",
                                     expl=brief.get("explanation"), econ_block=econ.summarize([g]))
            out["brief_summary"] = {"sentiment": brief["sentiment"]["label"], "score": brief["sentiment"]["score"],
                                    "confidence_sentiment": brief["sentiment"].get("confidence"),
                                    "effective_sentiment": fs["components"]["sentiment"],     # score * confidence, what fusion uses
                                    "signal": fs["action"], "confidence": fs["confidence"],
                                    "headline": (brief["news"][0]["title"] if brief["news"] else "")}
            out["pay"] = info
            out["total_ms"] = int((time.time() - t0) * 1000)
            sk.store.emit("killer", {"total_ms": out["total_ms"], "unlock_ms": info["unlock_ms"], "txid": info["txid"],
                                     "url": info["url"], "action": dec["action"], **out["brief_summary"]})
            return out

    async def _finish(self, dec, price, bought, why, prov, expl=None, econ_block=None):
        if True:
            sk = self.sk
            sk.broker.execute(dec["action"], dec["size_frac"], price)
            if expl:
                expl, eprov = expl["text"], expl["provider"]
            else:
                expl, eprov = await sk.llm.explain(dec)
            self.n += 1
            did = f"d_{int(time.time())}_{self.n}"
            decision = {"id": did, "ts": int(time.time()), "symbol": sk.s.symbol, "price": price, "strategy": sk.strategy.name,
                        "action": dec["action"], "size_frac": dec["size_frac"], "reason_code": dec["reason_code"],
                        "features": dec["features"], "signals_bought": bought,
                        "llm": {"choose_provider": prov, "choose_reason": why, "explain_provider": eprov,
                                "explanation": expl}}
            if self.vault:                      # the mandate this decision ran under (hashed, anchored)
                decision["vault"] = self.vault.stamp()
            if econ_block is not None:          # part of the hashed decision: a SKIP is anchored like a BUY
                decision["econ"] = econ_block
            h = A.decision_hash(decision)
            sk.store.add_decision(did, decision["ts"], A.canonical(decision), h)
            snap = sk.broker.mark(decision["ts"], price, price)   # KASUSDT: KAS price in USD = price
            sk.store.emit("decision", {"id": did, "hash": h, "decision": decision, "pnl": snap})
            sk.store.emit("equity", snap)
            if sk.s.anchor_every and len(sk.store.unanchored()) >= sk.s.anchor_every:
                try:
                    await anchor_root(sk)
                except Exception as e:
                    sk.store.emit("error", {"where": "anchor", "msg": str(e)[:200]})
            return {"decision": decision, "hash": h, "pnl": snap, "econ": econ_block}

    async def _loop(self):
        while self.auto:
            try:
                await self.cycle()
            except Exception as e:
                self.sk.store.emit("error", {"where": "cycle", "msg": str(e)[:200]})
            await asyncio.sleep(self.sk.s.cycle_seconds)

    def set_auto(self, on):
        self.auto = bool(on)
        if on and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._loop())
        return self.auto


async def anchor_root(sk):
    rows = sk.store.unanchored()
    if not rows:
        raise RuntimeError("nothing to anchor")
    leaves = [r["hash"] for r in rows]
    root = A.merkle_root(leaves)
    txid = await sk.chain.anchor(A.anchor_payload(root))
    bid = sk.store.add_batch(root, leaves, txid, [r["id"] for r in rows])
    info = {"batch_id": bid, "root": root, "txid": txid, "n": len(rows), "url": sk.s.explorer_tx(txid)}
    sk.store.emit("anchor", info)
    return info


async def verify_decision(sk, did):
    row = sk.store.get_decision(did)
    if not row:
        return {"match": False, "reason": "unknown_decision"}
    recomputed = hashlib.sha256(row["json"].encode()).hexdigest()
    res = {"decision_id": did, "stored_hash": row["hash"], "recomputed_hash": recomputed}
    if recomputed != row["hash"]:
        return {**res, "match": False, "reason": "decision_json_tampered"}
    if row["batch_id"] is None:
        return {**res, "match": False, "anchored": False, "reason": "not_anchored_yet"}
    b = sk.store.get_batch(row["batch_id"])
    import json as _j
    leaves = _j.loads(b["leaves"])
    proof = A.merkle_proof(leaves, leaves.index(row["hash"]))
    if not A.verify_proof(row["hash"], proof, b["root"]):
        return {**res, "match": False, "reason": "merkle_proof_failed"}
    tx = await sk.chain.get_tx(b["txid"])
    if not tx or (not tx["payload"] and sk.s.mode == "testnet"):
        # anchored locally, but the indexer does not show the tx / its payload yet: pending, neither NO MATCH nor TAMPERED
        return {**res, "match": None, "pending": True, "anchored": True, "anchor_txid": b["txid"], "root": b["root"],
                "url": sk.s.explorer_tx(b["txid"]), "reason": "anchor_pending_indexation"}
    onchain = tx["payload"].hex()
    ok = onchain == A.anchor_payload(b["root"]).hex()
    return {**res, "match": ok, "anchored": True, "root": b["root"], "anchor_txid": b["txid"], "onchain_payload": onchain,
            "url": sk.s.explorer_tx(b["txid"]), "reason": None if ok else "onchain_payload_mismatch"}
