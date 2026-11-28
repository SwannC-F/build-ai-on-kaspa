#!/usr/bin/env python3
"""One-command stage demo. `./run.sh stage` (live, Kaspa testnet-10) or `./run.sh stage-replay` (recorded proofs + mock).

live   : 402 raw -> real paid brief (0.25 KAS) -> verified -> decision + explanation -> burst of 3 paid sentiment calls
         -> anchor -> wait for indexation -> track record VALID -> tamper demo TAMPERED. Exit 10 = nothing was spent,
         testnet/network unreachable (run.sh then falls back to stage-replay); other non-zero = failure mid-run.
replay : prints the recorded real proofs (pitch/txids-tn10.txt) then runs the same flow on the in-memory mock chain.
Never prints a key or the admin token (every output line is scrubbed against the secret values of .env).
"""
import asyncio, json, os, re, subprocess, sys, time, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = int(os.environ.get("PORT", "8402"))
BASE = f"http://127.0.0.1:{PORT}"
EXPL = "https://explorer-tn10.kaspa.org/txs/"
SECRET_KEYS = ("ADMIN_TOKEN", "KASPA_PRIVKEY", "SERVER_PRIVKEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")
SPEND_CAP_KAS = 5.0
T0 = time.time()
SECRETS = []
RECORD = []          # (label, txid) of every real tx of this run


def load_env():
    d = {}
    p = ROOT / ".env"
    if p.exists():
        for ln in p.read_text().splitlines():
            m = re.match(r"\s*([A-Z0-9_]+)\s*=\s*([^#\n]*)", ln)
            if m:
                d[m.group(1)] = m.group(2).strip().strip("\"'")
    return d


ENV = load_env()
for k in SECRET_KEYS:
    v = os.environ.get(k) or ENV.get(k) or ""
    if len(v) >= 6:
        SECRETS.append(v)


def out(*a):
    s = " ".join(str(x) for x in a)
    for sec in SECRETS:
        s = s.replace(sec, "***")
    print(s, flush=True)


STEP = {"n": 0, "t": T0}


def step(title, total=10):
    STEP["n"] += 1
    STEP["t"] = time.time()
    out(f"\n=== [{time.time() - T0:5.1f} s] ETAPE {STEP['n']}/{total} : {title} ===")


def done(extra=""):
    out(f"    -> etape terminee en {time.time() - STEP['t']:.1f} s {extra}".rstrip())


def http(method, path, body=None, headers=None, timeout=120):
    h = {"content-type": "application/json", **(headers or {})}
    if ADMIN and path.startswith(("/api/demo", "/api/agent", "/api/anchor", "/api/x402/buy")):
        h["X-Admin-Token"] = ADMIN
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def jget(path, **kw):
    st, _, b = http("GET", path, **kw)
    return st, (json.loads(b) if b else None)


def jpost(path, body=None, **kw):
    st, _, b = http("POST", path, body or {}, **kw)
    try:
        return st, json.loads(b)
    except Exception:
        return st, {"raw": b[:200].decode("utf-8", "replace")}


ADMIN = ""


def link(txid):
    return EXPL + txid


