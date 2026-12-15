// Mesegép – kezelőoldal
// Licenc: GPLv3
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SCREENS = { home: "Ki néz most?", choice: "Szív vagy ész?", pick: "Ajánlott mesék", prep: "Felkészítés",
  play: "Mese megy", close: "A gyerek zárja le", bye: "Elköszönés", sleep: "Pihen (sötét)", baby: "18 hónap alatt", msg: "Üzenet" };
const BAND_LABEL = { "18h-2": "1½–2", "2-3": "2–3", "3-4": "3–4", "4-5": "4–5" };

async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  if (!r.ok && r.status !== 404) throw new Error(r.status);
  return r.json();
}
// rövid visszajelzés a képernyő alján (zöld: sikerült, piros: hiba)
function toast(text, kind = "ok") {
  let t = document.getElementById("toast");
  if (!t) { t = document.createElement("div"); t.id = "toast"; t.setAttribute("role", "status"); document.body.append(t); }
  t.textContent = text; t.className = "show " + kind;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => { t.className = kind; }, kind === "bad" ? 6000 : 3000);
}
const hhmm = () => new Date().toLocaleTimeString("hu-HU", { hour: "2-digit", minute: "2-digit" });
const fmtDur = (s) => (s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}` : "–");
const fmtT = (s) => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${x}` : `${m}:${x}`; };
const fmtGB = (b) => (b / 1e9).toFixed(0) + " GB";
const fmtUp = (s) => (s > 86400 ? `${Math.floor(s / 86400)} nap ` : "") + `${Math.floor((s % 86400) / 3600)} óra ${Math.floor((s % 3600) / 60)} perc`;

// ------------------------------------------------------------ állapot és tévékép
async function refreshStatus() {
  try {
    const s = await api("/api/admin/status");
    if (!refreshStatus.build) refreshStatus.build = s.build;
    else if (s.build !== refreshStatus.build) {      // frissült a gép: a régi oldal helyett az újat töltjük be
      if (!kidsDirty) return location.reload();
      $("#kid-msg").className = "warn";
      $("#kid-msg").textContent = "A gép frissült. Mentsd el a változásokat, utána frissítsd az oldalt.";
    }
    $("#st-screen").textContent = SCREENS[s.kiosk.screen] || "nem válaszol";
    const i = s.kiosk.info || {};
    $("#st-info").textContent = [i.child && `Gyerek: ${i.child}`, i.story && `Mese: ${i.story}`,
      i.pos != null && i.dur ? `${fmtDur(i.pos)} / ${fmtDur(i.dur)}` : ""].filter(Boolean).join(" · ");
    $("#st-vol").textContent = s.audio.volume != null ? s.audio.volume + "%" : "–";
    const L = s.library;
    $("#lib-sum").textContent = `${L.total} mese a tárban, ${L.ready} lejátszásra kész` +
      (L.new || L.working ? `, ${L.new + L.working} feldolgozásra vár` : "") + (L.error ? `, ${L.error} hibás` : "") +
      (L.current ? ` — most: ${L.current} (${L.percent}%)` : "");
    $("#smb").textContent = `smb://${s.host}.local`;
    $("#net").innerHTML = s.network.filter((n) => n.type === "ethernet" || n.type === "wifi")
      .map((n) => `<div class="net"><span class="tag ${n.state === "connected" ? "kesz" : ""}">${n.type === "wifi" ? "Wi-Fi" : "Kábel"}</span>
        ${esc(n.state === "connected" ? "csatlakozva" : n.state)} ${n.conn ? "· " + esc(n.conn) : ""}</div>`).join("") || "<p class='muted'>Nincs adat.</p>";
    $("#sys").innerHTML = `<dt>Név</dt><dd>${esc(s.host)}.local</dd>
      <dt>IP-cím</dt><dd>${s.ips.map((x) => esc(x.ip) + " (" + esc(x.dev) + ")").join(", ") || "–"}</dd>
      <dt>Verzió</dt><dd>${esc(s.version)} · ${esc(s.build)}</dd>
      <dt>Bekapcsolva</dt><dd>${fmtUp(s.uptime)}</dd>
      <dt>Szabad hely</dt><dd>${fmtGB(s.disk.free)} / ${fmtGB(s.disk.total)}</dd>
      <dt>Hangkimenet</dt><dd>${esc(s.audio.sink || "–")}</dd>`;
  } catch (e) { $("#st-screen").textContent = "a gép nem válaszol"; }
}
function refreshShot() {
  if (document.hidden) return;
  const img = new Image();
  img.onload = () => { $("#shot").src = img.src; $("#shotwrap").classList.remove("empty"); };
  img.onerror = () => $("#shotwrap").classList.add("empty");
  img.src = "/api/admin/screenshot.jpg?t=" + Date.now();
}

