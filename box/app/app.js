// Mesés önuralom – a tévén futó csatorna-felület
// Licenc: GPLv3
"use strict";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const BAND_ORDER = ["baby", "18h-2", "2-3", "3-4", "4-5"];
const S = {
  screen: null, cat: { children: [], stories: [], bands: {}, recent: [] },
  child: null, axis: null, picks: [], story: null, stars: 0,
  focus: 0, timers: [], pendingReload: false, paused: false, kidList: [],
};

// ------------------------------------------------------------ égbolt
(function sky() {
  const s = $("#sky");
  for (let i = 0; i < 80; i++) {
    const e = document.createElement("i");
    const z = Math.random() < 0.12 ? 4 : 2 + Math.random();
    Object.assign(e.style, { left: Math.random() * 100 + "%", top: Math.random() * 100 + "%",
      width: z + "px", height: z + "px", animationDelay: Math.random() * 4 + "s" });
    s.appendChild(e);
  }
})();

function starSVG() {
  return `<svg class="star" viewBox="0 0 100 100" aria-hidden="true">
    <path class="body" d="M50 4l13.6 29.4 32 3.6-23.8 21.8 6.6 31.6L50 74.6 21.6 90.4l6.6-31.6L4.4 37l32-3.6z"/>
    <circle class="eye" cx="40" cy="48" r="4.5"/><circle class="eye" cx="60" cy="48" r="4.5"/>
    <path class="smile" d="M41 60q9 7 18 0" fill="none" stroke="#5a3a00" stroke-width="4" stroke-linecap="round"/>
    <path class="sleep" d="M34 50q6 5 12 0M54 50q6 5 12 0"/></svg>`;
}
function renderStars(box, n, asleep) {
  if (box.childElementCount !== n) box.innerHTML = starSVG().repeat(n);
  [...box.children].forEach((st, i) => st.classList.toggle("asleep", i < asleep));
}
const starsFor = (sec) => Math.max(3, Math.min(8, Math.round((sec || 600) / 120)));

// ------------------------------------------------------------ életkor
function monthsOld(birth) {
  const [y, m] = birth.split("-").map(Number);
  const n = new Date();
  return (n.getFullYear() - y) * 12 + (n.getMonth() + 1 - m);
}
function bandFor(mo) {
  if (mo < 18) return "baby";
  if (mo < 24) return "18h-2";
  if (mo < 36) return "2-3";
  if (mo < 48) return "3-4";
  return "4-5";
}
const ageLabel = (mo) => (mo < 24 ? `${Math.max(0, mo)} hónapos` : `${Math.floor(mo / 12)} éves`);

// ------------------------------------------------------------ szerver
async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  return r.json();
}
function report(msg) { api("/api/log", { msg }).catch(() => {}); }
window.addEventListener("error", (e) => report(`JS hiba: ${e.message} (${e.lineno})`));

async function loadCatalog() {
  try {
    S.cat = await api("/api/catalog");
  } catch (e) {
    report("katalógus nem tölthető: " + e);
  }
  if (S.screen === "home") { renderHome(); applyFocus(); publish(); }
}

function publish(info = {}) {
  const options = S.screen === "home" ? S.kidList.map((k) => ({ label: k.name, sub: k.sub }))
    : S.screen === "choice" ? [{ label: "Szív" }, { label: "Ész" }]
    : S.screen === "pick" ? S.picks.map((s) => ({ label: s.title, sub: s.series }))
    : [];
  api("/api/state", { screen: S.screen, options, info: { child: S.child?.name, story: S.story?.title, ...info } }).catch(() => {});
}

// ------------------------------------------------------------ képernyők
function clearTimers() { S.timers.forEach((t) => clearTimeout(t)); S.timers = []; }
function later(fn, ms) { S.timers.push(setTimeout(fn, ms)); }
function every(fn, ms) { S.timers.push(setInterval(fn, ms)); }

