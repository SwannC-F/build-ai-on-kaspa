// SESAME-K local explorer (TN10, read-only). Plain script: no module, no external requests.
(function () {
  "use strict";
  const $ = id => document.getElementById(id);
  const TXID = /^[0-9a-f]{64}$/, ADDR = /^kaspatest:[a-z0-9]{40,100}$/;
  const PUB = "https://explorer-tn10.kaspa.org";
  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

  const css = `
  body{font-size:17px;max-width:1300px}
  section.card{margin:14px 0;padding:18px}
  #xForm{gap:10px}#xQ{flex:1;min-width:260px;background:#0f1530;border:1px solid var(--line);color:var(--fg);border-radius:10px;padding:14px 16px;font:16px ui-monospace,monospace}
  #xQ:focus{outline:2px solid var(--acc)}
  #xForm button{padding:14px 22px;font-size:16px}
  .big{font-size:22px;font-weight:800}
  .okb{background:var(--ok);color:#052;padding:5px 14px;border-radius:99px;font-weight:800}
  .wait{background:var(--warn);color:#310;padding:5px 14px;border-radius:99px;font-weight:800}
  .chip{display:inline-block;margin-left:6px;padding:2px 10px;border-radius:99px;font-size:12px;font-weight:700;background:#0e3b3a;color:#7ff0e0;border:1px solid #1d7f78}
  .payload{background:#0b1a2a;border:1px solid #1d7f78;border-radius:12px;padding:16px;margin:12px 0}
  .payload .lbl{font-size:24px;font-weight:800;color:#7ff0e0}
  .payload .kv{display:grid;grid-template-columns:170px 1fr;gap:6px 12px;margin-top:10px;font-size:15px}
  .payload .kv b{color:var(--mut);font-weight:600}.payload .kv code{font-size:14px}
  .io{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px}
  .io li{list-style:none;padding:8px 0;border-top:1px solid var(--line);word-break:break-all}.io ul{margin:0;padding:0}
  .grp{margin:14px 0 6px;font-size:16px;color:#7ff0e0}
  .pr{display:grid;grid-template-columns:1fr auto;gap:8px;align-items:center;border-top:1px solid var(--line);padding:9px 0}
  .pr a.go{color:var(--fg);text-decoration:none;cursor:pointer}.pr a.go:hover{color:var(--acc)}
  .pr .id{display:block;font:12px ui-monospace,monospace;color:var(--mut);word-break:break-all}
  .ext{font-size:12px;color:var(--mut)}
  button.alt{border:1px solid var(--line)}
  @media(min-width:1400px){body{font-size:19px}}
  `;
  const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);

  async function api(path) {
    try {
      const r = await fetch(path, {headers: {accept: "application/json"}});
      let d = null; try { d = await r.json(); } catch (e) { /* not json */ }
      return {ok: r.ok, status: r.status, data: d};
    } catch (e) { return {ok: false, status: 0, data: null}; }
  }
  const errMsg = r => (r.data && (r.data.detail || r.data.error)) || (r.status ? "erreur " + r.status : "serveur injoignable");
  const msg = (t, cls) => { const m = $("xMsg"); m.textContent = t; m.className = "small " + (cls || "mut"); };
  const chips = role => role ? `<span class="chip">${esc(role)}</span>` : "";
  const addrLink = a => a ? `<a class="tx" href="#addr=${encodeURIComponent(a)}">${esc(a)}</a>` : "<span class='mut'>inconnue</span>";
  const txLink = t => `<a class="tx" href="#tx=${encodeURIComponent(t)}">${esc(t)}</a>`;
  const kasf = n => (n == null ? "?" : Number(n).toLocaleString("fr-FR", {maximumFractionDigits: 8})) + " KAS";

  function payloadHtml(p) {
    if (!p || p.kind === "none") return `<p class="mut">Aucun payload sur cette transaction.</p>`;
    const d = p.detail || {};
    let kv = "";
    for (const k of Object.keys(d)) kv += `<b>${esc(k)}</b><code>${esc(d[k])}</code>`;
    if (p.kind === "raw" && p.ascii) kv += `<b>texte</b><code>${esc(p.ascii)}</code>`;
    return `<div class="payload"><div class="lbl">${esc(p.label)}</div><div class="kv">${kv}<b>hex</b><code>${esc(p.hex)}</code></div></div>`;
  }

  async function showTx(txid) {
    const v = $("xView"); v.hidden = false; v.innerHTML = `<p class="mut">Lecture de la transaction...</p>`;
    const r = await api("/api/explorer/tx/" + txid);
    if (!r.ok) { v.innerHTML = `<p class="bad big">Introuvable</p><p class="mut">${esc(errMsg(r))}</p>`; return; }
    const t = r.data, p = t.payload || {};
    const outs = t.outputs.map(o => `<li><b>${kasf(o.kas)}</b>${chips(o.role)}<br>${addrLink(o.address)}</li>`).join("");
    const ins = t.inputs.map(i => `<li><b>${i.kas == null ? "montant non résolu" : kasf(i.kas)}</b>${chips(i.role)}<br>${i.address ? addrLink(i.address) : "<span class='mut'>adresse non résolue</span>"}</li>`).join("");
    let anchor = "";
    if (p.kind === "sk1") anchor = `<p><button class="alt" id="xVerify">Vérifier contre le journal local</button></p><div id="xVerifyOut" class="small"></div>`;
    v.innerHTML = `<h2>Transaction</h2>
      <p>${t.accepted ? '<span class="okb">accepté on-chain</span>' : '<span class="wait">non accepté (en attente)</span>'}
         ${t.mock ? '<span class="badge mock">fixture (mode mock)</span>' : ""}
         <span class="mut"> &nbsp;${esc(t.block_time_iso || "heure inconnue")}</span></p>
      <p><code>${esc(t.txid)}</code></p>
      ${t.roles && t.roles.length ? `<p>Rôles SESAME-K : ${t.roles.map(chips).join("")}</p>` : ""}
      <h2>Payload décodé</h2>${payloadHtml(p)}${anchor}
      <div class="io"><div><h2>Entrées</h2><ul>${ins || "<li class='mut'>aucune</li>"}</ul></div><div><h2>Sorties</h2><ul>${outs}</ul></div></div>
      <p class="small mut">Blocs : ${(t.block_hashes || []).map(h => `<code>${esc(h)}</code>`).join(" ") || "?"}</p>
      <p class="small"><a class="tx" href="${PUB}/txs/${encodeURIComponent(t.txid)}" target="_blank" rel="noopener noreferrer">Voir sur l'explorateur public</a> <span class="mut">(lien public, non vérifié)</span></p>`;
    const b = $("xVerify");
    if (b) b.addEventListener("click", () => verifyAnchor(t.txid, p.detail && p.detail.merkle_root));
  }

  async function verifyAnchor(txid, root) {
    const out = $("xVerifyOut"); out.textContent = "Vérification...";
    const r = await api("/api/trackrecord");
    if (!r.ok || !r.data) { out.innerHTML = `<span class="bad">Journal local indisponible.</span>`; return; }
    const b = (r.data.batches || []).find(x => x.txid === txid);
    if (!b) { out.innerHTML = `<span class="warn">Cet ancrage n'appartient pas au journal local actuel (autre exécution ou base vidée). La racine on-chain reste lisible ci-dessus.</span>`; return; }
    const same = b.stored_root && root && b.stored_root === root;
    out.innerHTML = `<span class="vbadge ${esc(b.status)}">${esc(b.status)}</span> lot ${esc(b.batch_id)}, ${esc(b.n_decisions)} décisions. Racine locale ${same ? "identique" : "différente"} de la racine on-chain.`;
  }

  async function showAddr(a) {
    const v = $("xView"); v.hidden = false; v.innerHTML = `<p class="mut">Lecture de l'adresse...</p>`;
    const r = await api("/api/explorer/address/" + encodeURIComponent(a));
    if (!r.ok) { v.innerHTML = `<p class="bad big">Adresse refusée ou introuvable</p><p class="mut">${esc(errMsg(r))}</p>`; return; }
    const d = r.data;
    const rows = d.txs.map(t => `<tr><td>${esc((t.block_time_iso || "").slice(0, 16))}</td><td>${txLink(t.txid)}</td>
      <td>${t.payload && t.payload.kind !== "none" ? `<b>${esc(t.payload.label)}</b>` : "<span class='mut'>transfert</span>"}</td>
      <td>${t.accepted ? "<span class='ok'>accepté</span>" : "<span class='warn'>attente</span>"}</td></tr>`).join("");
    v.innerHTML = `<h2>Adresse</h2><p><code>${esc(d.address)}</code>${chips(d.role)}</p>
      <p class="big">${kasf(d.balance_kas)}</p>
      <h2>20 dernières transactions</h2>
      <table><tr><th>Date</th><th>Txid</th><th>Rôle du payload</th><th>État</th></tr>${rows || "<tr><td colspan=4 class='mut'>aucune</td></tr>"}</table>
      <p class="small"><a class="tx" href="${PUB}/addresses/${encodeURIComponent(d.address)}" target="_blank" rel="noopener noreferrer">Voir sur l'explorateur public</a> <span class="mut">(lien public, non vérifié)</span></p>`;
  }

  function route() {
    const h = location.hash.replace(/^#/, "");
    const m = /^(tx|addr)=(.+)$/.exec(h);
    if (!m) { $("xView").hidden = true; return; }
    const val = decodeURIComponent(m[2]).trim();
    $("xQ").value = val;
    if (m[1] === "tx" && TXID.test(val)) showTx(val);
    else if (m[1] === "addr" && ADDR.test(val)) showAddr(val);
    else { $("xView").hidden = true; msg("Identifiant invalide.", "bad"); }
  }

  $("xForm").addEventListener("submit", e => {
    e.preventDefault();
    const q = $("xQ").value.trim();
    if (TXID.test(q)) { msg("Transaction détectée."); location.hash = "tx=" + q; route(); }
    else if (ADDR.test(q)) { msg("Adresse détectée."); location.hash = "addr=" + encodeURIComponent(q); route(); }
    else if (/^kaspa:/.test(q)) msg("Adresse mainnet refusée : testnet-10 (kaspatest:) uniquement.", "bad");
    else msg("Format non reconnu : txid de 64 caractères hexadécimaux minuscules, ou adresse kaspatest:.", "bad");
  });
  window.addEventListener("hashchange", route);

  async function loadProofs() {
    const r = await api("/api/explorer/proofs"), box = $("xProofs");
    if (!r.ok) { box.innerHTML = `<p class="bad">Preuves indisponibles.</p>`; return; }
    box.innerHTML = r.data.groups.map(g => `<h3 class="grp">${esc(g.title)} <span class="mut">(${g.items.length})</span></h3>` +
      g.items.map(it => {
        if (it.external) return `<div class="pr"><div>${esc(it.label || it.kind)}<span class="id">${esc(it.id)}</span></div>
          <a class="tx ext" href="${esc(it.url)}" target="_blank" rel="noopener noreferrer">Galleon (L2, lien externe, non vérifié)</a></div>`;
        const h = it.kind === "l1_tx" ? "#tx=" + it.id : "#addr=" + encodeURIComponent(it.id);
        return `<div class="pr"><div><a class="go" href="${esc(h)}">${esc(it.label || it.kind)}</a><span class="id">${esc(it.id)}</span></div>
          <a class="go" href="${esc(h)}">Ouvrir &rarr;</a></div>`;
      }).join("")).join("");
  }

  async function loadDag() {
    const r = await api("/api/explorer/dag");
    $("xDaa").textContent = r.ok ? "DAA " + Number(r.data.daa_score).toLocaleString("fr-FR") + (r.data.mock ? " (mock)" : "") : "DAA indisponible";
  }

  loadDag(); setInterval(loadDag, 15000); loadProofs(); route();
})();
