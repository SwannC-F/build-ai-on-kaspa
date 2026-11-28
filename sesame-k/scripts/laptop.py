#!/usr/bin/env python3
"""Laptop helpers for the live demo: init-env | preflight | warmup | token-copy. Testnet-10 only.

init-env   : creates .env (chmod 600) with FRESH testnet keys. Prints ONLY the public agent address. Never overwrites.
preflight  : T-30 checklist, French green/red lines, exit 1 on blockers (each red line prints its fix).
warmup     : one agent step + one anchor on testnet, wait for indexation, verify track record VALID. Spends < 1 KAS.
token-copy : copies ADMIN_TOKEN to the clipboard without printing it.
No key, token or secret value is ever printed (outputs are scrubbed against the .env secrets).
"""
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
REST = "https://api-tn10.kaspa.org"
EXPL = "https://explorer-tn10.kaspa.org/txs/"
MIN_BALANCE_KAS = 2.0
FUND_KAS = 5
SOMPI = 100_000_000
PORT = int(os.environ.get("PORT", "8402"))
SECRET_KEYS = ("ADMIN_TOKEN", "KASPA_PRIVKEY", "SERVER_PRIVKEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")
_SECRETS: list = []


def out(*a):
    s = " ".join(str(x) for x in a)
    for sec in _SECRETS:
        s = s.replace(sec, "***")
    print(s, flush=True)


def load_env(path=None) -> dict:
    """Same parser as the server (sesamek.config), with a tiny fallback so preflight works before deps are installed."""
    p = Path(path) if path else ROOT / ".env"
    try:
        from sesamek.config import read_env_file
        return read_env_file(p)
    except Exception:
        d = {}
        if p.exists():
            for ln in p.read_text().splitlines():
                m = re.match(r"\s*(?:export\s+)?([A-Za-z0-9_]+)\s*=\s*(.*)", ln)
                if m and not ln.lstrip().startswith("#"):
                    d[m.group(1)] = re.split(r"\s#", m.group(2).strip())[0].strip().strip("\"'")
        return d


def _arm_scrub(env: dict):
    _SECRETS[:] = [v for k in SECRET_KEYS if len(v := (env.get(k) or "")) >= 6]


# ------------------------------------------------------------------ init-env
def render_env(example: str, values: dict) -> str:
    """Fill KEY= lines of .env.example with values; append keys that the template does not have. No inline comments."""
    seen, lines = set(), []
    for ln in example.splitlines():
        m = re.match(r"^([A-Z0-9_]+)=(.*)$", ln)
        if m and m.group(1) in values:
            lines.append(f"{m.group(1)}={values[m.group(1)]}")
            seen.add(m.group(1))
        else:
            lines.append(ln)
    for k, v in values.items():
        if k not in seen:
            lines.append(f"{k}={v}")
    return "\n".join(lines) + "\n"


def fresh_keypair():
    """(privkey_hex, kaspatest address). PrivateKey.to_address('testnet'): the string 'testnet-10' fails in the SDK."""
    from kaspa import PrivateKey
    while True:
        h = secrets.token_hex(32)
        try:
            k = PrivateKey(h)
            addr = k.to_address("testnet").to_string()
            break
        except Exception:
            continue                      # out-of-range scalar (probability ~2^-128): draw again
    if not addr.startswith("kaspatest:"):
        raise RuntimeError("unexpected address prefix")
    return h, addr


def init_env(root: Path = ROOT) -> int:
    env_path, example = root / ".env", root / ".env.example"
    if env_path.exists():
        out("REFUSE : .env existe deja (aucune cle ecrasee). Supprime-le toi-meme si tu veux repartir de zero.")
        return 2
    if not example.exists():
        out("ERREUR : .env.example introuvable")
        return 2
    try:
        agent_pk, agent_addr = fresh_keypair()
        server_pk, server_addr = fresh_keypair()
    except ImportError:
        out("ERREUR : SDK kaspa absent. Lance d'abord ./run.sh setup")
        return 2
    values = {"KASPA_MODE": "testnet", "KASPA_NETWORK": "testnet-10", "KASPA_PRIVKEY": agent_pk,
              "KASPA_ADDRESS": agent_addr, "SERVER_ADDR": server_addr, "SERVER_PRIVKEY": server_pk,
              "ADMIN_TOKEN": secrets.token_urlsafe(24),
              "DEMO_TRUST_LOOPBACK": "1"}
    fd = os.open(env_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)      # created 600, never world-readable
    with os.fdopen(fd, "w") as fh:
        fh.write(render_env(example.read_text(), values))
    os.chmod(env_path, 0o600)
    out(f"Adresse agent (publique) : {agent_addr}")
    out(f"-> envoie cette adresse pour être financé (≥ {FUND_KAS} KAS testnet).")
    out("(.env cree en mode 600 ; les cles ne quittent jamais cette machine, ne les copie nulle part)")
    return 0