function show(name) {
  clearTimers();
  if (S.screen === "play" && name !== "play") {
    const v = $("#video"); v.pause(); v.removeAttribute("src"); v.load();
  }
  $$(".screen").forEach((s) => s.classList.remove("on", "vis"));
  const el = $("#s-" + name);
  el.classList.add("on");
  requestAnimationFrame(() => requestAnimationFrame(() => el.classList.add("vis")));
  S.screen = name; S.focus = 0;
  ({ home: renderHome, choice: () => {}, pick: renderPick, prep: renderPrep, play: startPlay,
     close: renderClose, bye: renderBye, sleep: () => {}, baby: () => {}, msg: () => {} })[name]();
  applyFocus();
  publish();
  if ((name === "home" || name === "sleep") && S.pendingReload) location.reload();
}

function showMsg(title, text) {
  $("#msg-title").textContent = title;
  $("#msg-text").textContent = text;
  show("msg");
}

function renderHome() {
  S.child = null; S.story = null;
  const kids = S.cat.children || [];
  const list = kids.map((k) => { const mo = monthsOld(k.birth); return { name: k.name, band: bandFor(mo), sub: ageLabel(mo), color: k.color || "#c62d3f" }; });
  if (kids.length > 1) {
    const youngest = list.reduce((a, b) => (BAND_ORDER.indexOf(a.band) <= BAND_ORDER.indexOf(b.band) ? a : b));
    list.push({ name: "Mindenki", band: youngest.band, sub: "együtt", color: "#7d2a5c", all: true });
  }
  if (!kids.length) list.push({ name: "Próba", band: "2-3", sub: "2–3 éves", color: "#7d2a5c", demo: true });
  S.kidList = list;
  const box = $("#kids");
  box.innerHTML = "";
  list.forEach((c) => {
    const b = document.createElement("button");
    b.className = "tile";
    b.innerHTML = `<span class="kid-dot" style="background:${esc(c.color)}">${c.all ? "★" : esc(c.name[0].toUpperCase())}</span>
      <span class="kid-name">${esc(c.name)}</span><span class="kid-age">${esc(c.sub)}</span>`;
    b.onclick = () => pickChild(c);
    box.appendChild(b);
  });
  const host = (S.cat.host || "mesegep") + ".local";
  $("#home-hint").textContent = kids.length ? `Távirányító a telefonon: ${host}/tav` : `Állítsd be a gyerekeket a kezelőoldalon: ${host}/admin`;
}

function pickChild(c) {
  S.child = c;
  show(c.band === "baby" ? "baby" : "choice");
}

function suggest(band, axis) {
  const all = S.cat.stories || [];
  const max = ((S.cat.bands || {})[band] || 20) * 60 + 90;
  const recent = new Set(S.cat.recent || []);
  const safe = (s) => s.scary !== "erős";
  const score = (s) => (s[axis] ?? 0) * 10 + (s.duration && s.duration <= max ? 5 : 0)
    - (recent.has(s.id) ? 8 : 0) - (s.sticky === "magas" ? 3 : 0) + Math.random() * 2;
  // a korsáv időkerete: hosszabb mesét csak szülői jóváhagyással (mesetár: „hosszú, engedélyezve") ajánl
  const fits = (s) => !s.duration || s.duration <= max || s.long_ok;
  const inBand = all.filter((s) => (s.bands || []).includes(band) && safe(s) && fits(s));
  let pool = inBand.filter((s) => (s[axis] ?? 0) >= 2);
  if (pool.length < 3) pool = pool.concat(inBand.filter((s) => !pool.includes(s)));
  if (pool.length < 3) pool = pool.concat(all.filter((s) => !(s.bands || []).length && safe(s) && (!s.duration || s.duration <= max) && !pool.includes(s)));
  return pool.map((s) => [score(s), s]).sort((a, b) => b[0] - a[0]).slice(0, 3).map((x) => x[1]);
}