const DONE = {
  "restart-kiosk": "A tévés felület újraindul, néhány másodperc.",
  update: "Frissítés elindítva. Ha van új változat, pár percen belül átveszi.",
  rescan: "A mesetár újraolvasása elindult.",
  "audio-fix": "A hang a tévére állítva.",
};
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-post],button[data-vol]");
  if (!b) return;
  b.disabled = true;
  try {
    if (b.dataset.vol) await api("/api/admin/volume", { step: b.dataset.vol });
    else {
      const r = await api(b.dataset.post, {});
      if (b.dataset.post.endsWith("rescan")) loadStories();
      if (r && r.ok === false) toast("Nem sikerült: " + (r.out || "ismeretlen hiba"), "bad");
      else toast(DONE[b.dataset.post.split("/").pop()] || "Kész.");
    }
  } catch (err) { toast("Nem sikerült (" + err.message + "). Próbáld újra.", "bad"); }
  b.disabled = false;
  refreshStatus();
  setTimeout(refreshShot, 1500);
});
// ha épp mese megy, külön figyelmeztetünk
async function storyRunning() {
  try { const s = await api("/api/admin/status"); return ["prep", "play", "close", "bye"].includes(s.kiosk.screen); }
  catch { return false; }
}
async function power(kind) {
  const busy = (await storyRunning()) ? "FIGYELEM: épp mese megy a tévén, ez megszakítja!\n\n" : "";
  const q = kind === "reboot"
    ? "Biztosan újraindítod a gépet? Kb. egy perc, utána magától visszajön."
    : "Biztosan kikapcsolod a gépet?\n\nVisszakapcsolni csak a gépen lévő bekapcsológombbal lehet.";
  if (!confirm(busy + q)) return;
  try {
    const r = await api("/api/admin/" + kind, {});
    if (r && r.ok === false) return toast("Nem sikerült: " + (r.out || "ismeretlen hiba"), "bad");
    toast(kind === "reboot" ? "A gép újraindul, kb. egy perc." : "A gép leáll. Bekapcsolni a gépen lévő gombbal lehet.");
  } catch { toast(kind === "reboot" ? "A gép újraindul, kb. egy perc." : "A gép leáll."); }
}
$("#reboot").onclick = () => power("reboot");
$("#poweroff").onclick = () => power("poweroff");

// ------------------------------------------------------------ gyerekek
let kids = [];
// egyszerű színskála: a tévén fehér betűvel is jól olvasható színek
const PALETTE = [["#c62d3f", "piros"], ["#e07a1f", "narancs"], ["#c9a100", "mustár"], ["#3b9655", "zöld"],
  ["#1f9a9a", "türkiz"], ["#3f73c4", "kék"], ["#7d4bb8", "lila"], ["#c8407e", "rózsaszín"]];
const swatches = (i, cur) => `<span class="swatch-pick">
    <button type="button" class="swatch cur" style="background:${esc(cur)}" data-open="${i}" title="Szín választása" aria-label="Szín választása"></button>
    <span class="palette" hidden>${PALETTE.map(([c, n]) =>
      `<button type="button" class="swatch${c === cur ? " on" : ""}" style="background:${c}" data-color="${c}" title="${n}" aria-label="${n}"></button>`).join("")}</span>
  </span>`;