def start_server(mode):
    env = {**os.environ, "TMPDIR": str(ROOT / ".tmp"), "PORT": str(PORT)}
    llm = "auto" if (os.environ.get("GEMINI_API_KEY") or ENV.get("GEMINI_API_KEY")) else "rules"
    env.update(KASPA_MODE=mode, LLM=os.environ.get("LLM", llm), ANCHOR_EVERY="0", MAX_KAS_PER_HOUR="20",
               DB_PATH=str(ROOT / ".tmp" / f"stage-{mode}-{int(time.time())}.db"))
    if mode == "mock":
        env.update(MOCK_LOOPBACK_OPEN="1", MARKET=env.get("MARKET", "synthetic"))
    (ROOT / ".tmp").mkdir(exist_ok=True)
    log = open(ROOT / ".tmp" / f"stage-server-{mode}.log", "w")
    p = subprocess.Popen([str(ROOT / ".venv/bin/python"), "-m", "uvicorn", "sesamek.app:app", "--host", "127.0.0.1", "--port", str(PORT)],
                         cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    (ROOT / ".tmp" / "server.pid").write_text(str(p.pid))
    for _ in range(90):
        if p.poll() is not None:
            raise RuntimeError("server exited early (see .tmp/stage-server-%s.log)" % mode)
        try:
            if http("GET", "/healthz", timeout=2)[0] == 200:
                return p, env["LLM"]
        except Exception:
            time.sleep(0.5)
    p.terminate()
    raise RuntimeError("server not ready after 45 s")


def stop_server(p):
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(10)
        except Exception:
            p.kill()
    try:
        (ROOT / ".tmp" / "server.pid").unlink()
    except OSError:
        pass
    out("[serveur arrete]")


# ---------------------------------------------------------------- chain preflight / pre-split (live only)
async def chain_state():
    os.environ["KASPA_MODE"] = "testnet"
    from sesamek.config import load_settings
    from sesamek.chain import make_chain, default_split_values
    s = load_settings()
    ch = make_chain(s)
    return s, ch, default_split_values


def exact_counts(s, utxos):
    """How many pre-split UTXOs can pay each price as 1-in/1-out (no change): price + fee <= amount <= price + fee + slack."""
    need = {0.25: 1, 0.2: 3}                      # brief x1, sentiment x3 ; the anchor pays its own change path or an exact 0.2
    have = {}
    for price in need:
        have[price] = sum(1 for u in utxos if price + 0.0010 <= u["amount_kas"] <= price + 0.0070)
    return need, have


async def live_prepare():
    s, ch, dsv = await chain_state()
    bal = await asyncio.wait_for(ch.balance(), 40) / 1e8
    utxos = await asyncio.wait_for(ch.utxo_list(100), 40)
    out(f"    solde agent : {bal:.4f} KAS, {len(utxos)} UTXO(s)")
    if bal < 8:
        raise ConnectionError(f"solde insuffisant ({bal:.2f} KAS)")
    need, have = exact_counts(s, utxos)
    # one exact UTXO per paid call (+ one for the anchor at 0.2): anchor reuses the 0.2 class
    need[0.2] = need[0.2] + 1
    missing = {p: n - have[p] for p, n in need.items() if have[p] < n}
    out(f"    UTXO exacts (sans monnaie rendue) : requis {need}, presents {have}")
    if not missing:
        out("    plan : OK, aucun split necessaire")
        return bal, False
    out(f"    plan : il manque {missing} -> split des UTXO (python -m sesamek.chain split), evite les conflits de monnaie non confirmee")
    t = time.time()
    allv = dsv(s)           # only what this run needs: 1 exact UTXO for the brief, 4 for sentiment x3 + anchor (fewer outputs = lower storage-mass fee)
    vals = [v for v in allv if abs(v / 1e8 - 0.2520352) < 0.003][:1] + [v for v in allv if abs(v / 1e8 - 0.2020352) < 0.003][:4]
    s.max_fee_sompi = max(s.max_fee_sompi, 20_000_000)      # split only: a one-off ~0.09 KAS fee is fine (run total stays < 5 KAS); payments keep the default cap
    out(f"    split : {len(vals)} UTXO exacts {sorted(set(v / 1e8 for v in vals))} KAS")
    r = await asyncio.wait_for(ch.split_utxos(vals), 120)
    out(f"    split envoye : {r}")
    for _ in range(40):
        await asyncio.sleep(3)
        utxos = await ch.utxo_list(100)
        need2, have2 = exact_counts(s, utxos)
        need2[0.2] += 1
        if all(have2[p] >= n for p, n in need2.items()):
            out(f"    split confirme en {time.time() - t:.0f} s : {len(utxos)} UTXO(s), exacts {have2}")
            return bal, True
        out("    ... en attente de confirmation du split")
    raise RuntimeError("split not confirmed after 120 s")


# ---------------------------------------------------------------- the flow (live and replay share it)
def flow(mode):
    live = mode == "testnet"
    txids = []
    st, w0 = jget("/api/wallet")
    bal0 = w0["balance_kas"]
    out(f"    mode serveur : {'REEL testnet-10' if live else 'MOCK (chaine simulee en memoire)'} ; solde agent {bal0:.4f} KAS")
    step("402 brut : l'agent demande /v1/brief sans payer")
    st, hd, body = http("GET", "/v1/brief", headers={"accept": "application/json"})
    out(f"    HTTP {st} Payment Required")
    for k in ("payment-required-v2", "payment-required"):
        if k in {x.lower() for x in hd}:
            out(f"    en-tete {k} : present")
    b = json.loads(body)
    acc = (b.get("accepts") or [{}])[0]
    out("    corps :", json.dumps({"x402Version": b.get("x402Version"), "network": acc.get("network"), "payTo": acc.get("payTo"),
                                   "maxAmountRequired_sompi": acc.get("maxAmountRequired"), "request_id": (acc.get("extra") or {}).get("request_id"),
                                   "resource": acc.get("resource")}, ensure_ascii=False))
    out(f"    prix : {int(acc.get('maxAmountRequired', 0)) / 1e8:.2f} KAS ; le paiement doit porter le request_id dans le payload (anti-rejeu)")
    try:   # economic gate, read-only: the agent refuses a signal that is not worth its price (SKIP is anchored too)
        stg, eg = jget("/api/econ/preview/orderbook")
        if stg == 200:
            out(f"    garde-fou économique (signal orderbook) : {eg['message']}")
    except Exception:
        pass
    done()

    step("achat reel du brief (0,25 KAS) + verification on-chain" if live else "achat du brief (0,25 KAS, chaine simulee) + verification")
    st, k = jpost("/api/demo/killer", timeout=180)
    if st != 200:
        raise RuntimeError(f"killer demo HTTP {st}: {k}")
    p, s_, d = k["pay"], k["brief_summary"], k["decision"]
    txids.append(("x402 pay 0.25 KAS (brief, stage)", p["txid"]))
    out(f"    titre : {s_['headline'][:110]}")
    out(f"    paiement : {p['sompi'] / 1e8:.2f} KAS  txid {p['txid']}")
    out(f"    lien     : {link(p['txid']) if live else '(mock : pas de lien explorateur)'}")
    out(f"    verifie  : deblocage {p['unlock_ms'] / 1000:.1f} s (paiement -> acces), total {k['total_ms'] / 1000:.1f} s")
    done()

    step("decision de l'agent + explication")
    out(f"    sentiment {s_['sentiment']} ({s_['score']}) -> signal fusionne {s_['signal']} (confiance {s_['confidence']}) -> ordre papier {d['action']} ({d.get('reason_code')})")
    out(f"    explication : {k['decision']['llm']['explanation'][:300]}")
    out(f"    fournisseur LLM : {d['llm'].get('explain_provider')}")
    done()

    step("rafale : 3 appels payants /v1/sentiment (0,2 KAS chacun)")
    t = time.time()
    st, r = jpost("/api/agent/burst", {"n": 3, "name": "sentiment"}, timeout=300)
    if st != 200:
        raise RuntimeError(f"burst HTTP {st}: {r}")
    ok = 0
    for i, c in enumerate(r["calls"], 1):
        if "txid" in c:
            ok += 1
            txids.append((f"x402 pay 0.2 KAS (sentiment burst {i}/3, stage)", c["txid"]))
            out(f"    appel {i} : {c['sompi'] / 1e8:.2f} KAS  txid {c['txid']}  deblocage {c['unlock_ms'] / 1000:.1f} s  total {c['total_ms'] / 1000:.1f} s")
            out(f"              {link(c['txid']) if live else '(mock)'}")
        else:
            out(f"    appel {i} : ECHEC {c.get('error')}")
    out(f"    {ok}/3 appels payes en {time.time() - t:.1f} s (moyenne {(r['avg_ms'] or 0) / 1000:.1f} s)")
    if ok < 3:
        raise RuntimeError("burst incomplete")
    done()

    step("ancrage de la racine Merkle des decisions (payload SK1)")
    st, a = jpost("/api/anchor", timeout=180)
    if st != 200:
        raise RuntimeError(f"anchor HTTP {st}: {a}")
    txids.append(("anchor SK1 + merkle root %s (stage)" % a["root"], a["txid"]))
    out(f"    racine {a['root']}  ({a['n']} decision(s))")
    out(f"    txid   {a['txid']}")
    out(f"    lien   {link(a['txid']) if live else '(mock)'}")
    done()

    did = (jget("/api/decisions")[1] or [{}])[0].get("id")
    step("attente d'indexation de l'ancrage (jusqu'a 60 s)" if live else "verification de l'ancrage")
    t = time.time()
    v = None
    while True:
        st, v = jget(f"/api/verify/{did}")
        if v.get("match") is True or time.time() - t > (60 if live else 0):
            break
        out(f"    [{time.time() - t:4.0f} s] en attente d'indexation (REST testnet en retard, normal)...")
        time.sleep(4)
    out(f"    verification de la decision {did} : match={v.get('match')} (racine on-chain {'identique' if v.get('match') else 'non relue'})")
    if v.get("match") is not True:
        out("    ATTENTION : indexation pas finie dans le delai ; le lien explorateur ci-dessus fait foi")
    done()

    step("track record : verification contre la chaine")
    t = time.time()
    tr = None
    for attempt in range(6 if live else 1):
        st, tr = jget("/api/trackrecord", timeout=120)
        sm = tr["summary"]
        if sm["batches_valid"] >= 1 and not sm["batches_pending"]:
            break
        out(f"    en attente d'indexation (lots en attente : {sm['batches_pending']}, valides : {sm['batches_valid']})...")
        time.sleep(10)
    for bt in tr["batches"]:
        out(f"    lot {bt['batch_id']} : {bt['status']}  txid {bt['txid'][:16]}...")
    out(f"    resume : {tr['summary']['batches_valid']}/{tr['summary']['batches']} lot(s) VALID, {tr['summary']['decisions_verified']}/{tr['summary']['decisions_anchored']} decision(s) verifiee(s)")
    valid = tr["summary"]["batches_valid"] >= 1 and tr["summary"]["batches_tampered"] == 0
    out("    ==> TRACK RECORD : " + ("VALID" if valid else "NON VALIDE (voir ci-dessus)"))
    done()

    step("falsification : on modifie une decision (copie en memoire)")
    st, td = jget("/api/trackrecord/tamper-demo", timeout=120)
    out(f"    avant : {td.get('before')}  ->  apres : {td.get('after')}  |  journal reel modifie : {td.get('real_log_modified')}")
    r_ = td.get("result") if isinstance(td.get("result"), dict) else {}
    out(f"    ==> {r_.get('status') or td.get('after')} ({r_.get('reason', '')}) ; racine recalculee != racine on-chain")
    tampered = "TAMPERED" in json.dumps(td)
    done()

    st, w1 = jget("/api/wallet")
    return {"txids": txids, "valid": valid, "tampered": tampered, "match": v.get("match"),
            "bal0": bal0, "bal1": w1["balance_kas"]}


def summary(res, live):
    out("\n" + "=" * 70)
    out("RESUME" + ("" if live else " (REPLAY / MOCK)"))
    out("=" * 70)
    for lab, tx in res["txids"]:
        out(f"  {lab}\n    {tx}\n    {link(tx) if live else '(mock)'}")
    out(f"  decision verifiee on-chain : {res['match']} ; track record VALID : {res['valid']} ; falsification TAMPERED : {res['tampered']}")
    if live:
        spent = res["bal0"] - res["bal1"]
        out(f"  KAS depenses (paiements + frais, hors split) : {spent:.4f} (plafond {SPEND_CAP_KAS}) ; solde final {res['bal1']:.4f} KAS")
    out(f"  duree totale : {time.time() - T0:.0f} s")
    if not live:
        out("  >>> REPLAY / MOCK : aucune transaction reelle dans cette execution (preuves reelles : liens ci-dessus)")


def append_txids(res, hhmm):
    f = ROOT / "pitch" / "txids-tn10.txt"
    lines = [f"# --- ./run.sh stage on testnet-10 ({time.strftime('%d/%m/%Y')} {hhmm} local, log: pitch/stage-run-{hhmm}.log) ---"]
    for lab, tx in res["txids"]:
        lines.append(f"{lab}  {tx}  {link(tx)}")
    lines.append(f"# result: decision match={res['match']}, track record {'VALID' if res['valid'] else 'NOT VALID'}, tamper demo {'TAMPERED' if res['tampered'] else 'n/a'}")
    with open(f, "a") as fh:
        fh.write("\n".join(lines) + "\n")


def replay_proofs():
    f = ROOT / "pitch" / "txids-tn10.txt"
    out("    Preuves REELLES enregistrees sur testnet-10 (pitch/txids-tn10.txt) :")
    for ln in f.read_text().splitlines():
        m = re.search(r"/txs/([0-9a-f]{64})", ln)
        if ln.startswith("#") or not m:
            continue
        out(f"      {ln.split('  ')[0][:100]}\n        {link(m.group(1))}")


def main():
    global ADMIN
    mode = sys.argv[1] if len(sys.argv) > 1 else "live"
    hhmm = time.strftime("%H%M")
    if mode == "replay":
        out("#" * 70)
        out("#  REPLAY / MOCK : plan B. Aucune transaction reelle dans cette execution.")
        out("#  Les preuves reelles ci-dessous ont ete obtenues sur testnet-10 (28/11/2026).")
        out("#" * 70)
        step("preuves reelles enregistrees (testnet-10)")
        replay_proofs()
        done()
        p = None
        try:
            p, llm = start_server("mock")
            out(f"\n    serveur MOCK demarre (LLM={llm}) : memes etapes, chaine simulee, badge MOCK a annoncer")
            res = flow("mock")
            summary(res, False)
        finally:
            stop_server(p)
        return 0 if (res["valid"] and res["tampered"]) else 1
    # ---- live
    out("#" * 70)
    out(f"#  SESAME-K stage demo : Kaspa testnet-10 (reel) ; LLM {'gemini' if (ENV.get('GEMINI_API_KEY') or os.environ.get('GEMINI_API_KEY')) else 'rules'}")
    out("#" * 70)
    ADMIN = os.environ.get("ADMIN_TOKEN") or ENV.get("ADMIN_TOKEN") or ""
    if not ADMIN:
        out("ADMIN_TOKEN absent de .env : mode testnet impossible -> repli")
        return 10
    try:
        if http("GET", "/healthz", timeout=2)[0] == 200:
            out(f"port {PORT} deja occupe : ./run.sh stop d'abord")
            return 3
    except Exception:
        pass
    step("preparation : solde, UTXO exacts, pre-split si besoin")
    try:
        asyncio.run(live_prepare())
    except Exception as e:
        out(f"    testnet injoignable ou fonds insuffisants : {type(e).__name__}: {str(e)[:160]}")
        return 10
    done()
    p = None
    try:
        try:
            p, llm = start_server("testnet")
        except Exception as e:
            out(f"    serveur testnet non demarre : {e}")
            return 10
        out(f"    serveur demarre (testnet, LLM={llm})")
        res = flow("testnet")
        summary(res, True)
        append_txids(res, hhmm)
        out(f"  txids ajoutes a pitch/txids-tn10.txt")
        ok = res["valid"] and res["tampered"] and (res["bal0"] - res["bal1"]) < SPEND_CAP_KAS
        return 0 if ok else 1
    except Exception as e:
        out(f"\nECHEC : {type(e).__name__}: {str(e)[:300]}")
        return 1
    finally:
        stop_server(p)


if __name__ == "__main__":
    sys.exit(main())
