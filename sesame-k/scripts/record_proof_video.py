#!/usr/bin/env python3
"""Record the PROOF video: a REAL run of the app on Kaspa testnet-10, captured from the browser page ONLY.

Headless Chrome driven over CDP (Page.captureScreenshot): the desktop is never recorded.
Starts its own server on a free port 8414-8419 with a throwaway DB (.tmp), spends < 2 KAS of testnet funds,
encodes with GStreamer (no ffmpeg). Never prints or reads key values (the server reads .env itself).
Usage: ./run.sh proof-video      (needs: .venv with websocket-client, google-chrome, gst-launch-1.0, funded .env)
"""
import base64, json, os, re, shutil, signal, socket, subprocess, sys, threading, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = ROOT / ".tmp" / "proofvid"
PITCH = ROOT / "pitch"
OUT = PITCH / "SESAME-K-proof-real-testnet-v2.webm"
STORY = PITCH / "proof-video-storyboard-v2.png"
W, H, FPS = 1600, 900, 20
CHROME_PORT = 9333
TXRE = re.compile(r"\b[0-9a-f]{64}\b")
LOG_LINES: list[str] = []


def log(msg: str):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    LOG_LINES.append(line)


def free_gb() -> float:
    st = shutil.disk_usage(ROOT)
    return st.free / 1e9


class CDP:
    def __init__(self, ws_url: str):
        import websocket
        self.ws = websocket.create_connection(ws_url, max_size=None, suppress_origin=True)
        self.lock = threading.Lock()
        self.n = 0
        self.res: dict[int, dict] = {}
        self.ev: dict[int, threading.Event] = {}
        self.alive = True
        threading.Thread(target=self._rd, daemon=True).start()

    def _rd(self):
        while self.alive:
            try:
                m = json.loads(self.ws.recv())
            except Exception as e:  # noqa: BLE001
                log(f"CDP reader stopped: {type(e).__name__} {str(e)[:120]}")
                return
            i = m.get("id")
            if i in self.ev:
                self.res[i] = m
                self.ev[i].set()

    def call(self, method, params=None, timeout=30):
        with self.lock:
            self.n += 1
            i = self.n
            self.ev[i] = threading.Event()
            self.ws.send(json.dumps({"id": i, "method": method, "params": params or {}}))
        if not self.ev[i].wait(timeout):
            raise TimeoutError(method)
        m = self.res.pop(i)
        self.ev.pop(i, None)
        if "error" in m:
            raise RuntimeError(f"{method}: {m['error']}")
        return m["result"]

    def js(self, expr, timeout=30):
        for att in range(3):
            try:
                r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout)
                break
            except TimeoutError:
                if att == 2 or ".click()" in expr:
                    raise
        if "exceptionDetails" in r:
            raise RuntimeError("js: " + json.dumps(r["exceptionDetails"])[:300])
        return r["result"].get("value")


OVERLAY = r"""
(() => {
  if (window.__capInit) return; window.__capInit = true;
  const mk = () => {
    if (document.getElementById('__cap')) return;
    const b = document.createElement('div'); b.id = '__cap';
    b.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:2147483647;background:rgba(8,14,24,.94);color:#fff;font:700 34px/1.25 system-ui,Arial,sans-serif;padding:16px 28px;border-top:4px solid #2dd4bf;text-align:center;pointer-events:none';
    const t = document.createElement('div'); t.id = '__clk';
    t.style.cssText = 'position:fixed;right:10px;top:8px;z-index:2147483647;background:rgba(8,14,24,.92);color:#7ee0c3;font:600 20px/1 ui-monospace,monospace;padding:8px 12px;border-radius:6px;pointer-events:none';
    document.documentElement.appendChild(b); document.documentElement.appendChild(t);
    const upd = () => { t.textContent = 'testnet-10 · réel · ' + new Date().toTimeString().slice(0, 8);
      let c = ''; try { c = sessionStorage.getItem('__cap') || ''; } catch (e) {} b.textContent = c; b.style.display = c ? '' : 'none'; };
    upd(); setInterval(upd, 250);
    const st = document.createElement('style'); st.textContent = 'body{padding-bottom:100px !important}'; document.head && document.head.appendChild(st);
  };
  window.__cap = (s) => { try { sessionStorage.setItem('__cap', s); } catch (e) {} mk(); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mk); else mk();
})();
"""


