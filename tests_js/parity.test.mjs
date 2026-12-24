// Run: node --test tests_js/    (Node >= 18)  - proves the offline phone engine reproduces the Python server engine.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { FeedEngine } from "../web/engine.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const load = (p) => JSON.parse(readFileSync(join(root, p), "utf8"));
const catalogs = {}; for (const l of ["en", "hi", "kn", "ta", "te"]) catalogs[l] = load(`feedsense/i18n/${l}.json`);
const engine = new FeedEngine({ models: load("models/feedsense_models.json"), rules: load("feedsense/data/advisory_rules.json"), targets: load("feedsense/data/feed_targets.json"),
  silage: load("feedsense/data/silage_rules.json"), catalogs });
const golden = load("tests/golden.json");

const close = (a, b, tol = 1e-6, msg = "") => {
  const ok = Math.abs(a - b) <= tol * Math.max(1, Math.abs(a), Math.abs(b));
  assert.ok(ok, `${msg}: ${a} vs ${b}`);
};

test("golden cases: analysis numbers, adulteration, silage, storage, advisories (text in 5 languages)", () => {
  assert.ok(golden.cases.length >= 30, "expected many golden cases");
  golden.cases.forEach((c, n) => {
    const got = engine.analyzePayload(c.payload), exp = c.expected, tag = `case ${n} (${c.payload.feed_type}/${c.payload.lang})`;
    assert.equal(got.overall, exp.overall, tag + " overall");
    if (exp.analysis) {
      for (const k of Object.keys(exp.analysis.nutrients)) close(got.analysis.nutrients[k], exp.analysis.nutrients[k], 1e-6, `${tag} nutrient ${k}`);
      for (const k of Object.keys(exp.analysis.as_fed)) close(got.analysis.as_fed[k], exp.analysis.as_fed[k], 1e-6, `${tag} as_fed ${k}`);
      close(got.analysis.outlier.q, exp.analysis.outlier.q, 1e-6, tag + " Q");
      close(got.analysis.outlier.t2, exp.analysis.outlier.t2, 1e-6, tag + " T2");
      assert.equal(got.analysis.outlier.flag, exp.analysis.outlier.flag, tag + " outlier flag");
      assert.equal(got.analysis.adulteration.predicted, exp.analysis.adulteration.predicted, tag + " class");
      assert.equal(got.analysis.adulteration.level, exp.analysis.adulteration.level, tag + " level");
      for (const k of Object.keys(exp.analysis.adulteration.probabilities)) close(got.analysis.adulteration.probabilities[k], exp.analysis.adulteration.probabilities[k], 1e-9, `${tag} p(${k})`);
      assert.deepEqual(got.analysis.quality.issues, exp.analysis.quality.issues, tag + " quality");
      assert.equal(got.analysis.reliable, exp.analysis.reliable, tag + " reliable");
    }
    if (exp.silage) { assert.equal(got.silage.grade, exp.silage.grade, tag + " silage grade"); assert.equal(got.silage.score, exp.silage.score, tag + " silage score"); assert.deepEqual(got.silage.findings, exp.silage.findings); }
    if (exp.storage) { assert.equal(got.storage.level, exp.storage.level, tag + " storage"); assert.equal(got.storage.score, exp.storage.score); }
    assert.equal(got.facts.n_issues, exp.facts.n_issues, tag + " n_issues");
    assert.deepEqual(got.advisories.map((a) => a.id), exp.advisories.map((a) => a.id), tag + " advisory ids");
    got.advisories.forEach((a, i) => {
      assert.equal(a.text, exp.advisories[i].text, `${tag} advisory text ${a.id}`);
      assert.equal(a.severity_label, exp.advisories[i].severity_label);
      (a.supplements || []).forEach((s, j) => assert.equal(s.text, exp.advisories[i].supplements[j].text, `${tag} supplement text`));
    });
  });
});

test("vision features and class match Python on synthetic images", () => {
  for (const v of golden.vision) {
    const rgb = Buffer.from(v.rgb_b64, "base64"), rgba = new Uint8ClampedArray(64 * 64 * 4);
    for (let i = 0; i < 64 * 64; i++) { rgba[4 * i] = rgb[3 * i]; rgba[4 * i + 1] = rgb[3 * i + 1]; rgba[4 * i + 2] = rgb[3 * i + 2]; rgba[4 * i + 3] = 255; }
    const f = engine.visionFeatures(rgba);
    f.forEach((x, i) => close(x, v.features[i], 1e-9, "vision feature " + i));
    const p = engine.visionPredict(f);
    assert.equal(p.class, v.predicted.class);
    close(p.mould_pct, v.predicted.mould_pct, 1e-9, "mould pct");
  }
});

test("spectral preprocessing: SNV + Savitzky-Golay derivative", () => {
  const x = Array.from({ length: 128 }, (_, i) => 0.3 + 0.2 * Math.sin(i / 9) + 0.001 * i);
  const pre = engine.preprocess(x);
  assert.equal(pre.length, 128);
  assert.ok(pre.every(Number.isFinite));
});

test("advisory catalogs: every language has every key and the same placeholders", () => {
  const ph = (s) => (s.match(/\{(\w+)\}/g) || []).sort().join();
  for (const l of ["hi", "kn", "ta", "te"]) for (const k of Object.keys(catalogs.en)) {
    if (k === "_language") continue;
    assert.ok(k in catalogs[l], `${l} missing ${k}`);
    assert.equal(ph(catalogs[l][k]), ph(catalogs.en[k]), `${l} placeholders differ for ${k}`);
  }
});
