// FeedSense inference engine - runs in the browser (offline) and in Node (parity tests).
// It is a line-by-line port of feedsense/engine.py, silage.py, storage.py, vision.py and advisory.py and uses the SAME model/rule JSON files.
const AF = ["cp", "ndf", "adf", "ash", "ee"];
const SEV_FALLBACK = ["critical", "warning", "info", "good"];

// ---- number formatting identical to Python's f"{v:.{d}f}" (exact decimal expansion, ties to even) -----------------------------------------
export function fmtFixed(v, dec) {
  if (typeof v !== "number" || !isFinite(v)) return String(v);
  const s = v.toFixed(Math.min(100, dec + 30));
  const neg = s[0] === "-";
  const body = neg ? s.slice(1) : s;
  const dot = body.indexOf(".");
  const intPart = body.slice(0, dot), frac = body.slice(dot + 1);
  const keep = frac.slice(0, dec), rest = frac.slice(dec);
  let digits = intPart + keep;
  const first = rest.charCodeAt(0) - 48;
  const tail = /^0*$/.test(rest.slice(1));
  let up = first > 5 || (first === 5 && !tail);
  if (first === 5 && tail) up = (digits.charCodeAt(digits.length - 1) - 48) % 2 === 1;     // exact tie -> round half to even
  if (up) { // increment decimal string
    const a = digits.split("");
    let i = a.length - 1;
    while (i >= 0) { if (a[i] === "9") { a[i] = "0"; i--; } else { a[i] = String.fromCharCode(a[i].charCodeAt(0) + 1); break; } }
    if (i < 0) a.unshift("1");
    digits = a.join("");
  }
  const il = digits.length - dec;
  let out = dec > 0 ? digits.slice(0, il) + "." + digits.slice(il) : digits;
  if (neg && /[1-9]/.test(out)) out = "-" + out;
  else if (neg) out = "-" + out;
  return out;
}
export function roundHalfEven(x) {
  const f = Math.floor(x), d = x - f;
  if (d < 0.5) return f;
  if (d > 0.5) return f + 1;
  return f % 2 === 0 ? f : f + 1;
}
const dot = (a, b) => { let s = 0; for (let i = 0; i < a.length; i++) s += a[i] * b[i]; return s; };
const mean = (a) => a.reduce((x, y) => x + y, 0) / a.length;
const stdPop = (a) => { const m = mean(a); return Math.sqrt(a.reduce((s, v) => s + (v - m) * (v - m), 0) / a.length); };

export class FeedEngine {
  constructor({ models, rules, targets, silage, catalogs = {} }) {
    this.m = models; this.rules = rules; this.targets = targets; this.silageRules = silage; this.catalogs = catalogs;
    this.SEV = {}; (rules.severity_order || SEV_FALLBACK).forEach((s, i) => (this.SEV[s] = i));
  }

  // ------------------------------------------------------------------ spectra
  preprocess(x) {
    const n = x.length, mu = mean(x), sd = stdPop(x);
    const snv = x.map((v) => (v - mu) / (sd + 1e-12));
    const c = this.m.preprocess.sg_coeffs, half = (c.length - 1) / 2;
    const out = new Array(n).fill(0);
    for (let i = 0; i < n; i++) {
      let s = 0;
      for (let k = 0; k < c.length; k++) {
        let j = i + k - half; if (j < 0) j = 0; else if (j > n - 1) j = n - 1;
        s += c[k] * snv[j];
      }
      out[i] = s;
    }
    return out;
  }

  quality(x) {
    const q = this.m.quality, issues = [];
    if (!x.every(Number.isFinite)) return { ok: false, issues: ["invalid_values"] };
    if (Math.max(...x) > q.max_abs) issues.push("saturated");
    if (Math.min(...x) < q.min_abs) issues.push("negative");
    const d2 = []; for (let i = 0; i < x.length - 2; i++) d2.push(x[i + 2] - 2 * x[i + 1] + x[i]);
    const noise = stdPop(d2) / Math.sqrt(6);
    if (noise > q.noise_thr) issues.push("noisy");
    return { ok: issues.length === 0, issues, noise };
  }

  forest(f) {
    const f32 = f.map(Math.fround);
    const classes = this.m.adulteration.classes, acc = new Array(classes.length).fill(0), trees = this.m.adulteration.trees;
    for (const t of trees) {
      let i = 0;
      while (t.left[i] !== -1) i = f32[t.feat[i]] <= t.thr[i] ? t.left[i] : t.right[i];
      const v = t.val[i];
      for (let k = 0; k < acc.length; k++) acc[k] += v[k];
    }
    return acc.map((a) => a / trees.length);
  }

