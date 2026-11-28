// SESAME-K: BlockDAG 3D view. Vanilla JS, canvas 2D, hand-written 3D math (no library, no CDN).
// Time runs along the depth axis (newest block in front), parallel blocks sit in lanes. Read-only: the only network calls
// are same-origin (/api/state for our payments/anchors, /api/x402/buy for the admin-gated simulated payment in testnet).
const $ = id => document.getElementById(id);
const EXPLORER = "https://explorer-tn10.kaspa.org";

const MAXN = 400;            // cap of ordinary blocks alive at once
const MAXAGE = 40;           // seconds before an ordinary block has faded out
const MAXAGE_HL = 100;       // our own transactions stay visible longer
const SPEED = 0.5;          // world units of depth per second
const LANES = 7, SPACING = 2.3;
const COL = {blk: [92, 170, 255], pay: [45, 212, 191], anc: [251, 191, 36]};
const clamp = (v, a, b) => v < a ? a : v > b ? b : v;
const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

function sprite(c, size = 64) {                    // pre-rendered glow: one drawImage per block instead of one gradient
  const cv = document.createElement("canvas"); cv.width = cv.height = size;
  const g = cv.getContext("2d"), r = size / 2, gr = g.createRadialGradient(r, r, 0, r, r, r);
  gr.addColorStop(0, "rgba(255,255,255,1)"); gr.addColorStop(0.18, rgba(c, 0.95)); gr.addColorStop(0.5, rgba(c, 0.28)); gr.addColorStop(1, rgba(c, 0));
  g.fillStyle = gr; g.fillRect(0, 0, size, size); return cv;
}