function renderKids() {
  $("#kids").innerHTML = kids.map((k, i) => `<div class="kid" data-i="${i}">
    <input type="text" value="${esc(k.name)}" placeholder="Név" data-f="name">
    <label class="muted small">Született: <input type="month" value="${esc(k.birth)}" data-f="birth"></label>
    ${swatches(i, k.color || "#c62d3f")}
    <button class="ghost" data-del="${i}">Törlés</button></div>`).join("") || "<p class='muted'>Még nincs gyerek beállítva — a tévén addig egy „Próba” profil látszik.</p>";
}
// van-e mentetlen változás: a Mentés gomb kiemelve, alatta figyelmeztetés
let kidsDirty = false;
function setKidsDirty(d) {
  kidsDirty = d;
  $("#kid-save").classList.toggle("pulse", d);
  if (d) { $("#kid-msg").className = "warn"; $("#kid-msg").textContent = "Nem mentett változás — nyomd meg a Mentés gombot."; }
}
$("#kids").addEventListener("input", (e) => {
  const row = e.target.closest(".kid");
  if (row && e.target.dataset.f) { kids[+row.dataset.i][e.target.dataset.f] = e.target.value; setKidsDirty(true); }
});
$("#kids").addEventListener("click", (e) => {
  const t = e.target;
  if (t.dataset.del != null) { kids.splice(+t.dataset.del, 1); renderKids(); setKidsDirty(true); return; }
  if (t.dataset.open != null) {   // 1. kattintás: a skála kinyílik (a többi bezárul)
    const pal = t.nextElementSibling, wasOpen = !pal.hidden;
    document.querySelectorAll("#kids .palette").forEach((p) => (p.hidden = true));
    pal.hidden = wasOpen; return;
  }
  if (t.dataset.color) {          // 2. kattintás: kiválasztva, a skála bezárul
    const i = +t.closest(".kid").dataset.i;
    kids[i].color = t.dataset.color; renderKids(); setKidsDirty(true);
  }
});
document.addEventListener("click", (e) => {
  if (!e.target.closest(".swatch-pick")) document.querySelectorAll("#kids .palette").forEach((p) => (p.hidden = true));
});
$("#kid-add").onclick = () => { kids.push({ name: "", birth: "", color: PALETTE[(kids.length * 3) % PALETTE.length][0] }); renderKids(); setKidsDirty(true); };
$("#kid-save").onclick = async () => {
  const msg = $("#kid-msg"), btn = $("#kid-save");
  if (!kidsLoaded) { toast("A lista még nem töltődött be, várj egy pillanatot.", "bad"); return; }
  const bad = kids.filter((k) => !k.name.trim() || !/^\d{4}-\d{2}$/.test(k.birth));
  if (bad.length) { msg.className = "bad"; msg.textContent = "Nincs mentve: minden gyereknél add meg a nevet és a születési hónapot."; toast("Nincs mentve — hiányzó adat.", "bad"); return; }
  btn.disabled = true; btn.textContent = "Mentés…";
  try {
    const r = await api("/api/admin/children", { children: kids });
    kids = r.children || kids; renderKids(); setKidsDirty(false);
    const n = kids.length;
    msg.className = "ok";
    msg.textContent = `✓ Elmentve ${hhmm()}-kor: ${n ? n + " gyerek" : "nincs gyerek (a tévén a „Próba” profil látszik)"}. A tévén is frissült.`;
    toast("✓ Gyerekek elmentve.");
    btn.textContent = "✓ Elmentve"; btn.classList.add("done");
    setTimeout(() => { btn.textContent = "Mentés"; btn.classList.remove("done"); }, 2500);
  } catch (err) {
    msg.className = "bad"; msg.textContent = `Nem sikerült menteni (${err.message}). Ellenőrizd a kapcsolatot, és próbáld újra.`;
    toast("Nem sikerült menteni.", "bad"); btn.textContent = "Mentés";
  }
  btn.disabled = false;
};
window.addEventListener("beforeunload", (e) => { if (kidsDirty) { e.preventDefault(); e.returnValue = ""; } });
// betöltés: ha a gép épp újraindul (frissítés), NEM üres listát mutatunk, hanem újrapróbáljuk —
// különben egy mentés felülírná a gépen lévő gyerekeket
let kidsLoaded = false;
async function loadKids() {
  try {
    const r = await api("/api/admin/children");
    if (!Array.isArray(r.children)) throw new Error("hibás válasz");
    kids = r.children; kidsLoaded = true; renderKids();
    $("#kid-save").disabled = $("#kid-add").disabled = false;
    if (!kidsDirty) { $("#kid-msg").className = "ok"; $("#kid-msg").textContent = ""; }
  } catch (err) {
    kidsLoaded = false;
    $("#kid-save").disabled = $("#kid-add").disabled = true;
    $("#kids").innerHTML = "<p class='warn'>A gyerekek listája most nem tölthető be (a gép valószínűleg épp frissül vagy újraindul). Pár másodperc múlva újrapróbálom…</p>";
    setTimeout(loadKids, 3000);
  }
}