  analyze(x, feedType, transfer = null) {
    const m = this.m;
    if (x.length !== m.wavelengths.length) throw new Error("expected " + m.wavelengths.length + " values");
    if (!m.feed_types.includes(feedType)) throw new Error("unknown feed type");
    const quality = this.quality(x);
    const pre = this.preprocess(x);
    const raw = {};
    for (const t of Object.keys(m.nutrient.coef)) raw[t] = dot(pre, m.nutrient.coef[t]) + m.nutrient.intercept[t];
    const dm = Math.max(100 - raw.moisture, 5.0);
    const nut = { moisture: raw.moisture };
    for (const t of AF) nut[t] = (raw[t + "_af"] / dm) * 100.0;
    nut.me = 14.8 - 0.10 * nut.ndf - 0.04 * nut.ash + 0.12 * nut.ee;
    if (transfer) for (const [t, [a, b]] of Object.entries(transfer)) if (t in nut) nut[t] = a * nut[t] + b;
    for (const [t, [lo, hi]] of Object.entries(m.nutrient.clip)) nut[t] = Math.min(Math.max(nut[t], lo), hi);
    const as_fed = {}; for (const t of AF) as_fed[t] = Math.max(raw[t + "_af"], 0.0);
    nut.dry_matter = 100 - nut.moisture;
    // outlier statistics
    const o = m.outlier, k = o.components.length, c = pre.map((v, i) => v - o.mean[i]);
    const scores = o.components.map((row) => dot(row, c));
    const resid = c.map((v, i) => { let s = 0; for (let j = 0; j < k; j++) s += o.components[j][i] * scores[j]; return v - s; });
    const q = dot(resid, resid);
    const t2 = scores.reduce((s, v, j) => s + (v * v) / o.var[j], 0);
    const outlier = { q, t2, flag: q > o.q_thr || t2 > o.t2_thr };
    // adulteration
    const onehot = m.feed_types.map((f) => (f === feedType ? 1.0 : 0.0));
    const feats = [...pre, ...scores, q, t2, mean(x), stdPop(x), ...onehot];
    const p = this.forest(feats);
    const classes = m.adulteration.classes;
    let best = 0; for (let i = 1; i < p.length; i++) if (p[i] > p[best]) best = i;
    const pred = classes[best], pAdult = 1 - p[0];
    const level = pred === "pure" ? "none" : pAdult >= 0.65 ? "likely" : "suspected";
    const amounts = {}; for (const [kk, v] of Object.entries(m.amounts)) amounts[kk] = Math.max(dot(pre, v.coef) + v.intercept, 0.0);
    const probs = {}; classes.forEach((cl, i) => (probs[cl] = p[i]));
    const adult = { probabilities: probs, predicted: pred, p_adulterated: pAdult, level,
      urea_pct: ["urea", "both"].includes(pred) ? amounts.urea : 0.0, sand_pct: ["sand", "both"].includes(pred) ? amounts.sand : 0.0 };
    const notes = [];
    if (outlier.flag) notes.push("outlier");
    if (level !== "none") notes.push("adulteration");
    if (!quality.ok) notes.push("scan_quality");
    return { version: m.version, feed_type: feedType, quality, nutrients: nut, as_fed, outlier, adulteration: adult, reliable: notes.length === 0, reliability_notes: notes };
  }

  // ------------------------------------------------------------------ silage / storage (rule based)
  silageAssess(type, { ph = null, dm = null, temp_rise_c = null, ...flags } = {}) {
    const r = this.silageRules, pen = r.penalties;
    let score = 100; const found = [];
    const [lo, hi] = r.ph_ideal[type] || r.ph_ideal.grass_silage, [dlo, dhi] = r.dm_ideal[type] || r.dm_ideal.grass_silage;
    if (ph != null) { if (ph > r.ph_poor_above) { score -= pen.ph_poor; found.push("ph_high"); } else if (ph > hi + 0.2) { score -= pen.ph_slightly_high; found.push("ph_high"); } }
    if (dm != null) { if (dm < dlo - 2) { score -= pen.too_wet; found.push("too_wet"); } else if (dm > dhi + 2) { score -= pen.too_dry; found.push("too_dry"); } }
    if (temp_rise_c != null) {
      if (temp_rise_c >= r.temp_rise_severe_c) { score -= pen.heating_severe; found.push("heating"); }
      else if (temp_rise_c >= r.temp_rise_warn_c) { score -= pen.heating; found.push("heating"); }
    }
    for (const f of ["butyric", "ammonia", "yeast", "slimy", "mould"]) if (flags[f]) { score -= pen[f]; found.push(f); }
    score = Math.max(0, Math.min(100, score));
    let grade = r.grades.find(([thr]) => score >= thr)[1];
    if (flags.mould || flags.slimy) grade = score < 60 ? "unsafe" : "poor";
    return { score, grade, findings: found, ideal_ph: [lo, hi], ideal_dm: [dlo, dhi] };
  }

