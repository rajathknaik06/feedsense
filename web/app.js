// FeedSense offline-first web app. All analysis runs on the phone (engine.js); results are saved to IndexedDB and synced when online.
import { FeedEngine } from "./engine.js";

const LANGS = { en: "English", hi: "हिन्दी", kn: "ಕನ್ನಡ", ta: "தமிழ்", te: "తెలుగు" };
const TTS = { en: "en-IN", hi: "hi-IN", kn: "kn-IN", ta: "ta-IN", te: "te-IN" };
const DRY_FEEDS = ["paddy_straw", "wheat_bran", "cottonseed_cake", "mustard_cake", "cattle_feed", "maize_grain"];
const NUT_ROWS = [["moisture", "nut.moisture", "ui.pct_fed", 1], ["cp", "nut.cp", "ui.pct_dm", 1], ["ndf", "nut.ndf", "ui.pct_dm", 0], ["adf", "nut.adf", "ui.pct_dm", 0],
  ["ash", "nut.ash", "ui.pct_dm", 1], ["ee", "nut.ee", "ui.pct_dm", 1], ["me", "nut.me", "ui.mj", 1], ["dry_matter", "nut.dm", "ui.pct_fed", 1]];

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (id) => { const v = $(id).value; return v === "" || isNaN(+v) ? null : +v; };

export const state = { lang: "en", engine: null, catalogs: {}, demos: [], spectrum: null, vision: { test: null, silage: null, storage: null }, last: null, db: null, settings: {} };
export const t = (k, params) => {
  const s = (state.catalogs[state.lang] || {})[k] ?? (state.catalogs.en || {})[k] ?? k;
  return params ? s.replace(/\{(\w+)\}/g, (_, p) => params[p]) : s;
};

// ------------------------------------------------------------------ IndexedDB (tiny promise wrapper)
function openDb() {
  return new Promise((res, rej) => {
    const rq = indexedDB.open("feedsense", 1);
    rq.onupgradeneeded = () => rq.result.createObjectStore("tests", { keyPath: "id" });
    rq.onsuccess = () => res(rq.result);
    rq.onerror = () => rej(rq.error);
  });
}
const tx = (mode) => state.db.transaction("tests", mode).objectStore("tests");
const idb = (rq) => new Promise((res, rej) => { rq.onsuccess = () => res(rq.result); rq.onerror = () => rej(rq.error); });
const dbAll = () => idb(tx("readonly").getAll()).then((a) => a.sort((x, y) => y.created - x.created));
const dbPut = (rec) => idb(tx("readwrite").put(rec));
const dbDel = (id) => idb(tx("readwrite").delete(id));
const uuid = () => (globalThis.crypto && crypto.randomUUID ? crypto.randomUUID() : "t" + Date.now().toString(36) + Math.random().toString(36).slice(2, 10));

// ------------------------------------------------------------------ data loading
async function getJson(url) { const r = await fetch(url); if (!r.ok) throw new Error(url + " " + r.status); return r.json(); }
async function loadEngine() {
  const [models, rules, targets, silage] = await Promise.all(["models", "advisory_rules", "feed_targets", "silage_rules"].map((n) => getJson(`/data/${n}.json`)));
  const cats = await Promise.all(Object.keys(LANGS).map((l) => getJson(`/data/i18n_${l}.json`)));
  Object.keys(LANGS).forEach((l, i) => (state.catalogs[l] = cats[i]));
  state.engine = new FeedEngine({ models, rules, targets, silage, catalogs: state.catalogs });
}

// ------------------------------------------------------------------ translation of the static page
export function applyLang() {
  document.documentElement.lang = state.lang;
  document.querySelectorAll("[data-i18n]").forEach((el) => (el.textContent = t(el.dataset.i18n)));
  const opts = (sel, keys, prefix) => { const cur = sel.value; sel.innerHTML = keys.map((k) => `<option value="${k}">${esc(t(prefix + k))}</option>`).join(""); if (cur) sel.value = cur; };
  const feeds = state.engine.m.feed_types;
  opts($("t-feed"), feeds, "feed."); opts($("g-feed"), DRY_FEEDS, "feed."); opts($("s-type"), ["maize_silage", "grass_silage"], "feed.");
  const demo = $("t-demo"), cur = demo.value;
  demo.innerHTML = `<option value="">-</option>` + state.demos.map((d, i) => `<option value="${i}">${esc(t("demo." + d.id))}</option>`).join("");
  demo.value = cur;
  $("c-model").textContent = state.engine.m.version;
  $("net").textContent = navigator.onLine ? t("ui.online") : t("ui.offline");
  $("net").className = "badge" + (navigator.onLine ? "" : " off");
  if (state.last) renderResult(state.last.payload);
  renderHistory();
}