// ------------------------------------------------------------ mesetár
let stories = [];
const opt = (vals, cur) => vals.map(([v, l]) => `<option value="${v}" ${String(cur ?? "") === String(v) ? "selected" : ""}>${l}</option>`).join("");
const SCORE = [["", "–"], [0, "0"], [1, "1"], [2, "2"], [3, "3"]];
const STICKY = [["", "–"], ["alacsony", "alacsony"], ["közepes", "közepes"], ["magas", "magas"]];
const SCARY = [["", "–"], ["nincs", "nincs"], ["enyhe", "enyhe"], ["erős", "erős"]];
const STATUS = { kesz: "kész", uj: "vár", feldolgozas: "feldolgozás", hiba: "hiba" };

const LONG_SEC = 21.5 * 60;   // a legidősebb korsáv kerete (+ 1,5 perc)
function renderStories() {
  const q = $("#lib-filter").value.trim().toLowerCase();
  const onlyUnsorted = $("#lib-unsorted").checked;
  const rows = stories.filter((s) => (!q || (s.title + " " + s.series).toLowerCase().includes(q))
    && (!onlyUnsorted || !(s.bands || []).length || s.heart == null || s.mind == null));
  $("#lib tbody").innerHTML = rows.map((s) => `<tr data-id="${s.id}" class="${s.status === "hiba" ? "err" : ""}">
    <td class="title"><input value="${esc(s.title)}" data-f="title">
      <div class="sub">${esc(s.series)} ${esc(s.episode)} <span class="tag ${s.status}">${STATUS[s.status] || s.status}</span>
      ${s.status === "hiba" ? `<span title="${esc(s.error)}">⚠</span> <a href="#" data-retry>újra</a>` : ""}</div></td>
    <td>${fmtDur(s.duration)}${s.duration > LONG_SEC ? `<label class="longok" title="A korsáv időkereténél hosszabb mese. Csak akkor ajánlja fel a gép, ha engedélyezed.">
      <input type="checkbox" data-f="long_ok" ${s.long_ok ? "checked" : ""}> hosszú, engedélyezem</label>` : ""}</td>
    <td><div class="bands">${Object.keys(BAND_LABEL).map((b) => `<label><input type="checkbox" data-band="${b}" ${(s.bands || []).includes(b) ? "checked" : ""}>${BAND_LABEL[b]}</label>`).join("")}</div></td>
    <td><select data-f="heart">${opt(SCORE, s.heart)}</select></td>
    <td><select data-f="mind">${opt(SCORE, s.mind)}</select></td>
    <td><select data-f="sticky">${opt(STICKY, s.sticky)}</select></td>
    <td><select data-f="scary">${opt(SCARY, s.scary)}</select></td>
    <td><input type="checkbox" data-f="enabled" ${s.enabled !== false ? "checked" : ""}></td></tr>`).join("")
    || `<tr><td colspan="8" class="muted">Még nincs mese a tárban — húzz be néhányat a Mesek mappába.</td></tr>`;
}
async function saveStory(tr, patch) {
  try {
    const rec = await api("/api/admin/stories/" + tr.dataset.id, patch);
    const i = stories.findIndex((s) => s.id === rec.id);
    if (i >= 0) stories[i] = rec;
    tr.classList.add("saved");
    setTimeout(() => tr.classList.remove("saved"), 700);
    toast(`✓ Mentve: ${rec.title || "mese"}`);
  } catch (err) {
    toast("Nem sikerült menteni a mesét (" + err.message + "). Próbáld újra.", "bad");
  }
}
$("#lib").addEventListener("change", (e) => {
  const tr = e.target.closest("tr[data-id]");
  if (!tr) return;
  const el = e.target;
  if (el.dataset.band) {
    const bands = [...tr.querySelectorAll("[data-band]")].filter((x) => x.checked).map((x) => x.dataset.band);
    return saveStory(tr, { bands });
  }
  const f = el.dataset.f;
  if (!f) return;
  saveStory(tr, { [f]: el.type === "checkbox" ? el.checked : el.value });
});
$("#lib").addEventListener("click", (e) => {
  if (e.target.matches("[data-retry]")) { e.preventDefault(); saveStory(e.target.closest("tr"), { retry: true }).then(loadStories); }
});
$("#lib-filter").addEventListener("input", renderStories);
$("#lib-unsorted").addEventListener("change", renderStories);
async function loadStories() {
  try { stories = (await api("/api/admin/stories")).stories || []; renderStories(); }
  catch (err) { setTimeout(loadStories, 3000); }
}