  storageRisk({ temp_c = null, humidity_pct = null, feed_moisture_pct = null, storage_days = null, mould_pct = null } = {}) {
    let score = 0; const reasons = new Set();
    if (feed_moisture_pct != null) { if (feed_moisture_pct > 14) { score += 3; reasons.add("feed_wet"); } else if (feed_moisture_pct > 12) { score += 1; reasons.add("feed_damp"); } }
    if (humidity_pct != null) { if (humidity_pct > 80) { score += 3; reasons.add("humid"); } else if (humidity_pct > 70) { score += 2; reasons.add("humid"); } else if (humidity_pct > 60) score += 1; }
    if (temp_c != null) { if (temp_c >= 25 && temp_c <= 35) { score += 2; reasons.add("warm"); } else if (temp_c >= 20 && temp_c < 25) score += 1; }
    if (storage_days != null) { if (storage_days > 60) { score += 2; reasons.add("long_storage"); } else if (storage_days > 30) score += 1; }
    if (mould_pct != null) { if (mould_pct > 3) { score += 5; reasons.add("mould_visible"); } else if (mould_pct > 0.5) { score += 3; reasons.add("mould_visible"); } }
    return { score, level: score >= 7 ? "high" : score >= 4 ? "medium" : "low", reasons: [...reasons].sort() };
  }

  // ------------------------------------------------------------------ vision (64x64 RGBA pixels)
  visionFeatures(rgba, w = 64, h = 64) {
    const n = w * h, V = new Float64Array(n);
    let white = 0, bg = 0, dark = 0, brown = 0, sumS = 0, sumV = 0;
    for (let i = 0; i < n; i++) {
      const r = rgba[4 * i], g = rgba[4 * i + 1], b = rgba[4 * i + 2];
      const v = Math.max(Math.max(r, g), b), mn = Math.min(Math.min(r, g), b), d = v - mn;
      const s = v > 0 ? (255.0 * d) / v : 0.0;
      const dd = d > 0 ? d : 1;
      let hh = v === r ? (60.0 * (g - b)) / dd : v === g ? 120.0 + (60.0 * (b - r)) / dd : 240.0 + (60.0 * (r - g)) / dd;
      if (d === 0) hh = 0.0;
      if (hh < 0) hh += 360.0;
      hh = hh / 2.0;
      V[i] = v; sumS += s; sumV += v;
      if (s < 45 && v > 165) white++;
      if (hh >= 60 && hh <= 95 && s >= 50 && v >= 60) bg++;
      if (v < 60) dark++;
      if (hh >= 8 && hh <= 22 && s >= 60 && v >= 30 && v <= 110) brown++;
    }
    const mv = sumV / n; let ss = 0; for (let i = 0; i < n; i++) ss += (V[i] - mv) * (V[i] - mv);
    let e = 0;
    for (let y = 0; y < h - 1; y++) for (let x = 0; x < w - 1; x++) { const gx = Math.abs(V[y * w + x + 1] - V[y * w + x]), gy = Math.abs(V[(y + 1) * w + x] - V[y * w + x]); if (gx + gy > 40) e++; }
    return [white / n, bg / n, dark / n, brown / n, sumS / n / 255, mv / 255, Math.sqrt(ss / n) / 255, e / ((h - 1) * (w - 1))];
  }

  visionPredict(f) {
    const v = this.m.vision, z = f.map((x, i) => (x - v.mean[i]) / v.std[i]);
    const logits = v.coef.map((row, k) => dot(row, z) + v.intercept[k]), mx = Math.max(...logits), ex = logits.map((l) => Math.exp(l - mx)), sm = ex.reduce((a, b) => a + b, 0);
    const p = ex.map((e) => e / sm); let best = 0; for (let i = 1; i < p.length; i++) if (p[i] > p[best]) best = i;
    const probabilities = {}; v.classes.forEach((c, i) => (probabilities[c] = p[i]));
    return { class: v.classes[best], probabilities, mould_pct: 100 * (f[0] + f[1]), dark_pct: 100 * f[2], features: f };
  }