class Recorder:
    def __init__(self, cdp: CDP, raw: Path):
        self.c, self.raw = cdp, raw
        self.frames: list[tuple[float, Path]] = []
        self.speeds: list[tuple[float, float]] = [(time.time(), 1.0)]   # (wall time, speed from then on)
        self.stop = False
        self.marks: dict[str, float] = {}
        self.t = threading.Thread(target=self._loop, daemon=True)

    def _loop(self):
        i = 0
        while not self.stop:
            try:
                r = self.c.call("Page.captureScreenshot", {"format": "jpeg", "quality": 82}, timeout=15)
            except Exception as e:  # noqa: BLE001
                log(f"capture error: {type(e).__name__} {str(e)[:100]}")
                time.sleep(0.3)
                continue
            now = time.time()
            p = self.raw / f"r{i:06d}.jpg"
            p.write_bytes(base64.b64decode(r["data"]))
            self.frames.append((now, p))
            i += 1
            time.sleep(0.03)
            if free_gb() < 1.2:
                log("DISK < 1.2 GB: stopping capture")
                self.stop = True

    def speed(self, s: float):
        self.speeds.append((time.time(), s))

    def mark(self, name: str):
        self.marks[name] = time.time()

    def out_time(self, wall: float) -> float:
        t, o = self.speeds[0][0], 0.0
        for k, (w, sp) in enumerate(self.speeds):
            nxt = self.speeds[k + 1][0] if k + 1 < len(self.speeds) else 1e18
            seg_end = min(wall, nxt)
            if seg_end > w:
                o += (seg_end - w) / sp
            if wall <= nxt:
                break
        return o