// ------------------------------------------------------------------ input helpers
export function parseSpectrumText(text, n = 128) {
  const vals = [];
  for (const line of text.split(/\r?\n/)) {
    const parts = line.trim().split(/[,;\t ]+/).filter((p) => p !== "");
    const nums = parts.map(Number).filter((v) => Number.isFinite(v));
    if (!nums.length || nums.length !== parts.length) continue;           // header / text lines are skipped
    if (nums.length === 1) vals.push(nums[0]);
    else if (nums.length === n) vals.push(...nums);                       // one row holding the whole spectrum
    else vals.push(nums[nums.length - 1]);                                // "wavelength, value" pairs
  }
  return vals.length === n ? vals : null;
}
function drawChart(spec) {
  const c = $("t-chart"); c.hidden = !spec;
  const ctx = c.getContext && c.getContext("2d"); if (!spec || !ctx) return;
  const mn = Math.min(...spec), mx = Math.max(...spec), W = c.width, H = c.height;
  ctx.clearRect(0, 0, W, H); ctx.strokeStyle = "#1b6b3a"; ctx.lineWidth = 2; ctx.beginPath();
  spec.forEach((v, i) => { const x = (i / (spec.length - 1)) * W, y = H - 6 - ((v - mn) / (mx - mn || 1)) * (H - 12); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
  ctx.stroke();
}
function setSpectrum(spec, label) {
  state.spectrum = spec; drawChart(spec);
  $("t-loaded").hidden = !spec; $("t-loaded").textContent = spec ? `${t("ui.spectrum_ready")}${label ? ": " + label : ""}` : "";
}
async function readPhoto(file) {
  const bmp = await createImageBitmap(file);
  const cv = document.createElement("canvas"); cv.width = 64; cv.height = 64;
  const ctx = cv.getContext("2d"); if (!ctx) throw new Error("no canvas");
  ctx.drawImage(bmp, 0, 0, 64, 64);
  const f = state.engine.visionFeatures(ctx.getImageData(0, 0, 64, 64).data);
  return state.engine.visionPredict(f);
}
async function onPhoto(inputId, outId, slot) {
  const file = $(inputId).files[0]; if (!file) return;
  try {
    const v = await readPhoto(file);
    state.vision[slot] = { class: v.class, mould_pct: v.mould_pct };
    $(outId).hidden = false;
    $(outId).textContent = `${t("ui.photo_loaded")}: ${t("ui.vision_" + v.class)} (${t("ui.mould_pct")} ${v.mould_pct.toFixed(1)}%)`;
  } catch (e) { $(outId).hidden = false; $(outId).textContent = String(e.message || e); }
}

// ------------------------------------------------------------------ run an analysis
export function buildPayload(kind) {
  if (kind === "test") {
    const p = { feed_type: $("t-feed").value, spectrum: state.spectrum, lang: state.lang };
    if ($("t-refl").checked) p.spectrum_type = "reflectance";
    const sed = num("t-sed"); if (sed != null) p.sediment_pct = sed;
    if ($("t-urea").value !== "") p.urea_strip = $("t-urea").value === "true";
    if ($("t-strip").value !== "") p.strip = { result: $("t-strip").value };
    if (state.vision.test) p.vision = state.vision.test;
    return p;
  }
  if (kind === "silage") {
    const type = $("s-type").value;
    const s = { type, ph: num("s-ph"), dm: num("s-dm"), temp_rise_c: num("s-rise"), butyric: $("s-butyric").checked, ammonia: $("s-ammonia").checked, yeast: $("s-yeast").checked, slimy: $("s-slimy").checked, mould: $("s-mould").checked };
    const p = { feed_type: type, silage: s, lang: state.lang };
    if (state.vision.silage) p.vision = state.vision.silage;
    return p;
  }
  const p = { feed_type: $("g-feed").value, lang: state.lang, storage: { temp_c: num("g-temp"), humidity_pct: num("g-hum"), feed_moisture_pct: num("g-moist"), storage_days: num("g-days") } };
  if (state.vision.storage) p.vision = state.vision.storage;
  return p;
}
export function run(kind) {
  const p = buildPayload(kind);
  if (kind === "test" && !p.spectrum && p.sediment_pct == null && p.urea_strip == null && !p.vision && !p.strip) { showMsg(t("ui.no_spectrum")); return null; }
  state.last = { payload: p, kind };
  renderResult(p);
  return p;
}
function showMsg(msg) { const r = $("result"); r.hidden = false; r.innerHTML = `<div class="ok">${esc(msg)}</div>`; }

export function renderResult(payload) {
  const res = state.engine.analyzePayload({ ...payload, lang: state.lang });
  const f = res.facts, adv = res.advisories, r = $("result");
  const label = t("sev." + res.overall);
  let html = `<div class="overall ${res.overall}"><span>${esc(t("ui.overall"))}</span><span>${esc(label)}</span></div>`;
  if (res.analysis) {
    const a = res.analysis, n = a.nutrients;
    html += `<h3>${esc(t("ui.nutrients"))}</h3><table><tr><th></th><th>${esc(t("ui.value"))}</th><th>${esc(t("ui.expected"))}</th></tr>`;
    const exp = { moisture: f.moist_max != null ? `${f.moist_min}-${f.moist_max}` : "", cp: f.cp_min != null ? `\u2265 ${f.cp_min}` : "", ndf: f.ndf_max != null ? `\u2264 ${f.ndf_max}` : "",
      ash: f.ash_max != null ? `\u2264 ${f.ash_max}` : "", me: f.me_min != null ? `\u2265 ${f.me_min}` : "" };
    for (const [k, lk, uk, dec] of NUT_ROWS) html += `<tr><td>${esc(t(lk))}<br><small>${esc(t(uk))}</small></td><td class="num ${a.reliable ? "" : "bad"}">${n[k].toFixed(dec)}</td><td>${esc(exp[k] || "")}</td></tr>`;
    html += `</table>`;
    if (!a.reliable) html += `<div class="ok bad">${esc(t("ui.reliable_no"))}</div>`;
    const lvl = a.adulteration.level;
    html += `<h3>${esc(t("ui.adulteration"))}</h3><div class="ok ${lvl !== "none" ? "bad" : ""}">${esc(t("ui.adult_" + lvl))}</div>`;
  }
  if (res.silage) html += `<h3>${esc(t("ui.silage_grade"))}</h3><div class="ok">${esc(t("ui.grade_" + res.silage.grade))} - ${res.silage.score}/100</div>`;
  if (res.storage) html += `<h3>${esc(t("ui.risk"))}</h3><div class="ok">${esc(t("ui.risk_" + res.storage.level))}</div>`;
  html += `<h3>${esc(t("ui.advice"))}</h3><ul class="advice">`;
  for (const a of adv) {
    html += `<li class="${a.severity}"><b class="sev">${esc(a.severity_label)}</b>${esc(a.text)}`;
    for (const s of a.supplements || []) html += `<div class="supp">\u2022 ${esc(s.text)}</div>`;
    html += `</li>`;
  }
  html += `</ul><p class="hint">${esc(t("ui.screening"))}</p>`;
  html += `<button class="big" id="r-save">${esc(t("ui.save"))}</button><button class="big secondary" id="r-read">${esc(t("ui.read_aloud"))}</button><div id="r-msg" class="hint"></div>`;
  r.innerHTML = html; r.hidden = false;
  $("r-save").onclick = saveCurrent;
  $("r-read").onclick = () => readAloud(adv);
  return res;
}

function readAloud(adv) {
  const ss = globalThis.speechSynthesis; if (!ss) return;
  if (ss.speaking) { ss.cancel(); return; }
  const u = new SpeechSynthesisUtterance(adv.filter((a) => a.id !== "disclaimer").map((a) => a.text).join(" "));
  u.lang = TTS[state.lang]; u.rate = 0.9; ss.speak(u);
}

// ------------------------------------------------------------------ history + sync
export async function saveCurrent() {
  if (!state.last) return;
  const res = state.engine.analyzePayload({ ...state.last.payload, lang: state.lang });
  const rec = { id: uuid(), created: Date.now(), payload: { ...state.last.payload, lang: state.lang }, overall: res.overall, synced: 0 };
  await dbPut(rec);
  $("r-msg").textContent = t("ui.saved");
  await renderHistory();
  if (navigator.onLine) syncAll();
  return rec;
}
export async function renderHistory() {
  if (!state.db) return;
  const rows = await dbAll();
  $("h-list").innerHTML = rows.length ? rows.map((r) => `<li class="${r.overall}"><div><b>${esc(t("feed." + r.payload.feed_type))}</b><br><small>${new Date(r.created).toLocaleString()} \u00b7 ${esc(t("sev." + r.overall))} \u00b7 ${esc(r.synced ? t("ui.synced") : t("ui.pending"))}</small></div>
    <span><button class="sm" data-view="${r.id}">${esc(t("ui.view"))}</button> <button class="sm" data-del="${r.id}" aria-label="${esc(t("ui.delete"))}">\u2715</button></span></li>`).join("")
    : `<li>${esc(t("ui.history_empty"))}</li>`;
  $("h-list").querySelectorAll("[data-view]").forEach((b) => (b.onclick = async () => { const r = rows.find((x) => x.id === b.dataset.view); state.last = { payload: r.payload, kind: "history" }; renderResult(r.payload); window.scrollTo && window.scrollTo(0, document.body.scrollHeight); }));
  $("h-list").querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => { await dbDel(b.dataset.del); renderHistory(); }));
}
export async function syncAll() {
  const rows = (await dbAll()).filter((r) => !r.synced); if (!rows.length) return 0;
  const s = state.settings, headers = { "Content-Type": "application/json" }; if (s.key) headers["X-API-Key"] = s.key;
  let n = 0;
  for (const r of rows.reverse()) {
    try {
      const resp = await fetch("/api/tests", { method: "POST", headers, body: JSON.stringify({ offline_id: r.id, farm: s.farm || "", village: s.village || "", district: s.district || "", created: r.created / 1000, request: r.payload }) });
      if (resp.ok) { r.synced = 1; await dbPut(r); n++; } else throw new Error("http " + resp.status);
    } catch (e) { $("h-msg").textContent = t("ui.sync_failed"); break; }
  }
  if (n) $("h-msg").textContent = t("ui.synced_n", { n });
  await renderHistory();
  return n;
}