  // ------------------------------------------------------------------ advisory
  buildFacts(feedType, { analysis = null, silage = null, storage = null, vision = null, strip = null, manual = null } = {}) {
    const f = { feed_type: feedType, is_silage: ["maize_silage", "grass_silage"].includes(feedType), has_any: true };
    Object.assign(f, this.targets.feeds[feedType] || {});
    f.is_wet_feed = feedType === "green_fodder";
    f.store_moist_max = f.is_silage || f.is_wet_feed ? 14 : f.moist_max !== undefined ? f.moist_max : 14;
    f.urea_strip_positive = !!(manual && manual.urea_strip === true);
    f.urea_strip_negative = !!(manual && manual.urea_strip === false);
    f.sediment_limit = this.targets.sediment_limit_pct;
    let nIssues = 0;
    f.has_spectrum = analysis != null;
    if (analysis) {
      const n = analysis.nutrients;
      for (const k of ["moisture", "dry_matter", "cp", "ndf", "adf", "ash", "ee", "me"]) f[k] = n[k];
      const a = analysis.adulteration;
      Object.assign(f, { adult_level: a.level, adult_type: a.predicted, urea_pct: a.urea_pct, sand_pct: a.sand_pct, p_adult: a.p_adulterated, outlier_flag: analysis.outlier.flag, reliable: analysis.reliable,
        q_saturated: analysis.quality.issues.includes("saturated"), q_noisy: analysis.quality.issues.includes("noisy") });
      nIssues += (a.level !== "none") + analysis.outlier.flag + analysis.quality.issues.length;
      if (f.cp != null && f.cp_min != null) {
        nIssues += f.cp < f.cp_min || f.ndf > f.ndf_max || f.ash > f.ash_max || f.me < f.me_min ? 1 : 0;
        if (!f.is_silage && !f.is_wet_feed) nIssues += f.moisture > f.moist_max ? 1 : 0;
      }
    }
    if (silage) {
      Object.assign(f, { silage_grade: silage.grade, silage_score: silage.score, silage_dm: silage.dm ?? null, ph: silage.ph ?? null, temp_rise: silage.temp_rise_c ?? null });
      for (const fl of ["ph_high", "too_wet", "too_dry", "heating", "butyric", "ammonia", "yeast", "slimy"]) f["sil_" + fl] = silage.findings.includes(fl);
      nIssues += silage.grade !== "good" ? 1 : 0;
    }
    if (storage) { Object.assign(f, { storage_level: storage.level, humidity: storage.humidity ?? null, temp: storage.temp ?? null }); nIssues += storage.level !== "low" ? 1 : 0; }
    if (vision) { Object.assign(f, { vision_class: vision.class, mould_pct: vision.mould_pct }); nIssues += vision.class !== "ok" ? 1 : 0; }
    if (strip) { f.strip_result = strip.result; nIssues += strip.result !== "negative" ? 1 : 0; }
    for (const k of ["sediment_pct", "urea_strip"]) if (manual && manual[k] != null) f[k] = manual[k];
    nIssues += (f.sediment_pct != null && f.sediment_pct > f.sediment_limit ? 1 : 0) + (f.urea_strip === true ? 1 : 0);
    f.n_issues = nIssues;
    return f;
  }

  check(cond, facts) {
    if (cond.all) return cond.all.every((c) => this.check(c, facts));
    if (cond.any) return cond.any.some((c) => this.check(c, facts));
    const v = facts[cond.fact], op = cond.op;
    if (op === "exists") return (v != null) === (cond.value === undefined ? true : cond.value);
    if (v == null) return false;
    const ref = cond.ref !== undefined ? facts[cond.ref] : cond.value;
    if (cond.ref !== undefined && ref == null) return false;
    switch (op) {
      case "lt": return v < ref; case "lte": return v <= ref; case "gt": return v > ref; case "gte": return v >= ref;
      case "eq": return v === ref; case "ne": return v !== ref; case "in": return ref.includes(v);
    }
    throw new Error("bad op " + op);
  }