export function createDag(env) {
  // env: {api, needTok, getMode, getNet, esc, fmt}
  const cv = $("dagCanvas"), ctx = cv.getContext("2d", {alpha: true});
  const S = {blk: sprite(COL.blk), pay: sprite(COL.pay), anc: sprite(COL.anc)};
  let W = 300, H = 300, DPR = 1, running = false, raf = 0, last = 0;
  let yaw = 0.55, pitch = 0.32, dist = 27, auto = !matchMedia("(prefers-reduced-motion: reduce)").matches, idleUntil = 0;
  let lastAttach = 0, nodes = [], pulses = [], rings = [], seq = 0, acc = 0, lastClean = 0;
  let pending = [], seen = new Set(), selected = null, lastPoll = 0, polling = false;
  let daaBase = null, daaT = 0, daaVal = null, lastNetSig = "";
  let proj = [];               // per frame: hit-test list of highlighted blocks

  const now = () => performance.now() / 1000;

  // ---------- model ----------
  function spawn(born, role, txid, url) {
    const tips = [];
    for (let i = nodes.length - 1; i >= 0 && tips.length < 6; i--) { const n = nodes[i]; if (!n.dead && born - n.born < 0.55) tips.push(n); else if (born - n.born >= 0.55) break; }
    if (!tips.length && nodes.length) tips.push(nodes[nodes.length - 1]);
    const k = Math.min(tips.length, Math.random() < 0.4 ? 1 : Math.random() < 0.67 ? 2 : 3), parents = [];
    const pool = tips.slice(); while (parents.length < k) parents.push(pool.splice((Math.random() * pool.length) | 0, 1)[0]);
    let lane = parents.length ? parents[0].lane + ((Math.random() * 3) | 0) - 1 : (LANES >> 1);
    lane = clamp(lane, 0, LANES - 1);
    const n = {id: ++seq, born, lane, x: (lane - (LANES - 1) / 2) * SPACING + (Math.random() - 0.5) * 0.5,
      y: (((lane * 7 + seq) % 3) - 1) * 0.55 + (Math.random() - 0.5) * 0.5, parents, role: role || null, txid: txid || null, url: url || null,
      dead: false, sx: 0, sy: 0, s: 1, z2: 1, a: 0};
    nodes.push(n); return n;
  }
  function seed() {                 // backfill so the scene is never empty on first view
    nodes = []; pulses = []; rings = []; const t = now(); let b = t - 24;
    while (b < t) { spawn(b); b += 0.1 + Math.random() * 0.05; }
  }
  function alive(n, t) { return !n.dead && (t - n.born) < (n.role ? MAXAGE_HL : MAXAGE); }
  function clean(t) {
    let plain = 0; for (let i = nodes.length - 1; i >= 0; i--) { const n = nodes[i]; if (!n.role && alive(n, t)) { if (++plain > MAXN) n.dead = true; } }
    nodes = nodes.filter(n => { if (!alive(n, t)) { n.dead = true; return false; } return true; });
    pulses = pulses.filter(p => t - p.t0 < p.dur + 0.1); rings = rings.filter(r => t - r.t0 < 1.0);
    if (selected && selected.dead) { selected = null; $("dagInfo").hidden = true; }
  }
  function enqueue(role, txid, url) { pending.push({role, txid, url}); }
  function attach(t) {              // give the next real block to a queued transaction of ours
    const p = pending.shift(); const n = spawn(t, p.role, p.txid, p.url);
    pulses.push({node: n, t0: t, dur: p.role === "anc" ? 1.5 : 1.15, role: p.role, off: [(Math.random() < 0.5 ? -1 : 1) * (7 + Math.random() * 3), 3 + Math.random() * 2, 5 + Math.random() * 3]});
  }

  // ---------- data from the app ----------
  async function poll() {
    if (polling) return; polling = true;
    try {
      const r = await env.api("/api/state");
      if (r.ok && r.data) {
        const pays = (r.data.payments || []).filter(p => p.accepted !== 0).slice().reverse(), bats = (r.data.batches || []).slice().reverse();
        const first = seen.size === 0;
        for (const p of pays) if (p.txid && !seen.has(p.txid)) { seen.add(p.txid); if (!first || pending.length < 10) enqueue("pay", p.txid, null); }
        for (const b of bats) if (b.txid && !seen.has("a:" + b.txid)) { seen.add("a:" + b.txid); if (!first || pending.length < 10) enqueue("anc", b.txid, b.url || null); }
       
        // counters come from the API (what the server holds); simulated ones are added on top
        S.apiPay = pays.length; S.apiAnc = bats.length; paintOurs();
      }
    } catch (e) { /* offline: keep going */ }
    polling = false;
  }
  function paintOurs() {
    const p = (S.apiPay || 0) + (S.simPay || 0), a = S.apiAnc || 0;
    $("dagOurs").textContent = `nos tx : ${p} paiement${p > 1 ? "s" : ""}, ${a} ancrage${a > 1 ? "s" : ""}`;
  }

  // ---------- 3D ----------
  function project(n, t, cy, sy_, cp, sp, cx, cyy, F) {
    const wz = -(t - n.born) * SPEED, X = n.x, Y = n.y, Z = wz + 9;            // orbit centre is 9 units behind the head
    const x1 = X * cy + Z * sy_, z1 = -X * sy_ + Z * cy, y2 = Y * cp - z1 * sp, z2 = Y * sp + z1 * cp + dist;
    n.z2 = z2; if (z2 < 1) { n.vis = false; return; }
    n.vis = true; n.s = F / z2; n.sx = cx + x1 * n.s; n.sy = cyy - y2 * n.s;
  }
  function projPoint(X, Y, Z, cy, sy_, cp, sp, cx, cyy, F) {
    const x1 = X * cy + Z * sy_, z1 = -X * sy_ + Z * cy, y2 = Y * cp - z1 * sp, z2 = Y * sp + z1 * cp + dist;
    const s = F / z2; return {x: cx + x1 * s, y: cyy - y2 * s, z: z2, s};
  }
  const fogOf = z2 => clamp((dist + 17 - z2) / 34, 0.06, 1);

  function frame(ts) {
    raf = 0; if (!running) return;
    const t = now(); let dt = t - last; last = t;
    if (document.hidden) { return; }
    if (dt > 1.5) { nodes = nodes.filter(n => n.role && alive(n, t)); pulses = []; rings = []; let b = t - 24; while (b < t) { spawn(b); b += 0.1 + Math.random() * 0.05; } acc = 0; dt = 0.016; }
    dt = Math.min(dt, 0.1);
    const net = env.getNet(), bps = net.bps && net.bps > 0 ? Math.min(net.bps, 30) : 10;
    acc += dt * bps; let guard = 0;
    while (acc >= 1 && guard++ < 6) { acc -= 1; if (pending.length && t - lastAttach > 0.7) { lastAttach = t; attach(t); } else spawn(t); }
    if (t - lastClean > 0.5) { clean(t); lastClean = t; }
    if (t - lastPoll > 4) { lastPoll = t; poll(); }
    if (auto && t > idleUntil) yaw += 0.16 * dt;
    draw(t, net, bps);
    raf = requestAnimationFrame(frame);
  }

  function draw(t, net, bps) {
    const cyw = Math.cos(yaw), syw = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch), F = Math.min(W * 0.8, H * 1.5), cx = W / 2, cyy = H * 0.5;
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0); ctx.clearRect(0, 0, W, H);
    for (const n of nodes) project(n, t, cyw, syw, cp, sp, cx, cyy, F);

    // head plane (newest blocks) as a faint frame
    const hx = 6.4, hy = 2.2, head = [[-hx, -hy], [hx, -hy], [hx, hy], [-hx, hy]].map(([x, y]) => projPoint(x, y, 9, cyw, syw, cp, sp, cx, cyy, F));
    ctx.strokeStyle = "rgba(120,170,255,.16)"; ctx.lineWidth = 1; ctx.beginPath(); head.forEach((p, i) => i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)); ctx.closePath(); ctx.stroke();
    const lab = projPoint(0, hy + 0.5, 9, cyw, syw, cp, sp, cx, cyy, F); ctx.fillStyle = "rgba(160,190,255,.45)"; ctx.font = "11px system-ui,sans-serif"; ctx.textAlign = "center"; ctx.fillText("blocs les plus récents", lab.x, lab.y);

    // edges, batched in 4 alpha buckets (one path each)
    const B = [[], [], [], []];
    ctx.lineWidth = 1;
    for (const n of nodes) {
      if (!n.vis) continue; const age = t - n.born, fade = 1 - clamp((age - (n.role ? MAXAGE_HL : MAXAGE) * 0.65) / ((n.role ? MAXAGE_HL : MAXAGE) * 0.35), 0, 1);
      n.a = fade * clamp(age / 0.35, 0, 1);
      for (const p of n.parents) if (!p.dead && p.vis) { const a = fogOf((n.z2 + p.z2) / 2) * Math.min(n.a, 1); const b = Math.min(3, (a * 4) | 0); B[b].push(n, p); }
    }
    for (let b = 0; b < 4; b++) { if (!B[b].length) continue; ctx.strokeStyle = rgba(COL.blk, 0.1 + b * 0.1); ctx.beginPath(); const L = B[b]; for (let i = 0; i < L.length; i += 2) { ctx.moveTo(L[i].sx, L[i].sy); ctx.lineTo(L[i + 1].sx, L[i + 1].sy); } ctx.stroke(); }
    // edges of our own blocks, in their colour
    for (const n of nodes) if (n.role && n.vis) { ctx.strokeStyle = rgba(COL[n.role], 0.55 * n.a * fogOf(n.z2) + 0.15); ctx.lineWidth = 1.6; ctx.beginPath(); for (const p of n.parents) if (!p.dead && p.vis) { ctx.moveTo(n.sx, n.sy); ctx.lineTo(p.sx, p.sy); } ctx.stroke(); }

    // blocks: far to near, additive glow
    const order = nodes.filter(n => n.vis).sort((a, b) => b.z2 - a.z2);
    ctx.globalCompositeOperation = "lighter";
    for (const n of order) {
      if (n.role) continue; const age = t - n.born, pop = age < 0.35 ? 0.4 + 1.6 * (age / 0.35) : 1;
      const r = clamp(n.s * 0.42 * pop, 1.5, 40), a = fogOf(n.z2) * n.a; if (a < 0.02) continue;
      ctx.globalAlpha = a; ctx.drawImage(S.blk, n.sx - r, n.sy - r, r * 2, r * 2);
    }
    ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over";

    // our blocks on top
    proj = [];
    for (const n of order) {
      if (!n.role) continue; const a = fogOf(n.z2) * n.a * 0.85 + 0.15 * n.a; if (a < 0.03) continue;
      const age = t - n.born, pop = age < 0.5 ? 0.3 + 1.7 * (age / 0.5) : 1, beat = 1 + 0.12 * Math.sin(t * 3 + n.id), R = clamp(n.s * 0.55 * pop * beat, 4, 60);
      ctx.globalAlpha = a; ctx.globalCompositeOperation = "lighter"; ctx.drawImage(n.role === "anc" ? S.anc : S.pay, n.sx - R * 2.2, n.sy - R * 2.2, R * 4.4, R * 4.4); ctx.globalCompositeOperation = "source-over";
      if (n.role === "anc") lockedBlock(n.sx, n.sy, R * 0.95); else { ctx.strokeStyle = rgba(COL.pay, 0.95); ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(n.sx, n.sy, R * 0.62, 0, 6.2832); ctx.stroke(); ctx.fillStyle = "#e8fffb"; ctx.beginPath(); ctx.arc(n.sx, n.sy, R * 0.22, 0, 6.2832); ctx.fill(); }
      if (n === selected) { ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5; ctx.setLineDash([4, 3]); ctx.beginPath(); ctx.arc(n.sx, n.sy, R * 1.25, 0, 6.2832); ctx.stroke(); ctx.setLineDash([]); }
      ctx.globalAlpha = 1; proj.push({n, x: n.sx, y: n.sy, r: Math.max(R * 1.2, 12)});
    }

    // pulses travelling into a block, with a short comet trail; ring burst on arrival
    for (const p of pulses) {
      const n = p.node; if (n.dead || !n.vis) continue; const k = clamp((t - p.t0) / p.dur, 0, 1);
      const col = COL[p.role], tx = n.x, ty = n.y, tz = -(t - n.born) * SPEED + 9;
      for (let i = 7; i >= 0; i--) {
        const kk = clamp(k - i * 0.035, 0, 1), e = kk * kk * (3 - 2 * kk);
        const pt = projPoint(p.off[0] + (tx - p.off[0]) * e, p.off[1] + (ty - p.off[1]) * e, p.off[2] + 9 + (tz - p.off[2] - 9) * e, cyw, syw, cp, sp, cx, cyy, F);
        const R = clamp(pt.s * (0.5 - i * 0.04), 1.5, 24); ctx.globalAlpha = (1 - i / 8) * (k < 1 ? 1 : 0); ctx.globalCompositeOperation = "lighter"; ctx.drawImage(S[p.role], pt.x - R * 2, pt.y - R * 2, R * 4, R * 4);
      }
      ctx.globalCompositeOperation = "source-over"; ctx.globalAlpha = 1;
      if (k >= 1 && !p.done) { p.done = true; rings.push({node: n, t0: t, role: p.role}); }
    }
    for (const r of rings) {
      const n = r.node; if (n.dead || !n.vis) continue; const k = (t - r.t0) / 1.0; ctx.strokeStyle = rgba(COL[r.role], (1 - k) * 0.9); ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(n.sx, n.sy, n.s * (0.5 + k * 1.6), 0, 6.2832); ctx.stroke();
    }

    // HUD
    const measured = net.bps && net.bps > 0;
    $("dagBps").textContent = measured ? `${env.fmt(net.bps, net.bps >= 10 ? 0 : 1)} blocs/s mesurés` : "blocs/s : mesure en cours (affichage nominal 10)";
    const sig = net.source + ":" + net.daa; if (sig !== lastNetSig) { lastNetSig = sig; if (net.daa != null) { daaBase = net.daa; daaT = t; } }
    if (daaBase != null) { const v = Math.floor(daaBase + (t - daaT) * (net.bps || 10)); if (v !== daaVal) { daaVal = v; $("dagDaa").textContent = env.fmt(v); } } else $("dagDaa").textContent = "-";
    const b = $("dagSrc"), srcTxt = {wasm: "WASM direct testnet-10", rest: "REST mainnet via serveur", mock: "MOCK (rythme nominal simulé)", none: "en attente"}[net.source] || "";
    if (b.textContent !== srcTxt) { b.textContent = srcTxt; b.className = "badge " + (net.source === "wasm" ? "real" : "mock"); }
  }

  function lockedBlock(x, y, s) {   // golden cube face with a padlock: the SK1 anchor
    ctx.save(); ctx.translate(x, y); ctx.rotate(Math.PI / 12 * Math.sin(yaw * 2));
    ctx.fillStyle = "#3a2a06"; ctx.strokeStyle = "#fbbf24"; ctx.lineWidth = 2.2; ctx.beginPath(); ctx.rect(-s, -s, s * 2, s * 2); ctx.fill(); ctx.stroke();
    ctx.strokeStyle = "rgba(251,191,36,.45)"; ctx.lineWidth = 1; ctx.strokeRect(-s * 0.72, -s * 0.72, s * 1.44, s * 1.44);
    ctx.fillStyle = "#fbbf24"; ctx.fillRect(-s * 0.38, -s * 0.05, s * 0.76, s * 0.55);
    ctx.strokeStyle = "#fbbf24"; ctx.lineWidth = Math.max(1.5, s * 0.14); ctx.beginPath(); ctx.arc(0, -s * 0.05, s * 0.26, Math.PI, 0); ctx.stroke();
    ctx.fillStyle = "#3a2a06"; ctx.beginPath(); ctx.arc(0, s * 0.2, s * 0.08, 0, 6.2832); ctx.fill();
    ctx.restore();
  }

  // ---------- interaction ----------
  let drag = null;
  cv.addEventListener("pointerdown", e => { cv.setPointerCapture(e.pointerId); drag = {x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, moved: 0}; });
  cv.addEventListener("pointermove", e => {
    if (!drag) return; const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.x = e.clientX; drag.y = e.clientY; drag.moved += Math.abs(dx) + Math.abs(dy);
    yaw -= dx * 0.008; pitch = clamp(pitch + dy * 0.006, -1.2, 1.2); idleUntil = now() + 5;
  });
  cv.addEventListener("pointerup", e => {
    const d = drag; drag = null; if (!d || d.moved > 5) return;
    const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top; let best = null, bd = 1e9;
    for (const p of proj) { const dd = Math.hypot(p.x - mx, p.y - my); if (dd < p.r + 6 && dd < bd) { bd = dd; best = p.n; } }
    select(best);
  });
  cv.addEventListener("wheel", e => { e.preventDefault(); dist = clamp(dist * (e.deltaY > 0 ? 1.08 : 0.92), 7, 50); }, {passive: false});
  cv.addEventListener("keydown", e => { const k = e.key; if (k === "ArrowLeft") yaw -= 0.1; else if (k === "ArrowRight") yaw += 0.1; else if (k === "ArrowUp") pitch = clamp(pitch - 0.08, -1.2, 1.2); else if (k === "ArrowDown") pitch = clamp(pitch + 0.08, -1.2, 1.2); else if (k === "+") dist = clamp(dist * 0.9, 10, 60); else if (k === "-") dist = clamp(dist * 1.1, 10, 60); else return; idleUntil = now() + 5; e.preventDefault(); });

  function select(n) {
    selected = n; const box = $("dagInfo");
    if (!n) { box.hidden = true; return; }
    const role = n.role === "anc" ? "Ancrage SK1 : racine merkle du journal de décisions (bloc doré verrouillé)" : "Paiement x402 SESAME-K : un signal payé en KAS (impulsion turquoise)";
    const mock = !n.txid || String(n.txid).startsWith("mock_") || String(n.txid).startsWith("sim_");
    const url = `${EXPLORER}/txs/${encodeURIComponent(n.txid || "")}`;
    box.innerHTML = `<b>${env.esc(role)}</b><br>txid <code>${env.esc(n.txid)}</code><br>` +
      (mock ? `<span class="mut small">Transaction fictive (mode mock ou simulation) : elle n'existe pas sur la chaîne. Lien explorateur en mode testnet :</span><br><code>${env.esc(url)}</code>`
            : `<a class="tx" target="_blank" rel="noopener" href="${env.esc(url)}">Voir sur l'explorateur testnet-10</a>`) +
      (n.txid ? ` <a class="tx" href="/site/explorer.html#tx=${encodeURIComponent(n.txid)}">explorateur local</a>` : "") +
      ` <button class="alt" id="dagClose">Fermer</button>`;
    box.hidden = false; $("dagClose").addEventListener("click", () => select(null));
  }

  // ---------- simulate a payment ----------
  $("dagSim").addEventListener("click", async e => {
    const btn = e.currentTarget, msg = $("dagMsg"); btn.disabled = true; msg.textContent = "";
    try {
      if (env.getMode() !== "real") {            // mock: purely local animation, nothing is spent anywhere
        const id = "mock_sim_" + Math.random().toString(16).slice(2, 14).padEnd(12, "0");
        S.simPay = (S.simPay || 0) + 1; enqueue("pay", id, null); pending.unshift(pending.pop()); paintOurs();
        msg.textContent = "Paiement simulé (mock, rien n'est dépensé) : impulsion dans le prochain bloc.";
      } else {
        msg.textContent = "Achat x402 réel sur testnet-10 en cours...";
        const r = await env.api("/api/x402/buy", {method: "POST", spend: true, body: {name: "orderbook"}});
        const bad = env.needTok(r);
        if (bad) msg.textContent = bad;
        else if (!r.ok) msg.textContent = (r.data && (r.data.error || r.data.detail)) || "échec (" + r.status + ")";
        else { seen.add(r.data.txid); enqueue("pay", r.data.txid, r.data.url); pending.unshift(pending.pop()); msg.textContent = `Payé ${env.fmt(r.data.kas, 4)} KAS : impulsion dans le prochain bloc.`; }
      }
    } finally { btn.disabled = false; }
  });

  // ---------- lifecycle ----------
  function resize() {
    const r = cv.getBoundingClientRect(); if (r.width < 10) return;
    DPR = Math.min(window.devicePixelRatio || 1, 1.5); W = Math.round(r.width); H = Math.round(r.height);
    cv.width = W * DPR; cv.height = H * DPR;
  }
  if (window.ResizeObserver) new ResizeObserver(() => { if (running) resize(); }).observe(cv);
  document.addEventListener("visibilitychange", () => { if (!document.hidden && running && !raf) { last = now(); raf = requestAnimationFrame(frame); } });

  return {
    start() { if (running) return; running = true; resize(); if (!nodes.length) seed(); last = now(); lastPoll = 0; if (!raf) raf = requestAnimationFrame(frame); },
    stop() { running = false; if (raf) cancelAnimationFrame(raf); raf = 0; },
    // test/debug hook, no effect on the page
    _state: () => ({nodes: nodes.length, pulses: pulses.length, pending: pending.length, running}),
  };
}