// ------------------------------------------------------------------ wiring
function loadSettings() {
  try { state.settings = JSON.parse(localStorage.getItem("fs_settings") || "{}"); } catch { state.settings = {}; }
  $("c-farm").value = state.settings.farm || ""; $("c-village").value = state.settings.village || ""; $("c-district").value = state.settings.district || ""; $("c-key").value = state.settings.key || "";
}
export function showTab(name) {
  document.querySelectorAll(".tab").forEach((s) => (s.hidden = s.id !== "tab-" + name));
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  if (name === "history") renderHistory();
}
export async function init() {
  await loadEngine();
  state.demos = await getJson("/demo_samples.json").catch(() => []);
  state.lang = (localStorage.getItem("fs_lang") || (navigator.language || "en").slice(0, 2)); if (!LANGS[state.lang]) state.lang = "en";
  $("lang").innerHTML = Object.entries(LANGS).map(([k, v]) => `<option value="${k}">${v}</option>`).join(""); $("lang").value = state.lang;
  try { state.db = await openDb(); } catch (e) { state.db = null; }
  loadSettings(); applyLang();
  $("lang").onchange = () => { state.lang = $("lang").value; localStorage.setItem("fs_lang", state.lang); applyLang(); };
  document.querySelectorAll(".tabs button").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));
  $("t-demo").onchange = () => { if ($("t-demo").value === "") return setSpectrum(null); const d = state.demos[+$("t-demo").value]; if (!d) return setSpectrum(null); $("t-feed").value = d.feed_type; setSpectrum(d.spectrum, t("demo." + d.id)); };
  $("t-file").onchange = async () => {
    const f = $("t-file").files[0]; if (!f) return;
    const v = parseSpectrumText(await f.text());
    if (!v) { setSpectrum(null); showMsg(t("ui.csv_error")); } else setSpectrum(v, f.name);
  };
  $("t-photo").onchange = () => onPhoto("t-photo", "t-vis", "test");
  $("t-strip-photo").onchange = async () => {                      // strip reading runs on the server (needs internet); the manual selector works offline
    const f = $("t-strip-photo").files[0]; if (!f) return;
    if (!navigator.onLine) return showMsg(t("ui.needs_internet"));
    try {
      const fd = new FormData(); fd.append("file", f);
      const r = await fetch("/api/analyze/strip", { method: "POST", body: fd });
      if (!r.ok) throw new Error("http " + r.status);
      $("t-strip").value = (await r.json()).result;
    } catch (e) { showMsg(t("ui.sync_failed")); }
  };
  $("s-photo").onchange = () => onPhoto("s-photo", "s-vis", "silage");
  $("g-photo").onchange = () => onPhoto("g-photo", "g-vis", "storage");
  $("t-go").onclick = () => run("test"); $("s-go").onclick = () => run("silage"); $("g-go").onclick = () => run("storage");
  $("h-sync").onclick = () => syncAll();
  $("c-save").onclick = () => { state.settings = { farm: $("c-farm").value.trim(), village: $("c-village").value.trim(), district: $("c-district").value.trim(), key: $("c-key").value }; localStorage.setItem("fs_settings", JSON.stringify(state.settings)); showTab("test"); };
  window.addEventListener("online", () => { applyLang(); syncAll(); }); window.addEventListener("offline", applyLang);
  if ("serviceWorker" in navigator && location.protocol.startsWith("http") && !globalThis.__FS_NO_SW) navigator.serviceWorker.register("/sw.js").catch(() => {});
  return state;
}
if (typeof document !== "undefined" && !globalThis.__FS_NO_AUTOINIT) init().catch((e) => { document.body.insertAdjacentHTML("afterbegin", `<div class="ok bad">Could not start: ${esc(e.message)}</div>`); });