// ------------------------------------------------------------ Wi-Fi
$("#wifi-scan").onclick = async (e) => {
  e.target.disabled = true;
  $("#wifi-list").innerHTML = "<p class='muted'>Keresés…</p>";
  const r = await api("/api/admin/wifi").catch(() => ({ networks: [] }));
  e.target.disabled = false;
  $("#wifi-list").innerHTML = r.networks.length ? r.networks.map((n) =>
    `<button data-ssid="${esc(n.ssid)}">${n.active ? "✓ " : ""}${esc(n.ssid)} <span class="muted small">· jel: ${n.signal}% ${n.security ? "· " + esc(n.security) : "· nyílt"}</span></button>`).join("")
    : "<p class='muted'>Nem találtam Wi-Fi hálózatot. Lehet, hogy a gépben nincs Wi-Fi kártya — ilyenkor egy USB-s Wi-Fi adapter segít.</p>";
};
$("#wifi-list").addEventListener("click", (e) => {
  const b = e.target.closest("[data-ssid]");
  if (!b) return;
  $("#wifi-ssid").textContent = b.dataset.ssid;
  $("#wifi-form").hidden = false;
  $("#wifi-pw").value = "";
  $("#wifi-pw").focus();
});
$("#wifi-form").onsubmit = async (e) => {
  e.preventDefault();
  $("#wifi-msg").className = "muted"; $("#wifi-msg").textContent = "Csatlakozás…";
  const r = await api("/api/admin/wifi", { ssid: $("#wifi-ssid").textContent, password: $("#wifi-pw").value });
  $("#wifi-msg").className = r.ok ? "ok" : "bad";
  $("#wifi-msg").textContent = r.ok ? "Sikerült, a gép most Wi-Fin is elérhető." : "Nem sikerült: " + r.out;
  $("#wifi-pw").value = "";
  refreshStatus();
};