function chooseAxis(axis) {
  S.axis = axis;
  S.picks = suggest(S.child.band, axis);
  if (!S.picks.length) return showMsg("Ehhez még nincs mese", "Húzz be meséket a Mesek mappába, és a kezelőoldalon add meg a korsávjukat.");
  show("pick");
}
$$("[data-pick]").forEach((b) => (b.onclick = () => chooseAxis(b.dataset.pick)));
$$("[data-act=home]").forEach((b) => (b.onclick = () => show("home")));

function renderPick() {
  const box = $("#stories");
  box.innerHTML = "";
  S.picks.forEach((s) => {
    const n = starsFor(s.duration);
    const b = document.createElement("button");
    b.className = "tile";
    b.innerHTML = `<span class="st-series">${esc(s.series || " ")}</span><span class="st-title">${esc(s.title)}</span>
      <span class="st-len">${starSVG().repeat(n)}&nbsp; ${Math.max(1, Math.round((s.duration || 0) / 60))} perc</span>`;
    b.onclick = () => { S.story = s; S.stars = n; show("prep"); };
    box.appendChild(b);
  });
  const unsorted = S.picks.some((s) => !(s.bands || []).length);
  $("#pick-hint").textContent = unsorted ? "Ezek közül néhány mese még nincs besorolva." : "";
}

function renderPrep() {
  const who = S.child.all ? "Ma" : S.child.demo ? "Ma" : `${S.child.name}, ma`;
  $("#prep-title").textContent = `${who} ${S.stars} csillagos mesét nézünk.`;
  renderStars($("#prep-stars"), S.stars, 0);
  later(() => show("play"), 7000);
}

// ------------------------------------------------------------ lejátszás
const video = $("#video");
function startPlay() {
  S.paused = false;
  $("#soon").classList.remove("on");
  $("#paused").classList.remove("on");
  renderStars($("#play-stars"), S.stars, 0);
  video.src = "/media/" + encodeURIComponent(S.story.id);
  video.play().catch((e) => report("lejátszás nem indult: " + e));
  every(() => publish({ pos: Math.round(video.currentTime), dur: Math.round(video.duration || 0), paused: S.paused }), 5000);
}
video.addEventListener("timeupdate", () => {
  if (S.screen !== "play" || !video.duration) return;
  const left = video.duration - video.currentTime;
  renderStars($("#play-stars"), S.stars, Math.min(S.stars - 1, Math.floor((video.currentTime / video.duration) * S.stars)));
  $("#soon").classList.toggle("on", left <= 60 && video.duration > 120);
});
video.addEventListener("ended", () => {
  if (S.screen !== "play") return;
  api("/api/played", { id: S.story.id, child: S.child?.name }).catch(() => {});
  show("close");
});
video.addEventListener("error", () => {
  if (S.screen !== "play" || !video.getAttribute("src")) return;
  report(`videóhiba (${video.error && video.error.code}): ${S.story && S.story.title}`);
  showMsg("Ez a mese most nem indul el", "Válassz egy másikat — a hibát a kezelőoldal naplójában látod.");
});
function setPause(p) {
  S.paused = p;
  p ? video.pause() : video.play().catch(() => {});
  $("#paused").classList.toggle("on", p);
  publish({ paused: p });
}

// ------------------------------------------------------------ lezárás és elköszönés
function renderClose() {
  renderStars($("#close-stars"), S.stars, S.stars);
  $(".bigbutton").classList.remove("pressed");
  later(() => show("sleep"), 5 * 60 * 1000);   // ha senki nem nyomja meg, csendben elsötétül
}
function closeStory() {
  $(".bigbutton").classList.add("pressed");
  later(() => show("bye"), 700);
}
function renderBye() {
  const h = new Date().getHours();
  const evening = h >= 17 || h < 5;
  const name = S.child.all ? "gyerekek" : S.child.demo ? "" : S.child.name;
  $("#bye-title").textContent = evening ? `Jó éjt${name ? ", " + name : ""}!` : `Ügyes voltál${name && !S.child.all ? ", " + name : ""}!`;
  $("#bye-text").textContent = evening ? "Te zártad le a mesét. Most pihenünk." : "Te zártad le a mesét. Jöhet a következő!";
  later(() => show("sleep"), 12000);
}

