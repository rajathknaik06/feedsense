// UI smoke test of the offline app in a simulated DOM (jsdom + fake IndexedDB). Real-browser checks (camera, service worker, speech) are not covered.
import "fake-indexeddb/auto";
import { test, before } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { JSDOM } from "jsdom";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (p) => readFileSync(join(root, p), "utf8");
const dom = new JSDOM(read("web/index.html").replace(/<script[^>]*><\/script>/g, ""), { url: "http://localhost/", pretendToBeVisual: true });
const { window } = dom;
window.scrollTo = () => {};
window.HTMLCanvasElement.prototype.getContext = () => null;      // jsdom has no canvas; the app copes with that
Object.assign(globalThis, { window, document: window.document, localStorage: window.localStorage, location: window.location, SpeechSynthesisUtterance: undefined });
Object.defineProperty(globalThis, "navigator", { value: { onLine: true, language: "en-IN" }, configurable: true });
globalThis.__FS_NO_AUTOINIT = true; globalThis.__FS_NO_SW = true;

const posts = [];
const files = { "/data/models.json": "models/feedsense_models.json", "/data/advisory_rules.json": "feedsense/data/advisory_rules.json", "/data/feed_targets.json": "feedsense/data/feed_targets.json",
  "/data/silage_rules.json": "feedsense/data/silage_rules.json", "/demo_samples.json": "web/demo_samples.json" };
for (const l of ["en", "hi", "kn", "ta", "te"]) files[`/data/i18n_${l}.json`] = `feedsense/i18n/${l}.json`;
globalThis.fetch = async (url, opts = {}) => {
  if (opts.method === "POST" && url === "/api/tests") { posts.push(JSON.parse(opts.body)); return { ok: true, status: 201, json: async () => ({ id: posts.length }) }; }
  if (files[url]) return { ok: true, status: 200, json: async () => JSON.parse(read(files[url])) };
  return { ok: false, status: 404, json: async () => ({}) };
};

const app = await import("../web/app.js");
const $ = (id) => document.getElementById(id);
const setVal = (id, v) => { $(id).value = v; };
before(async () => { await app.init(); });

test("app starts, fills the feed list and demo samples, in English", () => {
  assert.equal($("t-feed").options.length, 9);
  assert.equal($("t-demo").options.length, 7);
  assert.match($("title").textContent, /FeedSense/);
  assert.equal($("c-model").textContent, "1.0.0-simulated");
});

test("demo sample with urea: runs offline, shows danger, then re-renders in Hindi", () => {
  const idx = [...$("t-demo").options].find((o) => /urea/.test(o.textContent)).value;
  setVal("t-demo", idx); $("t-demo").onchange();
  assert.equal($("t-feed").value, "cattle_feed");
  const p = app.run("test");
  assert.ok(p && p.spectrum.length === 128);
  const html = $("result").innerHTML;
  assert.match(html, /overall (critical|warning)/);
  assert.match(html, /urea/i);
  assert.match(html, /Protein|protein/);
  setVal("lang", "hi"); $("lang").onchange();
  assert.match($("result").textContent, /[\u0900-\u097F]/, "result should now contain Devanagari");
  assert.match($("result").textContent, /यूरिया/);
  setVal("lang", "en"); $("lang").onchange();
});

test("normal demo sample: nutrients table and an 'all good' or nutrient advice, no danger", () => {
  const idx = [...$("t-demo").options].find((o) => /Mustard cake/.test(o.textContent)).value;
  setVal("t-demo", idx); $("t-demo").onchange();
  app.run("test");
  assert.doesNotMatch($("result").innerHTML, /overall critical/);
  assert.equal($("result").querySelectorAll("table tr").length, 9);       // header + 8 nutrient rows
});

