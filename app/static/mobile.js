/* Phone view: gauge, open positions as cards, recent trades. Uses the same API and account as the dashboard. */
(function () {
  const A = window.AT, $ = (s) => document.querySelector(s);
  const mq = window.matchMedia("(max-width: 760px)");
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  const { api, esc, eur, num, pct, price } = A;
  const cls = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
  const signed = (v, d = 2) => (v > 0 ? "+" : "") + eur(v, d);
  const base = (s) => String(s).replace(/(USDT|USDC|\.DE)$/, "");
  const HUES = [212, 262, 174, 24, 330, 48, 142, 292];
  const coin = (s) => { let h = 0; for (const c of base(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0; const k = HUES[h % HUES.length]; return `<span class="m-coin" aria-hidden="true" style="background:linear-gradient(145deg,hsl(${k} 82% 62%),hsl(${k + 26} 76% 42%))">${esc(base(s).slice(0, base(s).length > 3 ? 1 : 2))}</span>`; };
  const NAMES = { swing: "Swing-Ausbruch", trend: "Trendfolge", momentum: "Momentum", breakout: "Ausbruch", mean_reversion: "Mean Reversion", daytrading: "Daytrading", scalping: "Scalping" };
  const held = (t) => { const h = (Date.now() / 1000 - t) / 3600; return h < 1 ? `${Math.max(1, Math.round(h * 60))} min` : h < 48 ? `${Math.round(h)} Std.` : `${Math.round(h / 24)} Tagen`; };
  const when = (t) => new Date(t * 1000).toLocaleString("de-DE", { timeZone: "Europe/Berlin", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }).replace(",", "");

  // ---------------------------------------------------------------- gauge
  const CX = 160, CY = 156, R = 122, A0 = 135, SWEEP = 270;
  const pt = (deg, r) => [CX + r * Math.cos((deg * Math.PI) / 180), CY + r * Math.sin((deg * Math.PI) / 180)];
  const arc = (a, b, r) => { const [x, y] = pt(a, r), [X, Y] = pt(b, r); return `M${x} ${y}A${r} ${r} 0 ${b - a > 180 ? 1 : 0} 1 ${X} ${Y}`; };
  /* next milestone above the current balance, as a multiple of the start capital */
  const goalFor = (eq, start) => start * ([1.1, 1.25, 1.5, 2, 3, 5, 10, 25, 50, 100].find((m) => eq < start * m) || 1000);
  function gauge(p) {
    const end = A0 + SWEEP * p, [kx, ky] = pt(end, R);
    const ticks = Array.from({ length: 61 }, (_, i) => { const a = A0 + (SWEEP * i) / 60, [x, y] = pt(a, R + 13), [X, Y] = pt(a, R + (i % 10 ? 18 : 22)); return `<path d="M${x} ${y}L${X} ${Y}" stroke="${i / 60 <= p && p > 0 ? "#8fdcff" : "rgba(150,170,255,.32)"}" stroke-width="1.6"/>`; }).join("");
    return `<svg viewBox="0 0 320 298" aria-hidden="true"><defs><linearGradient id="mg" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#4f8dff"/><stop offset="1" stop-color="#8ff3ff"/></linearGradient><filter id="mb" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="5"/></filter></defs>
      <circle class="m-ring" cx="${CX}" cy="${CY}" r="146" fill="none" stroke="rgb(var(--glow))" stroke-width="2.5"/>
      <path d="${arc(A0, A0 + SWEEP, R)}" stroke="rgba(92,112,240,.42)" stroke-width="13" fill="none" stroke-linecap="round"/>${ticks}
      ${p > 0.004 ? `<path d="${arc(A0, end, R)}" stroke="url(#mg)" stroke-width="13" fill="none" stroke-linecap="round" filter="url(#mb)" opacity=".75"/><path d="${arc(A0, end, R)}" stroke="url(#mg)" stroke-width="13" fill="none" stroke-linecap="round"/>` : ""}
      <circle cx="${kx}" cy="${ky}" r="15" fill="#fff" opacity=".55" filter="url(#mb)"/><circle cx="${kx}" cy="${ky}" r="9" fill="#fff"/></svg>`;
  }
  let shown = null, raf = 0;
  const balSize = (s) => Math.round((s.length > 11 ? 37 : s.length > 10 ? 41 : s.length > 9 ? 44 : 52) * Math.min(1, ($("#m-gauge").clientWidth || 360) / 362)) + "px";
  function setBalance(el, to) {
    cancelAnimationFrame(raf);
    const from = shown && shown.acct === A.account() ? shown.v : to; shown = { acct: A.account(), v: to };
    const put = (v) => { const s = eur(v); el.textContent = s; el.style.fontSize = balSize(s); };
    if (from === to || calm.matches) return put(to);
    const t0 = performance.now(); const f = (t) => { const k = Math.min(1, (t - t0) / 900), e = 1 - Math.pow(1 - k, 3); put(from + (to - from) * e); if (k < 1) raf = requestAnimationFrame(f); }; raf = requestAnimationFrame(f);
    const g = $(".m-gauge"); g.classList.remove("pulse"); void g.offsetWidth; g.classList.add("pulse");
  }

  // ---------------------------------------------------------------- candles
  const cache = new Map();
  const tfFor = (p) => { const h = (Date.now() / 1000 - p.entry_time) / 3600; return h < 11 ? "15m" : h < 46 ? "1h" : h < 180 ? "4h" : "1d"; };
  async function chart(p, cv) {
    const tf = tfFor(p), key = p.symbol + tf; let c = cache.get(key);
    if (!c || Date.now() - c.at > 60000) {
      try { const d = await api(`/api/candles?symbol=${encodeURIComponent(p.symbol)}&tf=${tf}&limit=56&asset_class=${p.asset_class}`); c = { at: Date.now(), d }; cache.set(key, c); if (cache.size > 40) cache.delete(cache.keys().next().value); }
      catch (e) { if (!c) return draw(cv, p, null); }
    }
    draw(cv, p, c.d);
  }
  function draw(cv, p, d) {
    const w = cv.clientWidth, h = cv.clientHeight, r = Math.min(3, window.devicePixelRatio || 1); if (!w) return;
    cv.width = w * r; cv.height = h * r; const g = cv.getContext("2d"); g.scale(r, r); g.clearRect(0, 0, w, h);
    g.font = '500 11px "Inter", -apple-system, sans-serif'; g.textBaseline = "middle";
    if (!d || !d.c || !d.c.length) { g.fillStyle = "#98a3dc"; g.textAlign = "center"; g.fillText("Kursdaten gerade nicht erreichbar", w / 2, h / 2); return; }
    const last = p.last_price || d.c[d.c.length - 1], n = d.c.length;
    let lo = Math.min(...d.l, p.entry_price, last), hi = Math.max(...d.h, p.entry_price, last);
    const near = (v) => v > 0 && v > lo - (hi - lo) * 0.45 && v < hi + (hi - lo) * 0.45, stop = near(p.stop_loss);
    if (stop) { lo = Math.min(lo, p.stop_loss); hi = Math.max(hi, p.stop_loss); }
    const pad = (hi - lo) * 0.07 || hi * 0.01; lo -= pad; hi += pad;
    const lw = Math.max(...[last, p.entry_price].map((v) => g.measureText(price(v)).width)) + 16, W = w - lw - 6, y = (v) => 8 + ((hi - v) / (hi - lo)) * (h - 16), x = (i) => 4 + ((i + 0.5) * (W - 8)) / n, bw = Math.max(2, ((W - 8) / n) * 0.62);
    const line = (v, col, txt) => { g.strokeStyle = col; g.lineWidth = 1; g.setLineDash([3, 4]); g.beginPath(); g.moveTo(0, y(v)); g.lineTo(W, y(v)); g.stroke(); g.setLineDash([]); g.fillStyle = col; g.textAlign = "left"; const up = y(v) > 20; g.fillText(txt, 2, y(v) + (up ? -8 : 9)); };
    for (let i = 0; i < n; i++) { const up = d.c[i] >= d.o[i], col = up ? "#5df2c2" : "#ff6b93"; g.strokeStyle = g.fillStyle = col; g.lineWidth = 1.1; g.beginPath(); g.moveTo(x(i), y(d.h[i])); g.lineTo(x(i), y(d.l[i])); g.stroke(); const a = y(Math.max(d.o[i], d.c[i])), b = y(Math.min(d.o[i], d.c[i])); g.fillRect(x(i) - bw / 2, a, bw, Math.max(1.5, b - a)); }
    line(p.entry_price, "rgba(214,222,255,.85)", "Einstieg"); if (stop) line(p.stop_loss, "rgba(255,140,170,.8)", "Stop");
    let ei = d.t.findIndex((t) => t > p.entry_time); ei = ei < 0 ? n - 1 : ei - 1;
    if (ei >= 0) { const col = p.side === "long" ? "#5df2c2" : "#ff6b93"; g.save(); g.shadowColor = col; g.shadowBlur = 14; g.strokeStyle = col; g.lineWidth = 2.5; g.fillStyle = "#0d1250"; g.beginPath(); g.arc(x(ei), y(p.entry_price), 7.5, 0, 7); g.fill(); g.stroke(); g.restore(); g.fillStyle = col; const s = p.side === "long" ? -1 : 1; g.beginPath(); g.moveTo(x(ei), y(p.entry_price) + 3.4 * s); g.lineTo(x(ei) - 3.2, y(p.entry_price) - 2.4 * s); g.lineTo(x(ei) + 3.2, y(p.entry_price) - 2.4 * s); g.fill(); }
    const win = p.unrealized_eur >= 0, py = Math.max(11, Math.min(h - 11, y(last))); g.fillStyle = win ? "#5df2c2" : "#ff6b93"; g.beginPath(); g.roundRect ? g.roundRect(w - lw, py - 11, lw, 22, 7) : g.rect(w - lw, py - 11, lw, 22); g.fill(); g.fillStyle = "#08102e"; g.textAlign = "center"; g.font = '700 11px "Inter", -apple-system, sans-serif'; g.fillText(price(last), w - lw / 2, py + 0.5);
  }

  // ---------------------------------------------------------------- page
  let open = [], idx = 0, sig = "";
  function card(p) {
    const u = p.unrealized_eur, saved = p.side === "long" ? p.stop_loss >= p.entry_price : p.stop_loss <= p.entry_price;
    return `<div class="m-card ${u > 0 ? "up" : u < 0 ? "down" : ""}" data-pid="${p.id}"><div class="m-card-h">${coin(p.symbol)}<div class="m-name"><b>${esc(base(p.symbol))}</b><div>${esc(NAMES[p.strategy] || p.strategy)} · ${eur(p.notional_eur, 0)}</div></div><span class="m-side ${p.side}">${p.side === "long" ? "Long" : "Short"}</span></div>
      <canvas class="m-chart" role="img" aria-label="Kursverlauf ${esc(base(p.symbol))} mit Einstieg"></canvas>
      <div class="m-steps"><div class="m-step"><i>✓</i>Scan</div><span class="m-link"></span><div class="m-step"><i>✓</i>Einstieg</div><span class="m-link"></span><div class="m-step now"><i></i>Halten</div><span class="m-link off"></span><div class="m-step off"><i></i>Ausstieg</div></div>
      <div class="m-foot"><div>Offen seit ${held(p.entry_time)}<br>${saved ? "Stop im Gewinn, abgesichert" : `Stop bei ${price(p.stop_loss)}`}</div><div class="m-pnl ${cls(u)}">${signed(u)}</div></div></div>`;
  }
  const dots = () => { const n = Math.min(open.length, 15); $("#m-dots").innerHTML = n > 1 ? Array.from({ length: n }, (_, i) => `<i class="${i === idx ? "on" : ""}"></i>`).join("") : ""; };
  function drawVisible() { const cs = document.querySelectorAll("#m-cards .m-card"); [idx, idx + 1].forEach((i) => { if (cs[i] && open[i]) chart(open[i], cs[i].querySelector("canvas")); }); }

  async function render(o) {
    head(o);
    const [pos, perf, fills] = await Promise.all([api("/api/positions?status=open"), api("/api/performance"), api("/api/positions?status=closed&limit=12")]);
    const el = $("#m-home"), t = perf.total || {}, start = o.starting_capital, goal = goalFor(o.equity, start), p = Math.max(0, Math.min(1, (o.equity - start) / (goal - start)));
    if (!$("#m-gauge")) el.innerHTML = `<div id="m-alert"></div><div class="m-gauge" id="m-gauge"><div id="m-svg"></div><div class="m-center"><div class="m-day" id="m-day"></div><div class="m-lab">Kontostand</div><div class="m-bal" id="m-bal"></div><div class="m-tot" id="m-tot"></div><div class="m-mult" id="m-mult"></div></div><div class="m-ends"><span id="m-start"></span><span id="m-goal"></span></div></div><div class="m-tiles" id="m-tiles"></div><div class="m-cards" id="m-cards"></div><div class="m-dots" id="m-dots"></div><div class="m-list-h"><b>Letzte Trades</b><span id="m-wl"></span></div><div id="m-fills"></div>`;
    const stop = o.kill_switch.active ? `Kill Switch aktiv: ${o.kill_switch.reason || ""}` : o.halt.active ? `Handel pausiert: ${o.halt.reason || ""}` : "";
    $("#m-alert").innerHTML = (o.synthetic ? '<div class="m-note alert">Synthetische Testdaten, keine echten Kurse.</div>' : "") + (stop ? `<div class="m-note alert">${esc(stop)}</div>` : "");
    $("#m-gauge").classList.toggle("up", o.daily_pnl > 0.005); $("#m-gauge").classList.toggle("down", o.daily_pnl < -0.005);
    $("#m-svg").innerHTML = gauge(p);
    $("#m-day").innerHTML = `<span class="${cls(o.daily_pnl)}">${signed(o.daily_pnl)}</span> <small>heute</small>`;
    setBalance($("#m-bal"), o.equity);
    const diff = o.equity - start; $("#m-tot").className = "m-tot " + cls(diff); $("#m-tot").textContent = `${signed(diff)} · ${pct(o.total_return_pct, 1)}`;
    $("#m-mult").textContent = num(o.equity / start, 2) + "×";
    $("#m-start").textContent = `Start ${eur(start, 0)}`; $("#m-goal").textContent = `Ziel ${eur(goal, 0)}`;
    const tile = (l, v, c = "") => `<div class="m-tile"><span>${l}</span><b class="${c}">${v}</b></div>`;
    $("#m-tiles").innerHTML = tile("Trades", t.trades || 0) + tile("Treffer", t.trades ? num(t.win_rate * 100, 0) + " %" : "–") + tile("Bester", t.trades ? signed(t.best_eur, Math.abs(t.best_eur) < 100 ? 1 : 0).replace(/\s?€/, " €") : "–", t.trades ? cls(t.best_eur) : "") + tile("Offen", o.open_positions);
    const wrap = $("#m-cards"), ns = A.account() + pos.map((x) => x.id).join(), keep = ns === sig ? wrap.scrollLeft : 0; sig = ns; open = pos; if (!keep) idx = 0;
    if (pos.length) { wrap.innerHTML = pos.map(card).join(""); wrap.scrollLeft = keep; }
    else { const c = o.last_cycle; wrap.innerHTML = `<div class="m-card"><div class="m-card-h"><span class="m-coin" style="background:linear-gradient(145deg,#7fd6ff,#4f66ff)" aria-hidden="true">◎</span><div class="m-name"><b>Bot sucht</b><div>Keine offene Position</div></div></div><div class="m-steps" style="margin-top:18px"><div class="m-step now"><i></i>Scan</div><span class="m-link off"></span><div class="m-step off"><i></i>Einstieg</div><span class="m-link off"></span><div class="m-step off"><i></i>Halten</div><span class="m-link off"></span><div class="m-step off"><i></i>Ausstieg</div></div><div class="m-foot"><div>${c ? `${c.markets_scanned} Märkte geprüft, ${c.analysed} im Detail, ${c.signals} Signale im letzten Durchlauf.` : "Der erste Durchlauf startet gleich."}</div></div></div>`; }
    wrap.onscroll = () => { const i = Math.round(wrap.scrollLeft / (wrap.clientWidth - 18)); if (i !== idx) { idx = Math.max(0, Math.min(open.length - 1, i)); dots(); drawVisible(); } };
    wrap.querySelectorAll("[data-pid]").forEach((c) => (c.onclick = () => A.openPosition(c.dataset.pid)));
    dots(); drawVisible();
    $("#m-wl").textContent = t.trades ? `${t.wins} gewonnen · ${t.losses} verloren` : "";
    const mx = Math.max(1e-9, ...fills.map((f) => Math.abs(f.pnl_eur || 0)));
    $("#m-fills").innerHTML = fills.length ? fills.map((f) => `<button class="m-fill ${f.pnl_eur < 0 ? "loss" : ""}" data-pid="${f.id}">${coin(f.symbol)}<div><b>${esc(base(f.symbol))}</b><div class="w">${f.side === "long" ? "Long" : "Short"} · ${when(f.exit_time)}</div></div><div><div class="m-bar" style="width:${Math.max(6, (Math.abs(f.pnl_eur || 0) / mx) * 100)}%"></div></div><div class="v ${cls(f.pnl_eur)}">${signed(f.pnl_eur)}</div></button>`).join("") : '<div class="m-note">Noch keine abgeschlossenen Trades auf diesem Konto.</div>';
    $("#m-fills").querySelectorAll("[data-pid]").forEach((b) => (b.onclick = () => A.openPosition(b.dataset.pid)));
  }

  // ---------------------------------------------------------------- header, navigation, account picker
  function head(o) {
    const a = A.accounts().find((x) => x.name === A.account());
    $("#m-acct-name").innerHTML = `${esc(a ? a.label : "Konto")} <i>· Paper-Trading</i>`;
    $("#m-dot").className = "dot " + (o ? o.health : "");
  }
  const ICON = {
    overview: '<path d="M4 11.5 12 4l8 7.5V20h-5.5v-5h-5v5H4z"/>', scanner: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
    terminal: '<path d="M7 4v4m0 7v5M17 4v7m0 6v3"/><rect x="4.7" y="8" width="4.6" height="7" rx="1"/><rect x="14.7" y="11" width="4.6" height="6" rx="1"/>',
    performance: '<path d="M4 19V5m0 14h16M7.5 15l4-5 3.2 3L20 7"/>', system: '<circle cx="12" cy="12" r="3"/><path d="M12 3.5v3m0 11v3M3.5 12h3m11 0h3M6 6l2.1 2.1m7.8 7.8L18 18M18 6l-2.1 2.1m-7.8 7.8L6 18"/>',
  };
  $("#m-nav").innerHTML = [["overview", "Start"], ["scanner", "Märkte"], ["terminal", "Chart"], ["performance", "Bilanz"], ["system", "System"]].map(([k, l]) => `<button data-tab="${k}"><svg viewBox="0 0 24 24" aria-hidden="true">${ICON[k]}</svg>${l}</button>`).join("");
  $("#m-nav").querySelectorAll("button").forEach((b) => (b.onclick = () => { A.showTab(b.dataset.tab); window.scrollTo(0, 0); }));
  function onTab(name) { $("#m-nav").querySelectorAll("button").forEach((b) => { const on = b.dataset.tab === (name === "agents" ? "system" : name); b.classList.toggle("active", on); on ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"); }); }
  async function picker() {
    const s = $("#m-sheet"); let ac = A.accounts(); try { ac = await api("/api/accounts"); } catch (e) {}
    const opt = (a) => `<button class="m-opt ${a.name === A.account() ? "on" : ""}" data-a="${esc(a.name)}" aria-pressed="${a.name === A.account()}"><div><b>${esc(a.label)}</b><div class="d">${num(a.risk_per_trade_pct, a.risk_per_trade_pct < 1 ? 2 : 0)} % Risiko · max. ${a.max_open_positions} Trades</div></div>${a.equity != null ? `<span class="e">${eur(a.equity)}<small class="${cls(a.return_pct)}">${pct(a.return_pct, 1)}</small></span>` : ""}<span class="m-tog" aria-hidden="true"></span></button>`;
    const main = ac.filter((a) => !a.venue), kr = ac.filter((a) => a.venue);
    s.innerHTML = `<div class="m-sheet-h"><div><h3>Konto wählen</h3><p>Alle handeln mit virtuellem Geld.</p></div><button class="m-x" aria-label="Schließen">×</button></div>${main.map(opt).join("")}${kr.length ? `<div class="m-group">Kraken-Test, nur dort handelbare Coins</div>${kr.map(opt).join("")}` : ""}`;
    s.classList.add("open"); document.body.style.overflow = "hidden";
    const close = () => { s.classList.remove("open"); document.body.style.overflow = ""; };
    s.querySelector(".m-x").onclick = close;
    s.querySelectorAll(".m-opt").forEach((b) => (b.onclick = () => { sig = ""; A.setAccount(b.dataset.a); close(); window.scrollTo(0, 0); }));
  }
  $("#m-agents").onclick = () => { A.showTab("agents"); window.scrollTo(0, 0); };
  $("#m-acct").onclick = picker;
  $("#m-health").onclick = () => $("#health-pill").click();
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && $("#m-sheet").classList.contains("open")) $("#m-sheet .m-x").click(); });
  mq.addEventListener("change", () => A.refresh());
  window.addEventListener("resize", () => { if (mq.matches) drawVisible(); });
  window.Mobile = { on: () => mq.matches, render, head, onTab };
  onTab(A.tab());
  if (mq.matches && A.accounts().length) A.refresh(); // the dashboard was faster than this file
})();
