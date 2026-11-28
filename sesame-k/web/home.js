// SESAME-K home visuals: slide carousel (deck v3) and video control. Same-origin media only (/site-media/...).
const $ = id => document.getElementById(id);
const N = 10, AUTO_MS = 5000;

export function createHome() {
  const stage = $("slideStage"), dots = $("slideDots"), car = $("carousel");
  const imgs = [], dotBtns = [];
  let cur = 0, timer = null, active = false, hover = false;
  for (let i = 1; i <= N; i++) {
    const im = document.createElement("img");
    im.alt = "Diapositive " + i + " sur " + N; im.decoding = "async"; im.loading = i === 1 ? "eager" : "lazy";
    im.src = "/site-media/s-" + i + ".png"; stage.appendChild(im); imgs.push(im);
    const d = document.createElement("button"); d.className = "alt"; d.setAttribute("aria-label", "Aller à la diapositive " + i);
    d.addEventListener("click", () => { go(i - 1); restart(); }); dots.appendChild(d); dotBtns.push(d);
  }
  function go(i) {
    cur = (i + N) % N; imgs.forEach((im, k) => im.classList.toggle("on", k === cur)); dotBtns.forEach((d, k) => d.classList.toggle("on", k === cur));
    const nx = imgs[(cur + 1) % N]; if (nx.loading === "lazy") nx.loading = "eager";           // prefetch the next one
  }
  function restart() { stop(); if (active && !hover && !document.hidden) timer = setInterval(() => go(cur + 1), AUTO_MS); }
  function stop() { if (timer) { clearInterval(timer); timer = null; } }
  $("slidePrev").addEventListener("click", () => { go(cur - 1); restart(); });
  $("slideNext").addEventListener("click", () => { go(cur + 1); restart(); });
  car.addEventListener("mouseenter", () => { hover = true; stop(); });
  car.addEventListener("mouseleave", () => { hover = false; restart(); });
  car.addEventListener("keydown", e => { if (e.key === "ArrowLeft") { go(cur - 1); restart(); } else if (e.key === "ArrowRight") { go(cur + 1); restart(); } });
  document.addEventListener("visibilitychange", restart);
  go(0);
  return {
    // called when the Accueil tab is shown or hidden: no timers and no video decoding in the background
    setActive(on) {
      active = on; restart();
      const v = $("homeVideo"); if (!v) return;
      if (on) { const p = v.play(); if (p && p.catch) p.catch(() => {}); } else v.pause();
    },
  };
}
