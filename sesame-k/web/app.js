// SESAME-K local site. Vanilla ES module, no build, no CDN. Read-only on-chain; spending goes through the backend.
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const short = t => (t && t.length > 22) ? t.slice(0, 12) + "..." + t.slice(-8) : (t || "-");
const sleep = ms => new Promise(r => setTimeout(r, ms));
const fmt = (n, d = 0) => (n === null || n === undefined || Number.isNaN(n)) ? "-" : Number(n).toLocaleString("fr-FR", {maximumFractionDigits: d});
const EXPLORER = "https://explorer-tn10.kaspa.org";           // URL pattern not verified on a real tx yet (see footer)
const exLocal = txid => ` <a class="mut small" href="/site/explorer.html#tx=${encodeURIComponent(txid)}" title="Explorateur local">explorateur local</a>`;
const txLink = (txid, url) => {
  if (!txid) return "-";
  if (String(txid).startsWith("mock_") || !url) return `<span class="tx">${esc(short(txid))}</span> <span class="mut small">(mock)</span>${exLocal(txid)}`;
  return `<a class="tx" target="_blank" rel="noopener" href="${esc(url)}">${esc(short(txid))}</a>${exLocal(txid)}`;
};

// ---------- admin token: sessionStorage only ----------
const TOK = "sk_admin";
function getTok() { try { return sessionStorage.getItem(TOK) || ""; } catch (e) { return ""; } }
function setTok(v) { try { v ? sessionStorage.setItem(TOK, v) : sessionStorage.removeItem(TOK); } catch (e) { /* ignore */ } }
$("adminTok").value = getTok();
$("adminTok").addEventListener("input", e => setTok(e.target.value.trim()));

async function api(path, opts = {}) {
  const t0 = performance.now();
  const h = {"content-type": "application/json", ...(opts.headers || {})};
  if (opts.spend) { const t = getTok(); if (t) h["X-Admin-Token"] = t; }
  try {
    const r = await fetch(path, {method: opts.method || "GET", headers: h, body: opts.body ? JSON.stringify(opts.body) : undefined});
    let data = null; try { data = await r.json(); } catch (e) { /* not json */ }
    return {ok: r.ok, status: r.status, data, ms: Math.round(performance.now() - t0)};
  } catch (e) { return {ok: false, status: 0, data: null, err: String(e), ms: Math.round(performance.now() - t0)}; }
}
let TOKREQ = true;     // from /api/mode: false when mock + MOCK_LOOPBACK_OPEN=1 (no token needed): the notice is then never shown
function showTokHint(on) { on = !!on && TOKREQ; document.querySelectorAll(".tokHint").forEach(e => { e.style.display = on ? "" : "none"; }); }
const needTok = r => { const bad = (r.status === 401 || r.status === 403) && TOKREQ; showTokHint(bad); return bad ? "Jeton admin manquant ou refusé : collez-le dans le champ « jeton admin » en haut de page." : null; };
document.querySelectorAll(".tokFocus").forEach(b => b.addEventListener("click", () => $("adminTok").focus()));