// ------------------------------------------------------------ napló
async function loadLog() { $("#log").textContent = (await api("/api/admin/log")).lines.join("\n"); }
$("#log-refresh").onclick = loadLog;
document.querySelector("details").addEventListener("toggle", (e) => e.target.open && loadLog());

// ------------------------------------------------------------ indulás
refreshStatus(); refreshShot(); loadKids(); loadStories();
setInterval(refreshStatus, 4000);
setInterval(refreshShot, 3000);
setInterval(() => { if (!document.activeElement || !document.activeElement.closest("#lib")) loadStories(); }, 30000);

// a Mac-es linkek ugyanarra a címre mutassanak, amin a kezelőoldalt megnyitották (mesegep.local vagy IP)
(() => {
  const h = location.hostname.includes(":") ? `[${location.hostname}]` : location.hostname;
  $("#lnk-vnc").href = `vnc://${h}`;
  $("#lnk-smb").href = `smb://${h}/Mesek`;
})();

// ------------------------------------------------------------ Nyers anyagok (csak vizsgálat)
const LANGS = { hun: "magyar", hu: "magyar", eng: "angol", en: "angol", ger: "német", deu: "német", de: "német",
  fre: "francia", fra: "francia", spa: "spanyol", ita: "olasz", pol: "lengyel", cze: "cseh", ces: "cseh",
  slo: "szlovák", slk: "szlovák", rus: "orosz", rum: "román", ron: "román", jpn: "japán" };