# ------------------------------------------------------------------ preflight
GREEN, RED, WARN = "OK", "KO", "!!"


def parse_balance(payload) -> float:
    """api-tn10 /addresses/<a>/balance -> KAS. Tolerates str/bytes JSON, missing key, junk."""
    try:
        if isinstance(payload, (bytes, str)):
            payload = json.loads(payload)
        return int(payload.get("balance", 0)) / SOMPI
    except Exception:
        return 0.0


def parse_utxos(payload) -> list:
    """api-tn10 /addresses/<a>/utxos -> list of amounts in KAS (largest first)."""
    try:
        if isinstance(payload, (bytes, str)):
            payload = json.loads(payload)
        return sorted((int((u.get("utxoEntry") or {}).get("amount", 0)) / SOMPI for u in payload), reverse=True)
    except Exception:
        return []


def env_issues(path: Path) -> list:
    """List of (level, message, fix) for the .env file itself (existence, mode 600, required keys, testnet only)."""
    if not path.exists():
        return [(RED, ".env absent", "./run.sh init-env")]
    res = []
    mode = path.stat().st_mode & 0o777
    if mode != 0o600:
        res.append((RED, f".env en mode {mode:o} (doit etre 600)", "chmod 600 .env"))
    else:
        res.append((GREEN, ".env present, mode 600", ""))
    e = load_env(path)
    if (e.get("KASPA_MODE") or "").lower() != "testnet":
        res.append((WARN, "KASPA_MODE n'est pas 'testnet' dans .env (warmup et demo-day forcent testnet)", ""))
    if not e.get("KASPA_PRIVKEY") or not (e.get("KASPA_ADDRESS") or "").startswith("kaspatest:"):
        res.append((RED, "cle ou adresse testnet manquante dans .env", "supprime .env puis ./run.sh init-env"))
    if not e.get("ADMIN_TOKEN"):
        res.append((RED, "ADMIN_TOKEN manquant (obligatoire en testnet)", "supprime .env puis ./run.sh init-env"))
    for k, v in e.items():
        if k in ("KASPA_PRIVKEY", "KASPA_ADDRESS") and "#" in v:
            res.append((RED, f"{k} contient un '#' (commentaire colle a la valeur)", "retire le commentaire de la ligne"))
    return res