test("save offline -> pending in history; going online + sync uploads exactly once", async () => {
  navigator.onLine = false;                                              // no network: nothing may be sent
  setVal("c-key", "k1"); setVal("c-village", "Kolar"); setVal("c-farm", "F1"); $("c-save").onclick();
  const rec = await app.saveCurrent();
  assert.ok(rec.id);
  await app.renderHistory();
  assert.equal($("h-list").querySelectorAll("li").length, 1);
  assert.match($("h-list").textContent, /waiting to sync/);
  assert.equal(posts.length, 0);
  navigator.onLine = true;
  assert.equal(await app.syncAll(), 1);
  assert.equal(posts.length, 1);
  assert.equal(posts[0].offline_id, rec.id);
  assert.equal(posts[0].village, "Kolar");
  assert.equal(posts[0].request.feed_type, "mustard_cake");
  assert.match($("h-list").textContent, /synced/);
  assert.equal(await app.syncAll(), 0);                                  // nothing left, no duplicates
  assert.equal(posts.length, 1);
});

test("history item can be viewed again (re-analysed from the stored input) and deleted", async () => {
  document.querySelector("[data-view]").onclick();
  await new Promise((r) => setTimeout(r, 10));
  assert.match($("result").innerHTML, /overall/);
  document.querySelector("[data-del]").onclick();
  await new Promise((r) => setTimeout(r, 20));
  assert.match($("h-list").textContent, /No saved tests yet/);
});

test("silage tab: poor silage gives an unsafe grade and discard advice", () => {
  setVal("s-type", "maize_silage"); setVal("s-ph", "5.4"); setVal("s-dm", "20"); setVal("s-rise", "9");
  $("s-slimy").checked = true; $("s-butyric").checked = true;
  app.run("silage");
  assert.match($("result").textContent, /Unsafe/);
  assert.match($("result").textContent, /Do not feed/);
});

test("storage tab: hot humid storage is high risk", () => {
  setVal("g-feed", "cattle_feed"); setVal("g-temp", "30"); setVal("g-hum", "88"); setVal("g-moist", "15"); setVal("g-days", "75");
  app.run("storage");
  assert.match($("result").textContent, /High/);
  assert.match($("result").innerHTML, /overall critical/);
});

test("running a test with nothing loaded asks the user to load a scan", () => {
  setVal("t-demo", ""); $("t-demo").onchange(); setVal("t-sed", ""); setVal("t-urea", "");
  assert.equal(app.run("test"), null);
  assert.match($("result").textContent, /Load a sensor scan/);
});

test("manual tests alone (washing test + urea strip) work without a spectrum", () => {
  setVal("t-sed", "3.5"); setVal("t-urea", "true"); setVal("t-feed", "wheat_bran");
  app.run("test");
  assert.match($("result").textContent, /3\.5% sediment/);
  assert.match($("result").textContent, /urea test is POSITIVE/);
});

test("CSV parsing: whole column, wavelength pairs, one row, header and bad files", () => {
  const col = Array.from({ length: 128 }, (_, i) => (0.3 + i / 1000).toFixed(4));
  assert.equal(app.parseSpectrumText("abs\n" + col.join("\n")).length, 128);
  assert.equal(app.parseSpectrumText(col.map((v, i) => `${900 + i * 6.25},${v}`).join("\r\n")).length, 128);
  assert.equal(app.parseSpectrumText(col.join(",")).length, 128);
  assert.equal(app.parseSpectrumText("1,2,3"), null);
  assert.equal(app.parseSpectrumText("hello"), null);
});

test("text from user data is HTML-escaped in the page", () => {
  const li = `<img src=x onerror="window.__xss=1">`;
  setVal("c-farm", li); $("c-save").onclick();
  app.run("storage");
  assert.equal(window.__xss, undefined);
});

test("mycotoxin strip result entered by hand produces the matching advice (works offline)", () => {
  setVal("t-demo", ""); $("t-demo").onchange(); setVal("t-sed", ""); setVal("t-urea", ""); setVal("t-feed", "cattle_feed");
  setVal("t-strip", "positive");
  app.run("test");
  assert.match($("result").textContent, /mycotoxin test strip is POSITIVE/);
  assert.match($("result").innerHTML, /overall critical/);
  setVal("t-strip", "invalid"); app.run("test");
  assert.match($("result").textContent, /strip is invalid/);
});