// ------------------------------------------------------------ vezérlés
function focusables() { return $$(".tile", $("#s-" + S.screen)); }
function applyFocus() {
  const f = focusables();
  f.forEach((t, i) => t.classList.toggle("focus", i === S.focus));
}
function moveFocus(d) {
  const n = focusables().length;
  if (!n) return;
  S.focus = (S.focus + d + n) % n;
  applyFocus();
}
function goBack() {
  const back = { choice: "home", pick: "choice", prep: "pick", baby: "home", msg: "home" }[S.screen];
  if (back) show(back);
}

function act(a) {
  const sc = S.screen;
  if (a === "button") { if (sc === "close") closeStory(); return; }   // a nagy gomb csak a végén számít
  if (sc === "play") { if (a === "back") show("home"); else if (a === "ok" || a === "pause") setPause(!S.paused); return; }
  if (sc === "close") { if (a === "ok") closeStory(); return; }
  if (sc === "bye") { if (a === "ok") show("sleep"); return; }
  if (sc === "sleep") { if (a === "ok" || a === "back") show("home"); return; }
  if (sc === "prep" && a === "ok") { show("play"); return; }
  if (a === "prev" || a === "next") return moveFocus(a === "next" ? 1 : -1);
  if (a === "ok") { const t = focusables()[S.focus]; if (t) t.click(); return; }
  if (a === "back") goBack();
}

document.addEventListener("keydown", (e) => {
  const k = e.key;
  const a = (k === "ArrowLeft" || k === "ArrowUp") ? "prev"
    : (k === "ArrowRight" || k === "ArrowDown") ? "next"
    : (k === "Enter" || k === "NumpadEnter") ? "ok"
    : (k === "Escape" || k === "Backspace" || k === "BrowserBack" || k === "GoBack") ? "back"
    : (k === " " || k === "Spacebar") ? "button"
    : (k === "MediaPlayPause") ? "pause" : null;
  if (a) { e.preventDefault(); act(a); }
});
document.addEventListener("mousemove", () => {}, { passive: true });

// USB-s arcade gomb / játékvezérlő: bármelyik gomb a „nagy gomb”, a d-pad navigál
const gpPrev = {};
function pollGamepads() {
  const pads = navigator.getGamepads ? navigator.getGamepads() : [];
  for (const gp of pads) {
    if (!gp) continue;
    gp.buttons.forEach((b, i) => {
      const key = gp.index + ":" + i;
      if (b.pressed && !gpPrev[key]) act(i === 12 || i === 14 ? "prev" : i === 13 || i === 15 ? "next" : "button");
      gpPrev[key] = b.pressed;
    });
  }
  requestAnimationFrame(pollGamepads);
}

// telefonos távirányító és frissítések
function remote(action, value) {
  switch (action) {
    case "select": { const t = focusables()[value | 0]; if (t) t.click(); break; }
    case "home": show("home"); break;
    case "back": act("back"); break;
    case "pause": if (S.screen === "play") setPause(true); break;
    case "resume": if (S.screen === "play") setPause(false); break;
    case "stop": if (S.screen === "play" || S.screen === "prep") show("home"); break;
    case "button": act("button"); break;
    case "start": if (S.screen === "prep") show("play"); break;
    case "wake": if (S.screen === "sleep") show("home"); break;
  }
}
function connect() {
  const es = new EventSource("/api/events");
  es.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.type === "reload") { if (S.screen === "home" || S.screen === "sleep") location.reload(); else S.pendingReload = true; }
    else if (m.type === "catalog") loadCatalog();
    else if (m.type === "command") remote(m.action, m.value);
  };
}

loadCatalog().then(() => { show("home"); connect(); requestAnimationFrame(pollGamepads); });
setInterval(() => { if (S.screen === "home" || S.screen === "sleep") loadCatalog(); }, 5 * 60 * 1000);