  supplements(cp, cpMin, limit = 2, maxShare = 0.35) {
    const out = [];
    for (const s of this.targets.supplements) {
      if (s.cp > cpMin && cpMin > cp) {
        const x = (cpMin - cp) / (s.cp - cp);
        if (x <= maxShare) out.push({ key: s.key, supp_kg: roundHalfEven(100 * x), feed_kg: roundHalfEven(100 * (1 - x)) });
      }
    }
    return out.sort((a, b) => a.supp_kg - b.supp_kg).slice(0, limit);   // stable sort, like Python's sorted
  }

  advise(facts, lang = "en") {
    const cat = { ...(this.catalogs.en || {}), ...((lang !== "en" && this.catalogs[lang]) || {}) };
    const fill = (tpl, params) => tpl.replace(/\{(\w+)\}/g, (_, k) => params[k]);
    const out = [];
    this.rules.rules.forEach((r, i) => {
      if (!this.check(r.when, facts)) return;
      const params = {};
      for (const [name, spec] of Object.entries(r.params || {})) { const [fact, dec] = spec.split(":"); params[name] = fmtFixed2(facts[fact], parseInt(dec, 10)); }
      const item = { id: r.id, severity: r.severity, msg: r.msg, params, order: i };
      if (r.supplement) item.supplements = this.supplements(facts.cp, facts.cp_min);
      out.push(item);
    });
    out.sort((a, b) => (a.id === "disclaimer" ? 99 : this.SEV[a.severity]) - (b.id === "disclaimer" ? 99 : this.SEV[b.severity]) || a.order - b.order);
    for (const a of out) {
      a.text = fill(cat[a.msg], a.params);
      for (const s of a.supplements || []) s.text = fill(cat["adv.supplement"], { supp_kg: s.supp_kg, feed_kg: s.feed_kg, supp_name: cat["supp." + s.key] });
      a.severity_label = cat["sev." + a.severity];
    }
    return out;
  }

  // ------------------------------------------------------------------ one call, like feedsense/service.py
  analyzePayload(p) {
    const ft = p.feed_type, lang = p.lang || "en";
    let analysis = null;
    if (p.spectrum != null) {
      let x = p.spectrum;
      if (p.spectrum_type === "reflectance") x = x.map((r) => Math.log10(1 / Math.max(r, 1e-4)));
      analysis = this.analyze(x, ft, p.transfer);
    }
    let sil = null;
    if (p.silage != null) {
      const s = p.silage, stype = s.type || (["maize_silage", "grass_silage"].includes(ft) ? ft : "maize_silage");
      const dm = s.dm != null ? s.dm : analysis ? analysis.nutrients.dry_matter : null;
      sil = this.silageAssess(stype, { ph: s.ph ?? null, dm, temp_rise_c: s.temp_rise_c ?? null, butyric: !!s.butyric, ammonia: !!s.ammonia, yeast: !!s.yeast, slimy: !!s.slimy, mould: !!s.mould });
      Object.assign(sil, { dm, ph: s.ph ?? null, temp_rise_c: s.temp_rise_c ?? null, type: stype });
    }
    let sto = null;
    if (p.storage != null) {
      const s = p.storage; let moist = s.feed_moisture_pct ?? null;
      if (moist == null && analysis && !["maize_silage", "grass_silage"].includes(ft)) moist = analysis.nutrients.moisture;
      const mould = p.vision ? p.vision.mould_pct ?? null : null;
      sto = this.storageRisk({ temp_c: s.temp_c ?? null, humidity_pct: s.humidity_pct ?? null, feed_moisture_pct: moist, storage_days: s.storage_days ?? null, mould_pct: mould });
      Object.assign(sto, { temp: s.temp_c ?? null, humidity: s.humidity_pct ?? null });
    }
    const manual = { sediment_pct: p.sediment_pct ?? null, urea_strip: p.urea_strip ?? null };
    const facts = this.buildFacts(ft, { analysis, silage: sil, storage: sto, vision: p.vision || null, strip: p.strip || null, manual });
    const advisories = this.advise(facts, lang);
    let worst = 3; for (const a of advisories) if (a.id !== "disclaimer") worst = Math.min(worst, this.SEV[a.severity]);
    return { feed_type: ft, lang, analysis, silage: sil, storage: sto, vision: p.vision || null, strip: p.strip || null, manual, facts, advisories, overall: (this.rules.severity_order || SEV_FALLBACK)[worst] };
  }
}
const fmtFixed2 = (v, d) => (typeof v === "number" && !Number.isInteger(v) ? fmtFixed(v, d) : typeof v === "number" ? fmtFixed(v, d) : String(v));