let dag = null, home = null;
// ---------- tabs ----------
function show(tab) {
  document.querySelectorAll(".tab").forEach(s => s.classList.toggle("on", s.id === "tab-" + tab));
  document.querySelectorAll("#tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === tab));
  try { history.replaceState(null, "", "#" + tab); } catch (e) { /* ignore */ }
  if (dag) { tab === "dag" ? dag.start() : dag.stop(); } if (home) home.setActive(tab === "home");
  if (tab === "wallet") loadWallet(); if (tab === "market") loadMenu(); if (tab === "agent") loadAgent(); if (tab === "track") loadTrack(false); if (tab === "vault") loadVault();
}
document.querySelectorAll("#tabs button").forEach(b => b.addEventListener("click", () => show(b.dataset.tab)));
document.querySelectorAll("[data-copy]").forEach(b => b.addEventListener("click", async () => {
  const txt = $(b.dataset.copy).textContent;
  try { await navigator.clipboard.writeText(txt); b.textContent = "Copié"; } catch (e) { b.textContent = "Copie impossible"; }
  setTimeout(() => b.textContent = "Copier", 1500);
}));

// ---------- mode badge ----------
let MODE = "mock";
async function loadMode() {
  const r = await api("/api/mode");
  if (r.ok) { MODE = r.data.mode; TOKREQ = r.data.admin_token_required !== false; showTokHint(TOKREQ && !getTok()); }
  const b = $("modeBadge"); b.textContent = MODE === "real" ? "RÉEL (testnet-10)" : "MOCK"; b.className = "badge " + (MODE === "real" ? "real" : "mock");
  document.querySelectorAll(".mockOnly").forEach(e => { e.style.display = MODE === "real" ? "none" : ""; });
}

// ---------- Kaspa network: WASM direct, fallback backend ----------
const net = {source: "none", daa: null, bps: null, feeP: null, feeN: null, hash: null, node: null, samples: [], hist: [], wasm: false, rpc: null, connecting: false, features: null};
async function startWasm() {
  try {
    const m = await import("./vendor/kaspa/kaspa.js");
    const buf = await (await fetch("vendor/kaspa/kaspa_bg.wasm")).arrayBuffer();     // ArrayBuffer: no dependence on the .wasm MIME type
    await m.default({module_or_path: buf});
    const rpc = new m.RpcClient({resolver: new m.Resolver(), networkId: "testnet-10"});
    await Promise.race([rpc.connect(), sleep(5000).then(() => { throw new Error("délai de connexion dépassé (5 s)"); })]);
    const si = await rpc.getServerInfo();
    net.node = (si.serverVersion || "?") + (si.isSynced ? " synchronisé" : " NON synchronisé");
    net.rpc = rpc; net.wasm = true; net.source = "wasm";
    return true;
  } catch (e) { net.err = String(e && e.message || e); net.wasm = false; net.rpc = null; return false; }
}
async function pollWasm(tick) {
  const info = await net.rpc.getBlockDagInfo();
  const daa = Number(info.virtualDaaScore), now = performance.now() / 1000;
  net.daa = daa; net.samples.push([now, daa]); if (net.samples.length > 12) net.samples.shift();
  const a = net.samples[0], z = net.samples[net.samples.length - 1];
  if (z[0] - a[0] > 1) net.bps = (z[1] - a[1]) / (z[0] - a[0]);
  if (tick % 5 === 0) {
    try { const f = await net.rpc.getFeeEstimate(); net.feeP = f.estimate.priorityBucket.feerate; net.feeN = f.estimate.normalBuckets[0]?.feerate ?? null; } catch (e) { /* keep */ }
    try { const h = await net.rpc.estimateNetworkHashesPerSecond({windowSize: 1000}); net.hash = Number(h.networkHashesPerSecond); } catch (e) { /* keep */ }
  }
}
async function pollBackend() {
  const r = await api("/api/kaspa/features");
  if (!r.ok || !r.data) { net.source = "none"; return; }
  const d = r.data; net.features = d;
  if (net.wasm) return;                          // WASM drives the counters; the backend only feeds the features table
  net.source = d.mock ? "mock" : "rest";
  net.daa = d.daa ?? net.daa; net.bps = d.bps ?? net.bps; net.feeP = d.fee_sompi_per_gram?.priority ?? net.feeP;
  net.feeN = d.fee_sompi_per_gram?.normal ?? net.feeN; net.hash = d.hashrate_hs ?? net.hash; net.node = d.network || net.node; net.features = d;
}
function hashStr(h) { if (h === null) return "-"; const u = [["EH/s", 1e18], ["PH/s", 1e15], ["TH/s", 1e12], ["GH/s", 1e9]]; for (const [n, v] of u) if (h >= v) return fmt(h / v, 2) + " " + n; return fmt(h) + " H/s"; }
const FEAT_LABELS = {bps: "Blocs / seconde", bps_ratio: "Cadence vs nominal (10 bps)", fee_level: "Niveau des frais", fee_ratio: "Frais / plancher",
  fee_priority_sompi_per_gram: "Frais priorité (sompi/g)", fee_normal_sompi_per_gram: "Frais normal (sompi/g)", hashrate_hs: "Hashrate (H/s)",
  hashrate_trend: "Tendance hashrate", hashrate_trend_pct: "Tendance hashrate (%)", tx_per_s: "Transactions / s", health_score: "Score de santé (0-100)", health_label: "Santé"};
function featHtml(f) {
  if (!f) return "Endpoint /api/kaspa/features non disponible.";
  const v = f.values || {}, ex = f.explanations || {}, h = f.health || {};
  const rows = Object.entries(FEAT_LABELS).filter(([k]) => v[k] !== undefined && v[k] !== null)
    .map(([k, l]) => `<tr><td>${esc(l)}</td><td><b>${esc(typeof v[k] === "number" ? fmt(v[k], 2) : v[k])}</b></td></tr>`).join("");
  const sc = h.score ?? v.health_score;
  return `<div class="row wrap"><span class="vbadge ${sc >= 70 ? "VALID" : sc >= 40 ? "MISSING_ON_CHAIN" : "TAMPERED"}">santé ${fmt(sc)}/100 ${esc(h.label || v.health_label || "")}</span>
    <span class="small mut">source : ${esc(f.network || "")}${f.mock ? " (données fictives hors ligne)" : ""}</span></div>
    <table><tr><th>Feature</th><th>Valeur</th></tr>${rows}</table>
    <h4>Ce que l'IA lit</h4><ul class="small">${Object.values(ex).map(s => `<li>${esc(s)}</li>`).join("")}</ul>`;
}
function paintNet() {
  const srcTxt = (net.source === "none" && net.connecting) ? "connexion Kaspa..." : {wasm: "WASM direct testnet-10", rest: "REST mainnet via serveur", mock: "MOCK (fixture, aucun accès réseau)", none: "indisponible"}[net.source];
  $("hDaa").textContent = fmt(net.daa); $("hBps").textContent = fmt(net.bps, 2); $("hSrc").textContent = srcTxt;
  $("nDaa").textContent = fmt(net.daa); $("nBps").textContent = fmt(net.bps, 2); $("nFeeP").textContent = fmt(net.feeP, 1); $("nFeeN").textContent = fmt(net.feeN, 1);
  $("nHash").textContent = hashStr(net.hash === null ? null : net.hash); $("nNode").textContent = net.node || "-";
  const b = $("netSrc"); b.textContent = srcTxt; b.className = "badge " + (net.source === "wasm" ? "real" : net.source === "none" ? "" : "mock");
  $("netNote").textContent = net.connecting && !net.wasm ? "Connexion directe au réseau Kaspa en cours, données du serveur en attendant..." : net.wasm ? "" : (net.err ? "Connexion WASM directe impossible (" + net.err + "), repli sur les endpoints du serveur." : "");
  if (net.bps !== null) { net.hist.push(net.bps); if (net.hist.length > 60) net.hist.shift(); }
  const h = net.hist; if (h.length > 1) {
    const hi = Math.max(...h, 1), pts = h.map((y, i) => `${(i * 300 / (h.length - 1)).toFixed(1)},${(76 - y / hi * 70).toFixed(1)}`).join(" ");
    $("bpsChart").innerHTML = `<polyline fill="none" stroke="#49b6ff" stroke-width="2" points="${pts}"/>`;
  }
  $("featBody").innerHTML = featHtml(net.features);
}
async function netLoop() {
  // data first, from the backend (mock fixture or mainnet REST): the tabs never wait for the WASM connection
  net.connecting = true; paintNet();
  await pollBackend(); paintNet();
  if (MODE === "real") startWasm().then(() => { net.connecting = false; paintNet(); });   // direct testnet-10 RPC, background
  else net.connecting = false;                                   // mock/offline: never open an external connection
  let tick = 1;
  for (;;) {
    await sleep(net.wasm ? 2000 : 3000);
    try {
      if (net.wasm) await pollWasm(tick); else await pollBackend();
      if (net.wasm && tick % 5 === 0) pollBackend().catch(() => {});      // features table for the AI, even when WASM drives the counters
    } catch (e) { net.wasm = false; net.err = String(e && e.message || e); try { await net.rpc?.disconnect(); } catch (_) { /* ignore */ } net.rpc = null; net.samples = []; }
    paintNet(); tick++;
  }
}

// ---------- wallet ----------
async function loadWallet() {
  const r = await api("/api/wallet"); const w = r.ok ? r.data : null;
  if (!w) { $("wUtxos").textContent = "Endpoint /api/wallet indisponible."; return; }
  // "fictive" only for the built-in placeholder (kaspatest:qmock...): a real SERVER_ADDR/agent address is never labelled fictive
  const fict = a => typeof a === "string" && a.startsWith("kaspatest:qmock"), tagOf = a => fict(a) ? " (adresse fictive, mock)" : "";
  $("wAgent").textContent = (w.agent_addr || "-") + tagOf(w.agent_addr); $("wServer").textContent = (w.server_addr || "-") + tagOf(w.server_addr);
  const real = a => a && a.startsWith("kaspatest:") && !a.includes("demo") && !fict(a) && MODE === "real";
  $("wAgentLink").textContent = real(w.agent_addr) ? "explorateur" : ""; $("wAgentLink").href = real(w.agent_addr) ? `${EXPLORER}/addresses/${w.agent_addr}` : "#";
  $("wServerLink").textContent = real(w.server_addr) ? "explorateur" : ""; $("wServerLink").href = real(w.server_addr) ? `${EXPLORER}/addresses/${w.server_addr}` : "#";
  let bal = w.balance_kas, balS = w.server_balance_kas ?? null, utxos = w.utxos || [], src = w.mock ? "MOCK (serveur)" : "serveur";
  if (net.wasm && net.rpc && w.agent_addr && w.agent_addr.startsWith("kaspatest:") && !w.mock) {      // direct read-only check
    try {
      const b = await net.rpc.getBalanceByAddress({address: w.agent_addr}); bal = Number(b.balance) / 1e8;
      const u = await net.rpc.getUtxosByAddresses({addresses: [w.agent_addr]});
      utxos = (u.entries || []).map(e => { const x = e.utxoEntry || e.entry || e, op = e.outpoint || x.outpoint || {}; return {txid: op.transactionId, index: op.index, amount_kas: Number(x.amount) / 1e8}; });
      src = "WASM direct (testnet-10)";
    } catch (e) { src = "serveur (WASM: " + String(e && e.message || e) + ")"; }
  }
  $("wBal").textContent = fmt(bal, 4); $("wBalS").textContent = balS === null ? "-" : fmt(balS, 4); $("wUtxoN").textContent = utxos.length; $("wSrc").textContent = src;
  $("wUtxos").innerHTML = utxos.length ? `<table><tr><th>Outpoint</th><th>Montant (KAS)</th></tr>${utxos.map(u => `<tr><td><code>${esc(short(u.txid))}:${esc(u.index)}</code></td><td>${fmt(u.amount_kas, 4)}</td></tr>`).join("")}</table>` : "Aucun UTXO. " + (MODE === "real" ? "Utilisez le faucet ci-dessus." : "(mode mock)");
}
$("wRefresh").addEventListener("click", loadWallet);

// ---------- market + x402 animated flow ----------
let MENU = null, busy = false;
async function loadMenu() {
  if (MENU) return;
  const r = await api("/api/x402/menu");
  if (!r.ok) { $("menu").textContent = "Endpoint /api/x402/menu indisponible."; return; }
  MENU = r.data;
  $("menu").innerHTML = `<p class="small mut">Réseau ${esc(MENU.network)} · payTo <code>${esc(short(MENU.payTo))}</code></p>` + MENU.items.map(it => `
    <div class="menu-item"><div><b>${esc(it.name)}</b> <span class="mut small">${esc(it.path)}</span><br><span class="small mut">${esc(it.description || "")}</span></div>
    <b>${it.kas ? fmt(it.kas, 2) + " KAS" : "gratuit"}</b>
    <button id="buy-${esc(it.name)}" data-buy="${esc(it.name)}">${it.kas ? "Acheter" : "Lire"}</button></div>`).join("");
  // each button is bound to ITS OWN item (closure over the item, looked up by its own id), never to a shared/positional value
  MENU.items.forEach(it => { const btn = document.getElementById("buy-" + it.name); if (btn) btn.addEventListener("click", () => buy(it.name)); });
}
const STEPS = ["1. Requête sans paiement : 402", "2. Paiement Kaspa (tx avec request_id en payload)", "3. Vérification par le serveur", "4. Signal reçu"];
function flowInit(name) {
  $("flowCard").style.display = ""; $("flowTitle").textContent = "Flux x402 : " + name; $("flowOut").innerHTML = "";
  $("flow").innerHTML = STEPS.map((s, i) => `<li id="fs${i}"><span class="dot">${i + 1}</span><span>${esc(s)}<br><span class="small mut" id="fd${i}"></span></span><span class="ms" id="fm${i}"></span></li>`).join("");
}
const fstate = (i, st, ms, detail) => { $("fs" + i).className = st; if (ms !== undefined) $("fm" + i).textContent = ms + " ms"; if (detail !== undefined) $("fd" + i).innerHTML = detail; };
async function buy(name) {
  if (busy) return; busy = true; document.querySelectorAll("[data-buy]").forEach(b => b.disabled = true);
  const it = MENU.items.find(x => x.name === name); flowInit(name);
  try {
    fstate(0, "active", undefined, "demande du signal sans paiement...");
    if (!it.kas) {                                  // free signal: no 402
      const t0 = performance.now(); const r1 = await fetch(it.path, {headers: {accept: "application/json"}}); const ms1 = Math.round(performance.now() - t0);
      fstate(0, "done", ms1, "gratuit : réponse directe " + r1.status); [1, 2].forEach(i => fstate(i, "done", undefined, "non applicable")); fstate(3, "done", ms1);
      $("flowOut").innerHTML = `<pre>${esc(JSON.stringify(await r1.json(), null, 2))}</pre>`; return;
    }
    // the agent runs the whole 402 -> pay -> verify dance server-side; the 402 shown here is the one it actually paid
    const t1 = performance.now();
    const r2 = await api("/api/x402/buy", {method: "POST", spend: true, body: {name}});
    const wall = Math.round(performance.now() - t1);
    if (!r2.ok) { fstate(0, "fail", wall, esc(needTok(r2) || (r2.data && (r2.data.error || r2.data.detail)) || "échec (" + r2.status + ")")); return; }
    const d = r2.data, ch = d.challenge || {};
    if (d.name && d.name !== name) { fstate(0, "fail", wall, esc(`incohérence : demandé ${name}, acheté ${d.name}`)); return; }
    fstate(0, "done", ch.challenge_ms, `HTTP 402 : prix ${fmt(ch.price_kas ?? d.kas, 4)} KAS, payTo <code>${esc(short(ch.payTo))}</code>, request_id <code>${esc(ch.request_id || d.request_id || "-")}</code>`);
    await sleep(350); fstate(1, "active", undefined, "signature et envoi par l'agent (la clé reste côté serveur)..."); await sleep(350);
    fstate(1, "done", d.pay_ms, "txid " + txLink(d.txid, d.url)); await sleep(250);
    fstate(2, "active"); await sleep(250); fstate(2, "done", d.unlock_ms ?? undefined, d.mode === "real" ? "transaction contrôlée (payload, montant, adresse, usage unique)" : "mock : même code de vérification, chaîne en mémoire");
    await sleep(250); fstate(3, "done", d.total_ms ?? wall, `latence paiement &rarr; accès : <b>${fmt(d.unlock_ms ?? d.total_ms ?? wall)} ms</b> (vérification serveur) · total ${fmt(d.total_ms ?? wall)} ms`);
    $("flowOut").innerHTML = `<p class="small">Payé ${fmt(d.kas, 4)} KAS · ${txLink(d.txid, d.url)}</p><details><summary class="small mut">Signal reçu (JSON)</summary><pre>${esc(JSON.stringify(d.signal, null, 2))}</pre></details>`;
  } catch (e) { $("flowOut").innerHTML = `<p class="bad">Erreur : ${esc(e)}</p>`; }
  finally { busy = false; document.querySelectorAll("[data-buy]").forEach(b => b.disabled = false); }
}

// ---------- agent ----------
let AUTO = false, autoTimer = null;
const kasOf = s => fmt(Number(s) / 1e8, 4);
function signalsHtml(list) {
  return (list || []).length ? `<ul class="small">${list.map(b => `<li><b>${esc(b.name)}</b> · ${kasOf(b.sompi)} KAS · tx ${txLink(b.txid, null)}</li>`).join("")}</ul>` : "";
}
const ECON_LBL = {skip_ev_below_cost: "gain < coût", skip_redundant: "redondant", skip_budget: "budget", skip_flat_market: "marché plat", skip_llm: "écarté par le LLM"};
function econBadge(e) {
  if (!e || !e.verdict || e.verdict === "NONE") return "";
  const g = (e.gates || []).find(x => x.decision === "SKIP") || (e.gates || [])[0] || {}, buy = e.verdict === "BUY";
  return `<span class="vbadge ${buy ? "VALID" : "PENDING"}" title="${esc(e.message || "")}">${buy ? "BUY" : "SKIP"}</span> <span class="small mut">${esc(buy ? (g.message || "") : (ECON_LBL[g.reason_code] || g.reason_code || "") + " · " + (g.message || ""))}</span><br>`;
}
function decisionCard(r, title) {
  const d = r.decision || {}, l = d.llm || {}, p = r.pay, bs = r.brief_summary;
  return `<div class="rcard"><h4>${esc(title)}</h4>
    <p><b class="${d.action === "BUY" ? "ok" : d.action === "SELL" ? "bad" : "mut"}">${esc(d.action)}</b> @ ${fmt(d.price, 5)} <span class="mut">(raison : ${esc(d.reason_code)})</span></p>
    ${bs ? `<p class="small">Titre : <i>${esc(bs.headline)}</i><br>Sentiment ${esc(bs.sentiment)} (${fmt(bs.score, 2)}) &rarr; signal fusionné ${esc(bs.signal)} (confiance ${fmt(bs.confidence, 2)})</p>` : ""}
    ${p ? `<p class="small">402 &rarr; payé <b>${kasOf(p.sompi)} KAS</b> · tx ${txLink(p.txid, p.url)}<br>latence paiement &rarr; accès : <b>${fmt(p.unlock_ms)} ms</b>${p.challenge_ms !== undefined ? ` (402 en ${fmt(p.challenge_ms)} ms, paiement en ${fmt(p.pay_ms)} ms)` : ""} · total ${fmt(r.total_ms)} ms</p>` : ""}
    ${econBadge(d.econ)}
    ${p ? "" : (d.signals_bought || []).length ? '<p class="small mut">Signaux achetés :</p>' + signalsHtml(d.signals_bought) : '<p class="small mut">Aucun signal payant acheté ce cycle.</p>'}
    <p class="small">${esc(l.explanation || "")}</p>
    ${r.pnl ? `<p class="small mut">Équité ${fmt(r.pnl.equity, 2)} · PnL brut ${fmt(r.pnl.pnl_gross, 2)} · net ${fmt(r.pnl.pnl_net, 2)} USDT (papier)</p>` : ""}</div>`;
}
function resultHtml(path, r) {
  const d = r.data || {};
  if (!r.ok) return `<span class="warn">${esc(d.error || d.detail || "Échec (" + r.status + ")")}${d.hint ? " : " + esc(d.hint) : ""}</span>`;
  if (path.endsWith("/step")) return decisionCard(d, "Étape de l'agent");
  if (path.endsWith("/killer")) return decisionCard(d, "Démo killer : brief payé en KAS");
  if (path.endsWith("/burst")) {
    const ok = (d.calls || []).filter(c => c.total_ms !== undefined), ko = (d.calls || []).filter(c => c.error);
    return `<div class="rcard"><h4>Rafale de paiements</h4><p>${ok.length} appel(s) payé(s) · moyenne ${fmt(d.avg_ms)} ms par appel (402 &rarr; paiement &rarr; accès)</p>
      <ul class="small">${ok.map(c => `<li>${esc(c.name)} · ${kasOf(c.sompi)} KAS · ${fmt(c.total_ms)} ms · ${txLink(c.txid, c.url)}</li>`).join("")}</ul>
      ${ko.length ? `<p class="warn small">Arrêt : ${esc(ko[0].error)}</p>` : ""}</div>`;
  }
  if (path.endsWith("/anchor")) return `<div class="rcard"><h4>Racine ancrée on-chain</h4><p>Lot #${esc(d.batch_id)} · ${esc(d.n)} décision(s) · racine <code>${esc(short(d.root))}</code><br>tx ${txLink(d.txid, d.url)}</p>
    <p class="small mut">Vous pouvez maintenant vérifier chaque décision (bouton « Vérifier ») ou ouvrir l'onglet Track record.</p></div>`;
  if (path.endsWith("/auto")) return `<div class="rcard"><p>Boucle automatique : <b>${d.auto ? "en marche" : "arrêtée"}</b></p></div>`;
  return "";
}
async function spend(btn, path, body) {
  const old = btn.textContent; btn.disabled = true; btn.textContent = "...";
  const r = await api(path, {method: "POST", spend: true, body: body || {}});
  btn.disabled = false; btn.textContent = old;
  const msg = needTok(r) || (r.status === 429 ? "Cooldown : réessayer dans " + (r.data?.retry_after_s ?? "?") + " s" : null);
  $("aOut").innerHTML = msg ? `<span class="warn">${esc(msg)}</span>` : resultHtml(path, r) +
    `<details><summary class="small mut">Réponse brute (JSON, ${r.ms} ms)</summary><pre>${esc(JSON.stringify(r.data, null, 2))}</pre></details>`;
  loadAgent(); return r;
}
$("aStep").addEventListener("click", e => spend(e.target, "/api/agent/step"));
$("aKiller").addEventListener("click", e => spend(e.target, "/api/demo/killer"));
$("aBurst").addEventListener("click", e => spend(e.target, "/api/agent/burst", {n: 5}));
$("aAnchor").addEventListener("click", e => spend(e.target, "/api/anchor"));
$("aAuto").addEventListener("click", async e => { const r = await spend(e.target, "/api/agent/auto", {on: !AUTO}); if (r.ok) { AUTO = !!r.data.auto; paintAuto(); } });
function paintAuto() {
  const b = $("aAuto"); b.textContent = "Auto : " + (AUTO ? "oui" : "non"); b.className = AUTO ? "run" : "alt";
  if (AUTO && !autoTimer) autoTimer = setInterval(() => { if (document.querySelector("#tab-agent.on")) loadAgent(); }, 4000);
  if (!AUTO && autoTimer) { clearInterval(autoTimer); autoTimer = null; }
}
function curveSvg(curve) {
  const c = (curve || []).slice(-120);
  if (c.length < 2) return "";
  const all = c.flatMap(p => [p.equity, p.net]), lo = Math.min(...all), hi = Math.max(...all), sp = (hi - lo) || 1;
  const pts = k => c.map((p, i) => `${(i * 300 / (c.length - 1)).toFixed(1)},${(76 - (p[k] - lo) / sp * 70).toFixed(1)}`).join(" ");
  return `<polyline fill="none" stroke="#49b6ff" stroke-width="2" points="${pts("equity")}"/><polyline fill="none" stroke="#3ddc97" stroke-width="2" stroke-dasharray="4 3" points="${pts("net")}"/>`;
}
$("aDec").addEventListener("click", async e => {
  const b = e.target.closest("[data-verify]"); if (!b) return;
  const out = b.nextElementSibling; out.textContent = "..."; const r = await api("/api/verify/" + encodeURIComponent(b.dataset.verify)); const v = r.data || {};
  out.innerHTML = v.pending ? '<b class="mut">en attente d\'indexation</b> <span class="mut small">(ancrage non encore visible, réessayez dans quelques secondes)</span>' : v.match && v.anchored ? '<b class="ok">MATCH on-chain</b>' : v.anchored === false && v.recomputed_hash === v.stored_hash ? '<b class="mut">MATCH (local, pas encore ancré)</b>' :
    v.match ? '<b class="ok">MATCH</b>' : `<b class="bad">PAS DE MATCH</b> <span class="mut small">${esc(v.reason || "")}</span>`;
});
const vaultTag = d => d.vault?.policy_hash ? `<span class="small" title="empreinte du mandat Vault sous lequel cette décision a été prise">mandat <code>${esc(short(d.vault.policy_hash))}</code>${d.econ?.vault_why ? ` · <b class="bad">${esc(d.econ.vault_why)}</b>` : ""}</span> ` : "";
let agentBusy = false;     // never overlap polls: skip while a fetch is in flight
async function loadAgent() {
  if (agentBusy) return; agentBusy = true;
  try { await loadAgentInner(); } finally { agentBusy = false; }
}
async function loadAgentInner() {
  const [s, i] = await Promise.all([api("/api/state"), api("/api/integrations")]);
  if (s.ok) { AUTO = !!s.data.auto; paintAuto();
    const n = (s.data.decisions || []).length, ps = s.data.pnl || {};
    $("aAutoSt").textContent = `${n} décision(s) · équité ${fmt(ps.equity, 2)} · PnL brut ${fmt(ps.pnl_gross, 2)} / net ${fmt(ps.pnl_net, 2)} USDT${AUTO ? " · auto en marche" : ""}`;
    $("aCurve").innerHTML = curveSvg(s.data.curve);
    const ec = s.data.econ;
    if (ec && ec.n_buy + ec.n_skip) $("aAutoSt").textContent += ` · achats ${ec.n_buy} / refus ${ec.n_skip} (${fmt(ec.saved_kas, 3)} KAS économisés)`;
    $("aDec").innerHTML = (s.data.decisions || []).slice(0, 8).map(d => `<div class="small" style="border-top:1px solid var(--line);padding:5px 0"><b class="${d.action === "BUY" ? "ok" : d.action === "SELL" ? "bad" : "mut"}">${esc(d.action)}</b> @ ${fmt(d.price, 5)} · <span class="mut">${esc(d.reason_code)}</span> · ${esc(d.llm?.explanation || "")}
      <br>${vaultTag(d)}${econBadge(d.econ)}<button class="alt" data-verify="${esc(d.id)}">Vérifier</button> <span class="small">${d.batch_id ? "lot #" + esc(d.batch_id) : "local, pas encore ancré"}</span></div>`).join("") || "Aucune décision."; }
  const g = i.ok ? i.data : null;
  $("mcpSt").innerHTML = g?.mcp ? `${g.mcp.tools} outils · transport ${esc(g.mcp.transport)} · <code>${esc(g.mcp.command)}</code>` : "Statut indisponible (endpoint /api/integrations optionnel). Lancer <code>./run.sh mcp</code>.";
  $("adkSt").innerHTML = g?.adk ? `agent ${esc(g.adk.agent)} · modèle ${esc(g.adk.model)} · clé Gemini ${g.adk.key_present ? "présente" : "absente"} · <code>${esc(g.adk.command)}</code>` : "Statut indisponible. Lancer <code>./run.sh adk-demo</code>.";
}


// ---------- vault (read-only: grant/revoke stay in the CLI, the vault key never reaches the browser) ----------
const VBADGE = {"MANDAT VÉRIFIÉ": "VALID", "MANDAT ALTÉRÉ": "TAMPERED", "MANDAT RÉVOQUÉ": "TAMPERED"};
async function loadVault() {
  const r = await api("/api/vault"), v = r.data || {};
  if (!r.ok) { $("vState").innerHTML = "<span class='bad'>Endpoint /api/vault indisponible.</span>"; return; }
  const b = v.badge || v.label || "-";
  $("vBadge").className = "vbadge " + (VBADGE[b] || "PENDING"); $("vBadge").textContent = b;
  document.getElementById("vaultFlow").classList.toggle("revoked", !!v.revoked);
  document.getElementById("vaultFlow").classList.toggle("nogrant", v.state === "NO_GRANT");
  if (v.state === "NO_GRANT" || !v.policy) {
    $("vState").innerHTML = "Aucun mandat actif sur ce serveur. L'humain en crée un avec la CLI (commandes ci-dessous) ; le serveur l'applique dès que <code>VAULT_STATE</code> pointe vers <code>data/vault.json</code>.";
    $("vNums").innerHTML = ""; $("vPolicy").innerHTML = ""; $("vLinks").innerHTML = ""; return;
  }
  $("vState").innerHTML = `${v.revoked ? "Kill switch actionné : l'agent refuse de payer." : v.expired ? "Mandat expiré." : v.active ? "Mandat actif : l'agent peut acheter dans l'enveloppe." : ""}${v.mock ? ' <span class="mut small">(chaîne mock : la vérification on-chain reste en attente)</span>' : ""}`;
  $("vNums").innerHTML = [["Accordé", v.granted_kas], ["Dépensé", v.used_kas], ["Retourné (sweep)", v.swept_kas], ["Restant", v.remaining_kas]]
    .map(([k, x]) => `<div class="kpi"><span class="k">${k} (KAS)</span><b>${fmt(x, 4)}</b></div>`).join("");
  const p = v.policy;
  $("vPolicy").innerHTML = `<table>
    <tr><th>Enveloppe</th><td>${fmt(p.allowance_sompi / 1e8, 4)} KAS</td></tr>
    <tr><th>Plafond horaire</th><td>${fmt(p.max_per_hour_sompi / 1e8, 4)} KAS / h</td></tr>
    <tr><th>Prix max par signal</th><td>${fmt(p.max_price_sompi / 1e8, 4)} KAS</td></tr>
    <tr><th>Fournisseurs autorisés</th><td>${(p.providers || []).map(x => `<code>${esc(x)}</code>`).join(" ")}</td></tr>
    <tr><th>Expire</th><td>${new Date(p.expires_at * 1000).toLocaleString("fr-FR")}</td></tr>
    <tr><th>Empreinte de la politique (sha256)</th><td><code>${esc(v.policy_hash)}</code></td></tr>
    <tr><th>Empreinte lue sur Kaspa (SKV1)</th><td><code>${esc(v.onchain_hash || "en attente")}</code></td></tr></table>`;
  const L = [];
  if (v.grant_txid) L.push(`Mandat (SKV1) : ${txLink(v.grant_txid, v.grant_url)}`);
  (v.sweeps || []).forEach(x => L.push(`Retour (SKV2) : ${txLink(x.txid, x.url)}`));
  if (v.revoke_txid) L.push(`Coupe-circuit (SKV0) : ${txLink(v.revoke_txid, v.revoke_url)}${v.revoke_onchain ? ' <b class="ok">confirmé on-chain</b>' : ""}`);
  $("vLinks").innerHTML = L.map(x => `<div class="small" style="padding:3px 0">${x}</div>`).join("");
}

// ---------- agent card ----------
async function loadCard() {
  const r = await api("/.well-known/agent.json");
  if (!r.ok || !r.data) { $("agentCard").textContent = "Carte agent indisponible (/.well-known/agent.json)."; return; }
  const c = r.data;
  $("agentCard").innerHTML = `<b>${esc(c.name || "")}</b> <span class="mut">${esc(c.version || "")}</span><br>${esc(c.description || "")}<br>` +
    (c.address ? `Adresse : <code>${esc(c.address)}</code><br>` : "") + (c.payment ? `Paiement : ${esc(JSON.stringify(c.payment))}<br>` : "") +
    (Array.isArray(c.skills) ? `Compétences : ${c.skills.map(s => `<code>${esc(s.name || s.id || s)}</code>`).join(" ")}` : "");
}

// ---------- track record ----------
function renderTrack(t) {
  const s = t.summary || {};
  $("tStats").innerHTML = [["Décisions", s.decisions_total], ["Ancrées", s.decisions_anchored], ["Vérifiées", s.decisions_verified],
    ["% vérifié", s.pct_verified === null || s.pct_verified === undefined ? "-" : s.pct_verified + " %"], ["Lots VALID", s.batches_valid], ["Lots TAMPERED", s.batches_tampered],
    ["Lots manquants", s.batches_missing], ["En attente d'indexation", s.batches_pending], ["PnL papier net", s.pnl_paper?.pnl_net ?? "-"], ["Win rate", s.pnl_paper?.win_rate ?? "-"]]
    .map(([k, v]) => `<div class="kpi"><span class="k">${esc(k)}</span><b>${esc(v ?? "-")}</b></div>`).join("");
  const rows = (t.batches || []).map(b => `<tr><td>${esc(b.batch_id)}</td><td><span class="vbadge ${esc(b.status)}">${esc(b.status)}</span></td><td>${b.n_decisions}</td>
    <td>${txLink(b.txid, b.url)}</td><td><code>${esc(short(b.stored_root))}</code></td><td><code>${esc(short(b.onchain_root))}</code></td><td class="small mut">${esc(b.reason || "")}</td></tr>`).join("");
  $("tBatches").innerHTML = rows ? `<table><tr><th>Lot</th><th>Verdict</th><th>Décisions</th><th>Ancrage</th><th>Racine locale</th><th>Racine on-chain</th><th>Raison</th></tr>${rows}</table>` : "Aucun lot ancré : lancer quelques étapes puis ancrer (onglet Agent).";
}
async function loadTrack(force) {
  const r = await api("/api/trackrecord");
  if (!r.ok) { $("tBatches").textContent = "Endpoint /api/trackrecord indisponible."; return; }
  renderTrack(r.data);
}
$("tVerify").addEventListener("click", async e => { e.target.disabled = true; e.target.textContent = "Vérification..."; await loadTrack(true); e.target.disabled = false; e.target.textContent = "Lancer la vérification"; });
$("tPrep").addEventListener("click", async e => {
  const b = e.target; b.disabled = true; b.textContent = "Préparation...";
  const s = await api("/api/agent/step", {method: "POST", spend: true, body: {}});
  const a = s.ok ? await api("/api/anchor", {method: "POST", spend: true, body: {}}) : s;
  b.disabled = false; b.textContent = "Préparer la démo (étape + ancrage)";
  $("tTamperOut").innerHTML = needTok(a) ? `<p class="warn">${esc(needTok(a))}</p>` : a.ok ? "<p class='ok small'>Lot ancré : lancez la vérification puis la falsification.</p>" : `<p class="warn small">${esc(a.data?.error || "échec")}</p>`;
  loadTrack(true);
});
$("tTamper").addEventListener("click", async e => {
  e.target.disabled = true; const r = await api("/api/trackrecord/tamper-demo"); e.target.disabled = false; const d = r.data || {};
  $("tTamperOut").innerHTML = d.pending ? `<p class="warn">En attente d'indexation de l'ancrage : réessayez dans quelques secondes.</p>` : d.error ? `<p class="warn">${d.error === "no_anchored_batch" ? "Aucun lot ancré : lancez une étape puis « Ancrer la racine » (ou « Préparer la démo »)." : esc(d.error)}</p>` : !r.ok ? "<p class='bad'>Endpoint indisponible.</p>" :
    `<p>Trade <code>${esc(d.mutated_decision)}</code> modifié en mémoire (${esc(JSON.stringify(d.mutation))}) : <span class="vbadge ${esc(d.before)}">${esc(d.before)}</span> &rarr; <span class="vbadge ${esc(d.after)}">${esc(d.after)}</span>
    <br><span class="small mut">Le vrai journal n'est pas modifié (${d.real_log_modified === false ? "confirmé" : "?"}).</span></p>`;
});

// ---------- 3D BlockDAG + home visuals ----------
// (dynamic import keeps app.js a plain script for `node --check`; a failure here never breaks the other tabs)
async function loadVisuals() {
  try {
    const [d, h] = await Promise.all([import("./dag3d.js"), import("./home.js")]);
    dag = d.createDag({api, needTok, getMode: () => MODE, getNet: () => net, esc, fmt}); home = h.createHome();
    const cur = (location.hash || "#home").slice(1); if (cur === "dag") dag.start(); home.setActive(cur === "home" || !cur);
  } catch (e) { console.error("visuels indisponibles", e); }
}
$("goDag").addEventListener("click", () => show("dag"));

// ---------- boot ----------
(async () => { await loadMode(); loadCard(); netLoop(); loadVisuals(); show((location.hash || "#home").slice(1) in {home: 1, network: 1, dag: 1, wallet: 1, market: 1, agent: 1, track: 1, vault: 1} ? location.hash.slice(1) : "home"); })();