const langName = (l) => LANGS[l] || (l && l !== "und" ? l : "ismeretlen");
const isHu = (t) => ["hun", "hu"].includes(t.lang) || /magyar|hungar/i.test(t.title || "");
const fmtSize = (b) => b > 1e9 ? (b / 1e9).toFixed(1).replace(".", ",") + " GB" : Math.round(b / 1e6) + " MB";
const IMP = { sorban: "sorban áll", folyamatban: "átvétel folyamatban…", kesz: "átvéve", hiba: "hiba" };
const LONG_RAW = 26 * 60;
const groupOf = (p) => { const parts = p.split("/"); if (parts[0] === "NAS") parts.shift(); return parts.length > 1 ? parts[0] : "(egyéb)"; };
function rawRow(r) {
  const i = r.info, file = r.path.split("/").pop();
  if (r.status === "vizsgalat") return `<tr><td>${esc(file)}</td><td colspan="5" class="muted">vizsgálat folyamatban…</td></tr>`;
  if (r.status === "hiba" || !i) return `<tr><td>${esc(file)}</td><td colspan="5" class="bad">Nem olvasható: ${esc(r.error || "ismeretlen hiba")}</td></tr>`;
  const hu = i.audio.some(isHu);
  const audio = i.audio.map((a) => `<span class="tag ${isHu(a) ? "kesz" : ""}">${esc(langName(a.lang))}</span>`).join(" ")
    + (i.audio.length && !hu ? ` <span class="warn small">nincs jelölt magyar sáv</span>` : "") || "<span class='bad'>nincs hang</span>";
  const ch = i.chapters.length
    ? `<details><summary>${i.chapters.length} fejezet</summary><ol class="chaps">${i.chapters.map((c) =>
        `<li>${fmtT(c.start)}–${fmtT(c.end)} ${esc(c.title)}</li>`).join("")}</ol></details>` : "<span class='muted'>–</span>";
  const im = r.import;
  let state;
  if (im) state = `<span class="tag ${im.state === "kesz" ? "kesz" : im.state === "hiba" ? "hiba" : ""}">${IMP[im.state]}</span>
      <div class="small muted">${esc(im.state === "kesz" ? im.target : im.name)}</div>${im.error ? `<div class="small bad">${esc(im.error)}</div>` : ""}`;
  else if (i.duration > LONG_RAW) state = `<span class="tag">darabolásra vár</span>`;
  else state = `<span class="muted small">átvehető</span>`;
  const extra = [i.nfo && i.nfo.title ? "nfo: " + i.nfo.title : "", (i.side || []).length ? (i.side || []).join(", ") : ""].filter(Boolean).join(" · ");
  return `<tr><td>${esc(file)}<div class="muted small">${fmtSize(r.size)}${extra ? " · " + esc(extra) : ""}</div></td>
    <td>${fmtT(i.duration)}</td><td>${audio}</td><td>${ch}</td><td>${state}</td></tr>`;
}
const openGroups = new Set();
const seriesInput = {};
async function loadRaw() {
  let r;
  try { r = await api("/api/admin/raw"); } catch { return; }
  const groups = {};
  r.files.forEach((f) => (groups[groupOf(f.path)] ||= []).push(f));
  const box = $("#raw-groups");
  document.querySelectorAll("#raw-groups input[data-series]").forEach((x) => (seriesInput[x.dataset.series] = x.value));
  box.innerHTML = Object.keys(groups).sort((a, b) => a.localeCompare(b, "hu")).map((g) => {
    const fs = groups[g], ok = fs.filter((f) => f.status === "kesz");
    const st = (k) => fs.filter((f) => (f.import || {}).state === k).length;
    const ready = ok.filter((f) => !f.import && f.info.duration <= LONG_RAW).length;
    const long = ok.filter((f) => !f.import && f.info.duration > LONG_RAW).length;
    const hours = ok.reduce((a, f) => a + f.info.duration, 0);
    const prev = (fs.find((f) => f.import) || {}).import;
    const name = seriesInput[g] ?? (prev ? prev.series : g);
    const counts = [`${fs.length} fájl`, fmtT(hours), ready ? `<b>${ready} átvehető</b>` : "", long ? `${long} darabolásra vár` : "",
      st("sorban") ? `${st("sorban")} sorban` : "", st("folyamatban") ? "átvétel folyamatban…" : "", st("kesz") ? `${st("kesz")} átvéve` : "",
      st("hiba") ? `<span class="bad">${st("hiba")} hiba</span>` : "", fs.length - ok.length ? `${fs.length - ok.length} vizsgálat alatt` : ""]
      .filter(Boolean).join(" · ");
    return `<details class="rawgroup" data-g="${esc(g)}" ${openGroups.has(g) ? "open" : ""}>
      <summary><b>${esc(g)}</b> <span class="small">${counts}</span></summary>
      <div class="rawact">
        <label>Sorozat neve a Kész mappában <input data-series="${esc(g)}" value="${esc(name)}"></label>
        <button data-import="${esc(g)}" ${ready ? "" : "disabled"}>Átvétel (${ready} rész)</button>
        ${st("sorban") ? `<button class="ghost" data-cancel="${esc(g)}">Sor visszavonása</button>` : ""}
      </div>
      <div class="tablewrap"><table class="rawt"><thead><tr><th>Fájl</th><th>Hossz</th><th>Hang</th><th>Fejezetek</th><th>Állapot</th></tr></thead>
      <tbody>${fs.map(rawRow).join("")}</tbody></table></div></details>`;
  }).join("") || `<p class="muted">Nincs nyersanyag. Tedd a fájlokat a Mesek/Nyers mappába, vagy add meg a NAS-forrást.</p>`;
  const n = r.files.length, ok = r.files.filter((x) => x.status === "kesz");
  $("#raw-sum").textContent = n ? `${n} fájl, összesen ${fmtT(ok.reduce((a, x) => a + (x.info.duration || 0), 0))}` +
    ` · magyar hanggal: ${ok.filter((x) => x.info.audio.some(isHu)).length}` +
    ` · átvéve: ${r.files.filter((x) => (x.import || {}).state === "kesz").length}` +
    (r.files.some((x) => x.status === "vizsgalat") ? " · vizsgálat folyamatban…" : "") : "";
}
$("#raw-groups").addEventListener("toggle", (e) => {
  const d = e.target.closest("details.rawgroup");
  if (d && e.target === d) d.open ? openGroups.add(d.dataset.g) : openGroups.delete(d.dataset.g);
}, true);
$("#raw-groups").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-import],[data-cancel]");
  if (!b) return;
  const g = b.dataset.import || b.dataset.cancel;
  const series = document.querySelector(`#raw-groups input[data-series="${CSS.escape(g)}"]`).value.trim();
  if (b.dataset.import && !series) return toast("Add meg a sorozat nevét.", "bad");
  b.disabled = true;
  try {
    const r = await api("/api/admin/raw/import", b.dataset.cancel ? { group: g, cancel: true } : { group: g, series });
    toast(b.dataset.cancel ? `Visszavonva: ${r.count} fájl.` : `✓ ${r.count} rész sorba állítva. A gép sorban átveszi őket.`);
    delete seriesInput[g];
    loadRaw();
  } catch (err) { toast("Nem sikerült: " + err.message, "bad"); b.disabled = false; }
});
loadRaw(); setInterval(loadRaw, 15000);