def http_get(url, timeout=12):
    req = urllib.request.Request(url, headers={"user-agent": "sesame-k-preflight"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def port_free(port=PORT) -> bool:
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)     # a just-stopped server leaves TIME_WAIT: not "busy"
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def preflight(root: Path = ROOT, fetch=http_get) -> int:
    lines = []                     # (level, msg, fix)

    def add(level, msg, fix=""):
        lines.append((level, msg, fix))

    v = sys.version_info
    add(GREEN if v >= (3, 10) else RED, f"Python {v.major}.{v.minor}.{v.micro}" + ("" if v >= (3, 10) else " (>= 3.10 requis)"),
        "sudo apt install python3 python3-venv" if v < (3, 10) else "")
    missing = []
    for mod in ("kaspa", "fastapi", "uvicorn", "httpx", "mcp"):
        try:
            __import__(mod)
        except Exception:
            missing.append(mod)
    if (root / ".venv").exists() and Path(sys.prefix).resolve() != (root / ".venv").resolve():
        add(WARN, "preflight lance hors du venv (.venv)", "utilise ./run.sh preflight")
    add(GREEN if not missing else RED, "dependances importables (kaspa, fastapi, uvicorn, httpx, mcp)" if not missing
        else "dependances manquantes : " + ", ".join(missing), "./run.sh setup")
    lines.extend(env_issues(root / ".env"))
    env = load_env(root / ".env") if (root / ".env").exists() else {}
    _arm_scrub(env)
    rest = (env.get("KASPA_REST") or REST).rstrip("/")
    addr = env.get("KASPA_ADDRESS", "")
    reach = False
    try:
        st, _ = fetch(rest + "/info/network")
        reach = st == 200
    except Exception:
        reach = False
    host = re.sub(r"^https?://", "", rest)
    add(GREEN if reach else RED, f"{host} joignable" if reach else f"{host} injoignable",
        "verifie le wifi (partage de connexion du telephone en secours) puis relance ; sinon Plan B : ./run.sh stage-replay")
    if reach and addr.startswith("kaspatest:"):
        try:
            _, b = fetch(f"{rest}/addresses/{addr}/balance")
            bal = parse_balance(b)
            _, u = fetch(f"{rest}/addresses/{addr}/utxos")
            ut = parse_utxos(u)
            add(GREEN if bal >= MIN_BALANCE_KAS else RED, f"solde agent {bal:.4f} KAS (>= {MIN_BALANCE_KAS:g} requis)",
                "" if bal >= MIN_BALANCE_KAS else f"envoie l'adresse agent pour financement (>= {FUND_KAS} KAS) : {addr}")
            if ut:
                add(GREEN if len(ut) >= 3 else WARN, f"{len(ut)} UTXO(s), plus gros {ut[0]:.3f} KAS" + ("" if len(ut) >= 3 else " (peu de UTXO : l'achat marche, un peu plus lent)"),
                    "" if len(ut) >= 3 else "optionnel : .venv/bin/python -m sesamek.chain split")
            else:
                add(RED if bal >= MIN_BALANCE_KAS else WARN, "aucun UTXO sur l'adresse agent", "attends l'arrivee des fonds (indexeur ~10-30 s) puis relance")
        except Exception as e:
            add(RED, f"lecture du solde impossible ({type(e).__name__})", "relance dans quelques secondes")
    add(GREEN if port_free() else RED, f"port {PORT} libre" if port_free() else f"port {PORT} occupe", "./run.sh stop (ou ferme l'autre serveur)")
    wasm = root / "web" / "vendor" / "kaspa"
    ok_w = (wasm / "kaspa_bg.wasm").exists() and (wasm / "kaspa.js").exists()
    add(GREEN if ok_w else RED, "WASM kaspa (web/vendor/kaspa) present" if ok_w else "WASM kaspa manquant",
        "git checkout -- web/vendor/kaspa (ou re-clone le depot)")
    for rel, label in (("pitch/SESAME-K-Pitch-v3.pdf", "deck v3 PDF"), ("pitch/SESAME-K-explainer-20s.webm", "video plan B"),
                       ("pitch/PROOFS.md", "PROOFS.md")):
        ok = (root / rel).exists()
        add(GREEN if ok else RED, f"{label} present" if ok else f"{label} manquant ({rel})", "git pull / re-clone le depot")
    gem = bool(env.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY"))
    add(GREEN if gem else WARN, "cle Gemini presente (LLM=auto)" if gem else "pas de cle Gemini : LLM=rules (regles, pas d'explication Gemini) ; optionnel",
        "" if gem else "optionnel : ajoute GEMINI_API_KEY=... dans .env")
    for level, msg, fix in lines:
        out(f"[{level}] {msg}")
        if level == RED and fix:
            out(f"      -> {fix}")
    blockers = sum(1 for lv, _, _ in lines if lv == RED)
    out("")
    if blockers:
        out(f"PREFLIGHT : {blockers} point(s) bloquant(s) ci-dessus. Corrige puis relance ./run.sh preflight.")
        return 1
    out("PREFLIGHT : tout est vert. Suite : ./run.sh warmup puis ./run.sh demo-day")
    return 0


# ------------------------------------------------------------------ warmup
def _req(method, path, body=None, headers=None, timeout=120):
    h = {"content-type": "application/json", **(headers or {})}
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"null")
        except Exception:
            return e.code, None


def warmup(root: Path = ROOT) -> int:
    env = load_env(root / ".env")
    _arm_scrub(env)
    adm = {"X-Admin-Token": env.get("ADMIN_TOKEN", "")}
    if not env.get("ADMIN_TOKEN") or not env.get("KASPA_PRIVKEY"):
        out("ERREUR : .env testnet absent. ./run.sh init-env puis ./run.sh preflight")
        return 2
    try:
        st, _ = http_get((env.get("KASPA_REST") or REST).rstrip("/") + "/info/network", timeout=10)
        if st != 200:
            raise OSError(st)
    except Exception:
        out("TESTNET INJOIGNABLE : warmup impossible. Verifie le wifi (partage de connexion du telephone).")
        out("Plan B sans reseau : ./run.sh stage-replay  (et la video pitch/SESAME-K-explainer-20s.webm)")
        return 10
    if not port_free():
        out(f"port {PORT} occupe : ./run.sh stop d'abord")
        return 3
    (root / ".tmp").mkdir(exist_ok=True)
    e = {**os.environ, "TMPDIR": str(root / ".tmp"), "KASPA_MODE": "testnet", "ECON_MARGIN": "0", "ANCHOR_EVERY": "0",
         "LLM": os.environ.get("LLM") or ("auto" if env.get("GEMINI_API_KEY") else "rules"), "PORT": str(PORT)}
    log = open(root / ".tmp" / "warmup-server.log", "w")
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "sesamek.app:app", "--host", "127.0.0.1", "--port", str(PORT)],
                         cwd=root, env=e, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(90):
            if p.poll() is not None:
                out("serveur arrete trop tot, voir .tmp/warmup-server.log")
                return 4
            try:
                if _req("GET", "/healthz", timeout=2)[0] == 200:
                    break
            except Exception:
                time.sleep(0.5)
        else:
            out("serveur pas pret apres 45 s")
            return 4
        st, w = _req("GET", "/api/wallet")
        b0 = (w or {}).get("balance_kas", 0)
        out(f"solde agent avant : {b0:.4f} KAS")
        if b0 < MIN_BALANCE_KAS:
            out(f"solde insuffisant (< {MIN_BALANCE_KAS:g} KAS) : fais financer l'adresse agent (./run.sh preflight l'affiche) puis relance")
            return 1
        t = time.time()
        st, r = _req("POST", "/api/agent/step", headers=adm, timeout=180)
        if st != 200 or not isinstance(r, dict):
            out(f"ECHEC agent step HTTP {st} : {str(r)[:200]}")
            return 1
        d = r.get("decision") or {}
        txids = []
        out(f"agent step OK en {time.time() - t:.1f} s : action {d.get('action')} ({d.get('reason_code') or ''})")
        for key in ("bought", "payments", "signals_bought"):
            for tx in (d.get(key) or []):
                if isinstance(tx, dict) and tx.get("txid"):
                    txids.append((f"paiement signal {tx.get('name', '')}".strip(), tx["txid"]))
        st, a = _req("POST", "/api/anchor", headers=adm, timeout=180)
        if st != 200:
            out(f"ECHEC ancrage HTTP {st} : {str(a)[:200]}")
            return 1
        txids.append(("ancrage SK1", a["txid"]))
        out(f"ancrage : racine {a.get('root')} ({a.get('n')} decision(s))")
        t = time.time()
        valid, sm = False, {}
        while time.time() - t <= 60:
            st, tr = _req("GET", "/api/trackrecord", timeout=120)
            sm = (tr or {}).get("summary", {})
            if sm.get("batches_valid", 0) >= 1 and not sm.get("batches_pending") and not sm.get("batches_tampered"):
                valid = True
                break
            out(f"  [{time.time() - t:3.0f} s] attente d'indexation (en attente {sm.get('batches_pending')}, valides {sm.get('batches_valid')})...")
            time.sleep(5)
        st, w = _req("GET", "/api/wallet")
        b1 = (w or {}).get("balance_kas", 0)
        for lab, tx in txids:
            out(f"  {lab} : {EXPL}{tx}")
        out(f"variation du solde : {b0 - b1:+.4f} KAS (indexeur en retard : peut inclure d autres mouvements) ; solde {b1:.4f} KAS")
        _append_txids(root, txids, valid)
        if valid:
            out("TRACK RECORD : VALID. L'onglet « Track record » le montrera directement sur scene.")
            return 0
        out("TRACK RECORD : pas encore VALID (indexeur lent). Relance ./run.sh warmup dans 2 min, ou plan B : ./run.sh stage-replay")
        return 1
    finally:
        p.terminate()
        try:
            p.wait(10)
        except Exception:
            p.kill()
        log.close()
        out("[serveur arrete]")