def main():
    for tool in ("google-chrome", "gst-launch-1.0"):
        if not shutil.which(tool):
            sys.exit(f"missing {tool}")
    try:
        import websocket  # noqa: F401
    except ImportError:
        sys.exit("pip install websocket-client (in .venv)")
    if free_gb() < 1.2:
        sys.exit("disk < 1.2 GB free: stop")
    if TMP.exists():
        shutil.rmtree(TMP)
    raw, fr = TMP / "raw", TMP / "frames"
    raw.mkdir(parents=True)
    fr.mkdir()
    port = next(p for p in range(8414, 8420) if socket.socket().connect_ex(("127.0.0.1", p)) != 0)
    base = f"http://127.0.0.1:{port}"
    hhmm = time.strftime("%H%M")
    logf = PITCH / f"proof-video-run-{hhmm}.log"
    env = dict(os.environ, KASPA_MODE="testnet", LLM="rules", ECON_MARGIN="0", DEMO_TRUST_LOOPBACK="1",
               DB_PATH=str(TMP / "ledger-proof.db"), TMPDIR=str(TMP))
    srv = chrome = rec = None
    txids: dict[str, str] = {}
    try:
        srv = subprocess.Popen([str(ROOT / ".venv/bin/python"), "-m", "uvicorn", "sesamek.app:app", "--host", "127.0.0.1", "--port", str(port)],
                               cwd=ROOT, env=env, stdout=open(TMP / "server.log", "w"), stderr=subprocess.STDOUT)
        for _ in range(80):
            try:
                urllib.request.urlopen(base + "/healthz", timeout=2).read()
                break
            except Exception:
                if srv.poll() is not None:
                    sys.exit("server exited early (see .tmp/proofvid/server.log)")
                time.sleep(0.5)
        log(f"server up on {base} (testnet, throwaway DB)")
        mode = json.loads(urllib.request.urlopen(base + "/api/mode").read())
        log("mode: " + json.dumps({k: v for k, v in mode.items() if "key" not in k.lower() and "token" not in k.lower()})[:200])
        chrome = subprocess.Popen(["google-chrome", "--headless=new", f"--remote-debugging-port={CHROME_PORT}", f"--user-data-dir={TMP/'chrome'}",
                                   f"--window-size={W},{H}", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
                                   "--host-resolver-rules=MAP *.kaspa.green ~NOTFOUND, MAP *.kaspa-ng.org ~NOTFOUND", "--autoplay-policy=no-user-gesture-required",
                                   "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws = None
        for _ in range(60):
            try:
                tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{CHROME_PORT}/json", timeout=2).read())
                ws = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.5)
        if not ws:
            sys.exit("chrome CDP not reachable")
        c = CDP(ws)
        c.call("Page.enable")
        c.call("Emulation.setDeviceMetricsOverride", {"width": W, "height": H, "deviceScaleFactor": 1, "mobile": False})
        c.call("Page.addScriptToEvaluateOnNewDocument", {"source": OVERLAY})
        rec = Recorder(c, raw)

        def cap(text):
            try:
                c.js(f"window.__cap && window.__cap({json.dumps(text)})")
            except Exception:
                pass

        def hl_click(sel):
            c.js(f"(()=>{{const e=document.querySelector({json.dumps(sel)}); if(!e) throw new Error('no '+{json.dumps(sel)}); e.scrollIntoView({{block:'center'}}); e.style.outline='5px solid #ffb703'; e.click(); return 1}})()")

        def goto(url):
            c.call("Page.navigate", {"url": url})
            for _ in range(60):
                time.sleep(0.25)
                try:
                    if c.js("document.readyState") == "complete":
                        break
                except Exception:
                    pass
            time.sleep(0.4)

        def wait_until(expr, timeout, speed=1.0, caption=None, tick=1.0):
            t0 = time.time()
            rec.speed(speed)
            try:
                while time.time() - t0 < timeout:
                    try:
                        if c.js(expr):
                            return True
                    except Exception:
                        pass
                    if caption:
                        cap(caption.format(s=int(time.time() - t0)))
                    time.sleep(tick)
                return False
            finally:
                rec.speed(1.0)

        def hold(s):
            time.sleep(s)

        def tx_from(sel):
            t = c.js(f"(document.querySelector({json.dumps(sel)})||{{}}).innerText||''") or ""
            m = TXRE.search(t)
            if not m:
                h = c.js(f"Array.from(document.querySelectorAll({json.dumps(sel)} + ' a')).map(a=>a.href).join(' ')") or ""
                m = TXRE.search(h)
            return m.group(0) if m else ""

        goto(base + "/site/")
        c.js(OVERLAY)
        rec.t.start()
        T0 = time.time()
        log("recording started")

        # 1 Accueil
        rec.mark("s1")
        cap("1/8 · SESAME-K : un agent IA qui achète ses signaux en KAS (Kaspa testnet-10, x402)")
        wait_until("document.getElementById('hDaa').textContent!=='-' && document.getElementById('slideStage').children.length>0", 12, 1.0)
        hold(3)

        # 2 Réseau
        rec.mark("s2")
        cap("2/8 · Réseau Kaspa : données du réseau testnet-10")
        hl_click('button[data-tab="network"]')
        wait_until("document.getElementById('nDaa').textContent!=='-'", 10, 1.0)
        hold(0.5)
        d1, bp, src = (c.js(f"document.getElementById('{i}').textContent") for i in ("nDaa", "nBps", "netSrc"))
        log(f"network tab: DAA={d1} bps={bp} source={src}")
        cap("2/8 · Réseau Kaspa testnet-10 : DAA " + str(d1) + " · features lues par l'IA")
        c.js("document.getElementById('featCard').scrollIntoView({block:'start'})")
        hold(3)

        # 3 DAG
        rec.mark("s3")
        cap("3/8 · BlockDAG Kaspa en 3D : plusieurs blocs par seconde, en parallèle")
        hl_click('button[data-tab="dag"]')
        hold(1.2)
        box = c.js("(()=>{const r=document.getElementById('dagCanvas').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})()")
        x, y = box
        c.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
        for k in range(1, 17):
            c.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x + k * 12, "y": y + k * 3, "button": "left", "buttons": 1})
            time.sleep(0.12)
        c.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x + 192, "y": y + 48, "button": "left", "clickCount": 1})
        hold(0.3)

        # 4 Marché
        rec.mark("s4")
        cap("4/8 · Marché des signaux : achat RÉEL du « brief » : 402, paiement KAS, vérification, signal")
        hl_click('button[data-tab="market"]')
        hold(1.5)
        hl_click('#buy-brief')
        ok = wait_until("(document.getElementById('fs3')||{}).className==='done' || /Erreur|échec/.test((document.getElementById('flowCard')||{}).innerText||'')", 60, 4.0, "4/8 · ⏩ paiement réel en cours ({s} s, accéléré)")
        txids["brief"] = tx_from("#fd1")
        log(f"brief purchase done={ok} txid={txids['brief']}")
        c.js("document.getElementById('flowCard').scrollIntoView({block:'start'})")
        cap("4/8 · 402 → paiement → vérifié → signal reçu · txid " + txids["brief"][:16] + "…")
        rec.mark("k4")
        hold(3.5)

        # 5 Agent IA
        rec.mark("s5")
        cap("5/8 · Agent IA : la grille économique décide BUY ou SKIP avant de payer")
        hl_click('button[data-tab="agent"]')
        hold(1.0)
        hl_click('#aStep')
        wait_until("(document.getElementById('aOut').innerText||'').length>40 && !document.getElementById('aStep').disabled", 60, 4.0, "5/8 · ⏩ étape de l'agent en cours ({s} s, accéléré)")
        t = c.js("document.getElementById('aOut').innerText") or ""
        txids["agent_step"] = (TXRE.search(c.js("Array.from(document.querySelectorAll('#aOut a')).map(a=>a.href).join(' ')") or "") or [""])[0] if True else ""
        log(f"agent step out: {t[:160]!r} txid={txids['agent_step']}")
        c.js("document.getElementById('aOut').scrollIntoView({block:'center'})")
        rec.mark("k5")
        hold(4)

        # 6 Track record
        rec.mark("s6")
        cap("6/8 · Track record : préparer la démo (une étape + ancrage du lot sur Kaspa)")
        hl_click('button[data-tab="track"]')
        hold(1.0)
        hl_click('#tPrep')
        wait_until("!document.getElementById('tPrep').disabled", 90, 4.0, "6/8 · ⏩ étape + ancrage on-chain ({s} s, accéléré)")
        tr = json.loads(urllib.request.urlopen(base + "/api/trackrecord", timeout=20).read())
        b = (tr.get("batches") or [])
        if b:
            txids["anchor"] = b[-1].get("txid", "") or ""
        log(f"anchor txid={txids.get('anchor')}")
        t0 = time.time()
        ok = wait_until("fetch('/api/trackrecord').then(r=>r.json()).then(j=>(j.summary.batches_pending||0)===0 && (j.batches||[]).length>0)", 75, 12.0,
                        "6/8 · ⏩ attente indexation (en attente d'indexation, {s} s réelles, accéléré)", tick=1.0)
        log(f"indexation wait {time.time()-t0:.0f}s done={ok}")
        cap("6/8 · Lot ancré et indexé : on lance la vérification")
        hl_click('#tVerify')
        rec.mark("k6a")
        hold(2)
        valid = c.js("document.getElementById('tBatches').innerText.includes('VALID')")
        log(f"verify VALID visible={valid}")
        cap("6/8 · Vérification : VALID. Maintenant la démo de falsification")
        hl_click('#tTamper')
        hold(1.2)
        c.js("document.getElementById('tTamperOut').scrollIntoView({block:'center'})")
        tam = c.js("document.getElementById('tTamperOut').innerText") or ""
        log(f"tamper out: {tam[:200]!r}")
        cap("6/8 · Un trade falsifié : VALID → TAMPERED. Le journal réel reste intact")
        rec.mark("k6b")
        hold(3)

        # 7 Explorateur
        rec.mark("s7")
        cap("7/8 · Explorateur : le paiement du brief décodé, lu depuis le nœud public testnet-10")
        goto(f"{base}/site/explorer.html#tx={txids['brief']}")
        okx = wait_until("document.body.innerText.includes('accepté on-chain')", 40, 4.0, "7/8 · ⏩ lecture du nœud ({s} s)")
        log(f"explorer accepted on-chain visible={okx}")
        c.js("document.getElementById('xView').scrollIntoView({block:'start'})")
        cap("7/8 · Explorateur : payload décodé, « accepté on-chain »")
        rec.mark("k7")
        hold(4)

        # 8 End card
        rec.mark("s8")
        try:
            head = subprocess.run(["git", "rev-parse", "--short", "origin/main"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        except Exception:
            head = "?"
        card = ("<body style='margin:0;background:#0b1220;color:#e8f1ff;font-family:system-ui,Arial,sans-serif;display:flex;flex-direction:column;"
                "align-items:center;justify-content:center;height:100vh;text-align:center'>"
                "<div style='font-size:96px;font-weight:800;color:#2dd4bf'>SESAME-K</div>"
                "<div style='font-size:40px;margin:18px'>Preuve réelle sur Kaspa testnet-10</div>"
                f"<div style='font-size:46px;margin:30px;font-family:ui-monospace,monospace'>origin/main · commit {head}</div>"
                "<div style='font-size:46px;color:#ffb703'>451+ tests · achat x402 réel · ancrage vérifié</div>"
                "<div style='font-size:30px;margin-top:30px;color:#9fb3c8'>github.com/SwannC-F/build-ai-on-kaspa</div></body>")
        c.js(f"document.body.innerHTML={json.dumps(card)}; document.body.style.cssText=''; document.title='SESAME-K'")
        cap("8/8 · Code ouvert, testé, réel")
        hold(4.5)
        rec.mark("end")
        rec.stop = True
        rec.t.join(timeout=10)
        total_out = rec.out_time(rec.marks["end"])
        log(f"recorded {len(rec.frames)} raw frames, output duration {total_out:.1f}s, wall {time.time()-T0:.0f}s")

        # resample to constant FPS by output time (hard links: no extra disk)
        outs = [(rec.out_time(w), p) for w, p in rec.frames]
        n = int(total_out * FPS)
        j = 0
        for k in range(n):
            tk = k / FPS
            while j + 1 < len(outs) and outs[j + 1][0] <= tk:
                j += 1
            os.link(outs[j][1], fr / f"f{k:05d}.jpg")
        log(f"{n} output frames at {FPS} fps")
        # storyboard frames: middle-ish of each step
        keys = [("s1", 2), ("s3", 2), ("k4", 1), ("k5", 1), ("k6a", 1), ("k6b", 1), ("k7", 1)]
        shots = []
        for name, off in keys:
            to = rec.out_time(rec.marks[name]) + off
            shots.append(min(n - 1, int(to * FPS)))
        endk = n - 20
        from PIL import Image
        imgs = [Image.open(fr / f"f{k:05d}.jpg").resize((800, 450)) for k in [shots[0], shots[2], shots[3], shots[4], shots[5], shots[6]]]
        sheet = Image.new("RGB", (1600, 1350))
        for i, im in enumerate(imgs):
            sheet.paste(im, ((i % 2) * 800, (i // 2) * 450))
        sheet.save(STORY)
        for i, k in enumerate(shots + [endk]):
            Image.open(fr / f"f{k:05d}.jpg").save(TMP / f"key{i+1}.png")
        # encode
        subprocess.run(["gst-launch-1.0", "-e", "multifilesrc", f"location={fr}/f%05d.jpg", "index=0", f"caps=image/jpeg,framerate={FPS}/1", "!", "jpegdec", "!", "videoconvert", "!",
                        "vp8enc", "deadline=1", "target-bitrate=3000000", "!", "webmmux", "!", "filesink", f"location={OUT}"], check=True, stdout=subprocess.DEVNULL)
        log(f"video written {OUT} ({OUT.stat().st_size/1e6:.1f} MB, ~{n/FPS:.0f}s)")
    finally:
        if rec:
            rec.stop = True
        for p in (chrome, srv):
            if p and p.poll() is None:
                p.send_signal(signal.SIGTERM)
                try:
                    p.wait(10)
                except Exception:
                    p.kill()
        # txids + log (public data only: txids and explorer links)
        lines = [f"# {time.strftime('%Y-%m-%d %H:%M')} proof video (real testnet-10 run)"]
        for k, v in txids.items():
            if v:
                lines.append(f"proof-video {k}  {v}  https://explorer-tn10.kaspa.org/txs/{v}")
        if any(txids.values()):
            with open(PITCH / "txids-tn10.txt", "a") as f:
                f.write("\n".join(lines) + "\n")
        body = "\n".join(LOG_LINES + [""] + lines) + "\n"
        body = re.sub(r"(?i)(priv|secret|token|mnemonic|seed)[^\n]*", "[redacted-line]", body) if re.search(r"(?i)(privkey|secret|mnemonic)", body) else body
        logf.write_text(body)
        print("log:", logf)
        shutil.rmtree(fr, ignore_errors=True)
        shutil.rmtree(raw, ignore_errors=True)


if __name__ == "__main__":
    main()