// ------------------------------------------------------------ NAS-forrás
let nasPoll = null;
async function loadNas() {
  let n;
  try { n = await api("/api/admin/nas"); } catch { return; }
  const st = $("#nas-state"), msg = $("#nas-msg");
  if (n.pending) { st.className = "tag"; st.textContent = "csatlakozás…"; msg.textContent = "A gép most csatlakozik a NAS-hoz."; }
  else if (n.mounted) { st.className = "tag kesz"; st.textContent = "csatlakozva"; msg.className = "small ok";
    msg.textContent = `//${n.host}/${n.path} · felhasználó: ${n.user} · csak olvasás`; }
  else if (n.state === "hiba") { st.className = "tag hiba"; st.textContent = "hiba"; msg.className = "small bad"; msg.textContent = n.message; }
  else if (n.configured) { st.className = "tag"; st.textContent = "nincs csatlakozva"; msg.className = "small warn";
    msg.textContent = (n.message || "A NAS most nem érhető el.") + " A gép pár percenként újrapróbálja."; }
  else { st.className = "tag"; st.textContent = "nincs beállítva"; msg.className = "small muted";
    msg.textContent = "Add meg a NAS adatait, és a gép közvetlenül onnan olvassa a meséket."; }
  if (n.configured && document.activeElement?.closest("#nas-form") == null) {
    $("#nas-host").value = n.host; $("#nas-path").value = n.path; $("#nas-user").value = n.user;
  }
  $("#nas-off").hidden = !n.configured;
  if (!n.pending && nasPoll) { clearInterval(nasPoll); nasPoll = null; loadRaw(); }
}
$("#nas-form").onsubmit = async (e) => {
  e.preventDefault();
  if (!$("#nas-pass").value) return toast("Add meg a NAS-felhasználó jelszavát.", "bad");
  const body = { host: $("#nas-host").value.trim(), path: $("#nas-path").value.trim(),
    user: $("#nas-user").value.trim(), password: $("#nas-pass").value };
  $("#nas-pass").value = "";
  try {
    const r = await api("/api/admin/nas", body);
    if (r.ok === false) return toast("Nem sikerült elindítani: " + (r.out || ""), "bad");
    toast("Csatlakozás indítva…");
    clearInterval(nasPoll); nasPoll = setInterval(loadNas, 2000); loadNas();
  } catch (err) { toast("Nem sikerült: " + err.message, "bad"); }
};
$("#nas-off").onclick = async () => {
  if (!confirm("Leválasztod a NAS-forrást? A NAS-on semmi nem változik, csak a gép nem olvassa tovább.")) return;
  try { await api("/api/admin/nas", { action: "off" }); toast("Leválasztás…"); clearInterval(nasPoll); nasPoll = setInterval(loadNas, 2000); }
  catch (err) { toast("Nem sikerült: " + err.message, "bad"); }
};
loadNas(); setInterval(loadNas, 15000);