def _append_txids(root: Path, txids, valid):
    f = root / "pitch" / "txids-tn10.txt"
    if not txids or not f.parent.exists() or not os.environ.get("WARMUP_RECORD"):
        return
    lines = [f"# --- ./run.sh warmup on testnet-10 ({time.strftime('%d/%m/%Y %H:%M')} local) ---"]
    lines += [f"warmup: {lab}  {tx}  {EXPL}{tx}" for lab, tx in txids]
    lines.append(f"# result: track record {'VALID' if valid else 'not yet VALID'}")
    with open(f, "a") as fh:
        fh.write("\n".join(lines) + "\n")


# ------------------------------------------------------------------ token-copy
def token_copy(root: Path = ROOT) -> int:
    tok = load_env(root / ".env").get("ADMIN_TOKEN", "")
    if not tok:
        return 2
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=tok.encode(), check=True, timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                out("jeton admin copie dans le presse-papiers (colle-le dans le champ « jeton admin » du site, AVANT la scene)")
                return 0
            except Exception:
                continue
    return 1


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "init-env":
        return init_env()
    if cmd == "preflight":
        return preflight()
    if cmd == "warmup":
        return warmup()
    if cmd == "token-copy":
        return token_copy()
    out("usage: laptop.py init-env | preflight | warmup | token-copy")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
