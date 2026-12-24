"""Train, evaluate and export all FeedSense models.

    python -m feedsense.train                # writes models/feedsense_models.json, models/model_card.json, reports/*
Everything is trained on SIMULATED spectra (feedsense/simulator.py). Replace `load_data()` with your spectrometer + lab data and re-run.
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np
from sklearn.cross_decomposition import PLSRegression
from sklearn.decomposition import PCA
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestClassifier
from sklearn.linear_model import LogisticRegression, RidgeCV
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_recall_fscore_support
from sklearn.model_selection import GroupKFold

from . import vision
from .config import ADULT_CLASSES, FEED_TYPES, SG_DERIV, SG_POLY, SG_WINDOW, TARGETS, WAVELENGTHS
from .simulator import me_equation, simulate
from .spectra import preprocess, sg_coeffs

N_PCA = 8
VERSION = "1.0.0-simulated"


def load_data(seed=7):
    """Return the data splits. Swap this function for real (spectrum, lab value) data."""
    return dict(train=simulate(900, 5, seed=seed), valid=simulate(150, 5, seed=seed + 1), test=simulate(250, 5, seed=seed + 2),
                adult_test=simulate(300, 4, seed=seed + 3, p_adult=0.9), device_b=simulate(150, 4, seed=seed + 4, device="B"),
                device_b_adult=simulate(200, 4, seed=seed + 5, device="B", p_adult=0.6),
                realistic=simulate(300, 5, seed=seed + 6, p_adult=0.10))


def metrics(y, p):
    e = p - y
    rmse = float(np.sqrt(np.mean(e ** 2)))
    sd = float(np.std(y))
    return dict(rmsep=rmse, r2=float(1 - np.sum(e ** 2) / np.sum((y - y.mean()) ** 2)), rpd=sd / rmse if rmse else float("inf"), bias=float(e.mean()), n=int(len(y)))


def fit_pls_cv(P, y, groups, max_comp=16, folds=5):
    gkf = GroupKFold(n_splits=folds)
    rmse = []
    for k in range(1, max_comp + 1):
        err = []
        for tr, te in gkf.split(P, y, groups):
            m = PLSRegression(n_components=k, scale=False).fit(P[tr], y[tr])
            err.append(np.mean((m.predict(P[te]).ravel() - y[te]) ** 2))
        rmse.append(float(np.sqrt(np.mean(err))))
    best = int(np.argmin(rmse)) + 1
    # one-standard-error style parsimony: smallest model within 3% of the best
    for k, r in enumerate(rmse, 1):
        if r <= rmse[best - 1] * 1.03:
            best = k
            break
    return best, rmse


def pls_params(model):
    coef = np.asarray(model.coef_, float).ravel()
    icpt = float(np.ravel(model._y_mean)[0] - np.ravel(model._x_mean) @ coef)   # prediction = x @ coef + icpt (verified against model.predict below)
    return coef, icpt


AF = ["cp", "ndf", "adf", "ash", "ee"]
PLS_TARGETS = ["moisture"] + [t + "_af" for t in AF]


def af_target(d, t):
    """as-fed mass fraction (%) of a DM-basis constituent - this is what NIR absorbance is linear in"""
    return d["lab_" + t] * (100 - d["lab_moisture"]) / 100.0


def derive(raw):
    """PLS outputs (moisture, *_af) -> reported values (moisture as-fed, constituents on DM basis, ME)."""
    dm = np.clip(100 - raw["moisture"], 5.0, None)
    out = {"moisture": raw["moisture"]}
    for t in AF:
        out[t] = raw[t + "_af"] / dm * 100.0
    out["me"] = me_equation(out["ndf"], out["ash"], out["ee"])
    return out


def one_hot(feed_types):
    return np.array([[1.0 if f == t else 0.0 for t in FEED_TYPES] for f in feed_types])


def adult_features(pre, scores, q, t2, feed_types, raw):
    """pre-processed spectrum (128) + PCA scores (8) + Q + T2 + raw brightness (mean absorbance) + raw contrast (std) + feed type one-hot (9).
    SNV removes overall level/scale, but a diluent such as sand changes exactly those, so the raw level and contrast are kept as features."""
    return np.hstack([pre, scores, q[:, None], t2[:, None], raw.mean(axis=1, keepdims=True), raw.std(axis=1, keepdims=True), one_hot(feed_types)])


def outlier_stats(pca, pre):
    s = pca.transform(pre)
    rec = s @ pca.components_ + pca.mean_
    q = np.sum((pre - rec) ** 2, axis=1)
    t2 = np.sum(s ** 2 / pca.explained_variance_, axis=1)
    return s, q, t2


def noise_metric(X):
    return np.std(np.diff(X, n=2, axis=1), axis=1) / np.sqrt(6)


def export_forest(rf):
    trees = []
    for est in rf.estimators_:
        t = est.tree_
        val = t.value[:, 0, :]
        val = val / val.sum(axis=1, keepdims=True)
        trees.append({"left": t.children_left.tolist(), "right": t.children_right.tolist(), "feat": t.feature.tolist(),
                      "thr": [float(f"{x:.9g}") for x in t.threshold],      # thresholds are midpoints of float32 feature values; 9 significant digits keep every comparison identical
                      "val": [[round(float(v), 3) for v in row] if t.children_left[i] == -1 else 0 for i, row in enumerate(val)]})
    return {"classes": ADULT_CLASSES, "trees": trees}


def main(out="models", reports="reports", seed=7):
    t0 = time.time()
    out, reports = Path(out), Path(reports)
    out.mkdir(exist_ok=True)
    reports.mkdir(exist_ok=True)
    D = load_data(seed)
    P = {k: preprocess(v["X"]) for k, v in D.items()}
    pure = {k: v["cls"] == 0 for k, v in D.items()}
    tr = D["train"]
    Ptr, pm = P["train"], pure["train"]
    groups = tr["lot"][pm]
    M = {}                                           # collected metrics

    # ------------------------------------------------------------------ 1. nutrient regression (PLS on as-fed values, converted to DM basis)
    nut = {"coef": {}, "intercept": {}, "n_components": {}}
    nut_rows, baselines, af_rows = {}, {}, {}
    pca25 = PCA(25).fit(Ptr[pm])
    ridge_raw, hgb_raw = {}, {}
    for t in PLS_TARGETS:
        y = tr["lab_moisture"][pm] if t == "moisture" else af_target(tr, t[:-3])[pm]
        k, cv = fit_pls_cv(Ptr[pm], y, groups)
        pls = PLSRegression(n_components=k, scale=False).fit(Ptr[pm], y)
        coef, icpt = pls_params(pls)
        assert np.allclose(pls.predict(Ptr[pm][:50]).ravel(), Ptr[pm][:50] @ coef + icpt, atol=1e-8), "PLS export mismatch"
        nut["coef"][t], nut["intercept"][t], nut["n_components"][t] = coef.tolist(), icpt, k
        ridge = RidgeCV(alphas=np.logspace(-4, 2, 13)).fit(Ptr[pm], y)
        hgb = HistGradientBoostingRegressor(max_iter=150, learning_rate=0.1, random_state=0).fit(pca25.transform(Ptr[pm]), y)
        Pt = P["test"][pure["test"]]
        ridge_raw[t], hgb_raw[t] = ridge.predict(Pt), hgb.predict(pca25.transform(Pt))
        yt = D["test"]["lab_moisture"][pure["test"]] if t == "moisture" else af_target(D["test"], t[:-3])[pure["test"]]
        af_rows[t] = metrics(yt, Pt @ coef + icpt) | {"n_components": k, "rmsecv": cv[k - 1]}
    nut["clip"] = {"moisture": [0.0, 95.0], "cp": [0.0, 60.0], "ndf": [0.0, 95.0], "adf": [0.0, 80.0], "ash": [0.0, 40.0], "ee": [0.0, 30.0], "me": [3.0, 18.0]}
    Pt = P["test"][pure["test"]]
    ref = {t: D["test"]["lab_" + t][pure["test"]] for t in TARGETS}
    mine = derive({t: Pt @ np.array(nut["coef"][t]) + nut["intercept"][t] for t in PLS_TARGETS})
    rd, hd = derive(ridge_raw), derive(hgb_raw)
    for t in TARGETS:
        nut_rows[t] = metrics(ref[t], mine[t]) | {"n_components": nut["n_components"].get(t, nut["n_components"].get(t + "_af"))}
        baselines[t] = {"ridge_rmsep": metrics(ref[t], rd[t])["rmsep"], "pca_hgb_rmsep": metrics(ref[t], hd[t])["rmsep"], "pls_rmsep": nut_rows[t]["rmsep"]}
    M["nutrient_test_pure"] = nut_rows
    M["nutrient_as_fed_pls_raw"] = af_rows
    M["nutrient_baselines"] = baselines

    def predict_nut(Pm):
        return derive({t: Pm @ np.array(nut["coef"][t]) + nut["intercept"][t] for t in PLS_TARGETS})

    # nutrient accuracy when the sample IS adulterated (shows why flags matter)
    at = D["adult_test"]
    pa = predict_nut(P["adult_test"])
    M["nutrient_on_adulterated"] = {}
    for name, cl in (("pure", 0), ("urea", 1), ("sand", 2), ("both", 3)):
        mk = at["cls"] == cl
        M["nutrient_on_adulterated"][name] = {t: {"bias": float(np.mean(pa[t][mk] - at["lab_" + t][mk])), "rmse": float(np.sqrt(np.mean((pa[t][mk] - at["lab_" + t][mk]) ** 2)))} for t in ("cp", "ash", "moisture")}

    # ------------------------------------------------------------------ 2. outlier (PCA Q / T2)
    pca = PCA(N_PCA).fit(Ptr[pm])
    _, qv, t2v = outlier_stats(pca, P["valid"][pure["valid"]])
    q_thr, t2_thr = float(np.percentile(qv, 99)), float(np.percentile(t2v, 99))
    noise_thr = float(np.percentile(noise_metric(tr["X"]), 99.9) * 1.5)

    def flags(Pm):
        _, q, t2 = outlier_stats(pca, Pm)
        return (q > q_thr) | (t2 > t2_thr)
    M["outlier"] = {"q_threshold": q_thr, "t2_threshold": t2_thr, "false_positive_rate_pure_test": float(flags(P["test"][pure["test"]]).mean()),
                    "detection_rate": {n: float(flags(P["adult_test"][at["cls"] == c]).mean()) for n, c in (("urea", 1), ("sand", 2), ("both", 3))}}

    # ------------------------------------------------------------------ 3. adulteration classifier (RF) + baseline
    def feats(key):
        s, q, t2 = outlier_stats(pca, P[key])
        return adult_features(P[key], s, q, t2, D[key]["feed_type"], D[key]["X"]), s, q, t2
    Ftr, Str, _, _ = feats("train")
    rf = RandomForestClassifier(n_estimators=100, max_depth=14, min_samples_leaf=2, class_weight="balanced", random_state=0, n_jobs=-1).fit(Ftr, tr["cls"])
    lr = LogisticRegression(max_iter=3000, C=1.0).fit(np.hstack([Str, one_hot(tr["feed_type"])]), tr["cls"])
    Fa, Sa, _, _ = feats("adult_test")
    pred = rf.predict(Fa.astype(np.float32))
    prec, rec, f1, sup = precision_recall_fscore_support(at["cls"], pred, labels=[0, 1, 2, 3], zero_division=0)
    any_true, any_pred = at["cls"] > 0, pred > 0
    M["adulteration"] = {"accuracy": float(accuracy_score(at["cls"], pred)), "macro_f1": float(f1_score(at["cls"], pred, average="macro")),
                         "per_class": {c: {"precision": float(prec[i]), "recall": float(rec[i]), "support": int(sup[i])} for i, c in enumerate(ADULT_CLASSES)},
                         "confusion": confusion_matrix(at["cls"], pred, labels=[0, 1, 2, 3]).tolist(),
                         "any_adulteration": {"recall": float(np.mean(any_pred[any_true])), "false_positive_rate": float(np.mean(any_pred[~any_true]))},
                         "baseline_logreg_on_pca_scores_accuracy": float(accuracy_score(at["cls"], lr.predict(np.hstack([Sa, one_hot(at["feed_type"])]))))}
    bins_u, bins_s = [0.5, 1, 2, 3, 4.5, 6.01], [2, 4, 7, 10, 15, 20.01]
    lod = {"urea": [], "sand": []}
    for name, col, bins, cl in (("urea", "urea", bins_u, (1, 3)), ("sand", "sand", bins_s, (2, 3))):
        mk_all = np.isin(at["cls"], cl)
        for lo, hi in zip(bins[:-1], bins[1:]):
            mk = mk_all & (at[col] >= lo) & (at[col] < hi)
            if mk.sum() >= 5:
                lod[name].append({"range": f"{lo:g}-{min(hi, bins[-1] - 0.01):g}%", "lo": lo, "n": int(mk.sum()), "flagged": float(np.mean(pred[mk] > 0)),
                                  "correct_type": float(np.mean(np.isin(pred[mk], cl)))})
    M["detection_by_level"] = lod
    M["detection_limit_90pct_recall"] = {n: next((r["lo"] for r in rows if r["flagged"] >= 0.9), None) for n, rows in lod.items()}

    Fr, _, _, _ = feats("realistic")
    rr = D["realistic"]
    pr_ = rf.predict(Fr.astype(np.float32))
    pos, flagged = rr["cls"] > 0, pr_ > 0
    M["realistic_prevalence_10pct"] = {"n": int(len(pos)), "prevalence": float(pos.mean()), "recall": float(flagged[pos].mean()), "false_positive_rate": float(flagged[~pos].mean()),
                                       "positive_predictive_value": float(pos[flagged].mean()) if flagged.any() else None}

    # ------------------------------------------------------------------ 4. amount regressors (urea %, sand %)
    amt = {}
    amt_rows = {}
    for name in ("urea", "sand"):
        k, _ = fit_pls_cv(Ptr, tr[name], tr["lot"], max_comp=14)
        pls = PLSRegression(n_components=k, scale=False).fit(Ptr, tr[name])
        c, b = pls_params(pls)
        amt[name] = {"coef": c.tolist(), "intercept": b, "n_components": k}
        mk = at["cls"] > 0
        pr = np.clip(P["adult_test"] @ c + b, 0, None)
        amt_rows[name] = {"mae_on_adulterated": float(np.mean(np.abs(pr[mk] - at[name][mk]))), "mae_on_pure": float(np.mean(pr[at["cls"] == 0])), "n_components": k}
    M["amounts"] = amt_rows

    # ------------------------------------------------------------------ 5. calibration transfer to a second instrument
    db = D["device_b"]
    pb = predict_nut(P["device_b"])
    mkb = pure["device_b"]
    rng = np.random.default_rng(5)
    idx = rng.choice(np.where(mkb)[0], 24, replace=False)             # 24 reference samples measured on the new device (+ lab values)
    rest = np.setdiff1d(np.where(mkb)[0], idx)
    transfer, before, after = {}, {}, {}
    for t in TARGETS:
        a, b = np.polyfit(pb[t][idx], db["lab_" + t][idx], 1)
        transfer[t] = [float(a), float(b)]
        before[t] = metrics(db["lab_" + t][rest], pb[t][rest])
        after[t] = metrics(db["lab_" + t][rest], a * pb[t][rest] + b)
    Fb, _, _, _ = feats("device_b_adult")
    ab = D["device_b_adult"]
    M["device_shift"] = {"nutrient_before": before, "nutrient_after_slope_bias": after, "slope_bias": transfer,
                         "adulteration_accuracy_device_b": float(accuracy_score(ab["cls"], rf.predict(Fb.astype(np.float32)))),
                         "outlier_flag_rate_pure_device_b": float(flags(P["device_b"][mkb]).mean())}

    # ------------------------------------------------------------------ 6. vision (synthetic demo model)
    vx, vy = vision.synth_dataset(300, seed=11)
    vtx, vty = vision.synth_dataset(150, seed=12)
    vmodel, vclf = vision.fit_logreg(vx, vy)
    vpred = vclf.predict((vtx - np.array(vmodel["mean"])) / np.array(vmodel["std"]))
    M["vision_synthetic_only"] = {"accuracy": float(accuracy_score(vty, vpred)), "confusion": confusion_matrix(vty, vpred).tolist(),
                                  "warning": "trained and tested on synthetic textures: demonstrates the pipeline, NOT real-world accuracy"}

    # ------------------------------------------------------------------ export
    spec = {"version": VERSION, "wavelengths": [round(float(w), 3) for w in WAVELENGTHS],
            "preprocess": {"sg_window": SG_WINDOW, "sg_poly": SG_POLY, "sg_deriv": SG_DERIV, "sg_coeffs": sg_coeffs().tolist()},
            "feed_types": FEED_TYPES, "targets": TARGETS,
            "nutrient": nut,
            "outlier": {"mean": pca.mean_.tolist(), "components": pca.components_.tolist(), "var": pca.explained_variance_.tolist(), "q_thr": q_thr, "t2_thr": t2_thr},
            "quality": {"max_abs": 3.5, "min_abs": -0.3, "noise_thr": noise_thr},
            "adulteration": export_forest(rf), "amounts": amt, "transfer_default": None, "vision": vmodel}
    (out / "feedsense_models.json").write_text(json.dumps(spec, separators=(",", ":")))
    # safety net: the exported JSON model (used by the API and the phone app) must reproduce the sklearn forest
    from .engine import Engine
    eng = Engine(json.loads((out / "feedsense_models.json").read_text()))
    Fchk = Fa[:300].astype(np.float32)
    diffs = np.array([np.abs(eng._forest(f) - pp).max() for f, pp in zip(Fchk, rf.predict_proba(Fchk))])
    agree = np.mean([int(np.argmax(eng._forest(f))) == int(np.argmax(pp)) for f, pp in zip(Fchk, rf.predict_proba(Fchk))])
    assert diffs.max() < 0.02 and agree > 0.995, f"forest export mismatch (max diff {diffs.max():.4f}, agreement {agree:.3f})"
    M["export_check"] = {"max_prob_diff": float(diffs.max()), "class_agreement": float(agree)}
    card = {"version": VERSION, "trained_utc": time.strftime("%Y-%m-%d %H:%M"), "data_provenance": "SIMULATED NIR spectra and lab values (feedsense/simulator.py). Not validated on real feed.",
            "train_samples": int(len(tr["X"])), "pure_train_samples": int(pm.sum()), "metrics": M, "seconds": round(time.time() - t0, 1)}
    (out / "model_card.json").write_text(json.dumps(card, indent=1))
    (reports / "metrics.json").write_text(json.dumps(M, indent=1))
    try:
        make_report(M, D, P, nut, pca, reports, predict_nut)
    except Exception as e:                                                # plots are optional
        print("report/plots skipped:", e)
    size = (out / "feedsense_models.json").stat().st_size / 1024
    print(f"done in {time.time() - t0:.0f}s; models.json {size:.0f} kB")
    return M


def make_report(M, D, P, nut, pca, reports, predict_nut):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    te, pm = D["test"], D["test"]["cls"] == 0
    pr = predict_nut(P["test"])
    fig, ax = plt.subplots(2, 4, figsize=(17, 7.5))
    for a, t in zip(ax.ravel(), ["moisture", "cp", "ndf", "adf", "ash", "ee", "me"]):
        a.scatter(te["lab_" + t][pm], pr[t][pm], s=5, alpha=.5)
        lo, hi = te["lab_" + t][pm].min(), te["lab_" + t][pm].max()
        a.plot([lo, hi], [lo, hi], "k--", lw=1)
        m = M["nutrient_test_pure"][t]
        a.set_title(f"{t}: R2={m['r2']:.3f}  RMSEP={m['rmsep']:.2f}  RPD={m['rpd']:.1f}", fontsize=9)
        a.set_xlabel("lab value"); a.set_ylabel("NIR prediction")
    ax.ravel()[-1].plot(WAVELENGTHS, np.array(nut["coef"]["cp_af"]), color="C2"); ax.ravel()[-1].set_title("PLS regression vector (crude protein, as-fed)", fontsize=9); ax.ravel()[-1].set_xlabel("wavelength (nm)")
    fig.tight_layout(); fig.savefig(reports / "nutrient_predictions.png", dpi=110); plt.close(fig)
    cm = np.array(M["adulteration"]["confusion"])
    fig, ax = plt.subplots(1, 3, figsize=(15, 4))
    ax[0].imshow(cm / cm.sum(1, keepdims=True), cmap="Greens", vmin=0, vmax=1)
    for i in range(4):
        for j in range(4):
            ax[0].text(j, i, cm[i, j], ha="center", va="center")
    ax[0].set_xticks(range(4)); ax[0].set_xticklabels(ADULT_CLASSES); ax[0].set_yticks(range(4)); ax[0].set_yticklabels(ADULT_CLASSES); ax[0].set_title("Adulteration classifier (test lots)"); ax[0].set_xlabel("predicted"); ax[0].set_ylabel("true")
    for a, n in zip(ax[1:], ("urea", "sand")):
        rows = M["detection_by_level"][n]
        a.bar([r["range"] for r in rows], [r["flagged"] for r in rows], color="C1" if n == "urea" else "C3")
        a.axhline(0.9, color="k", ls="--", lw=1); a.set_ylim(0, 1.05); a.set_title(f"{n}: share flagged as adulterated, by level"); a.tick_params(axis="x", rotation=30)
    fig.tight_layout(); fig.savefig(reports / "adulteration.png", dpi=110); plt.close(fig)
    nb = M["nutrient_test_pure"]
    lines = ["# FeedSense evaluation (SIMULATED data)", "", "> All numbers below come from simulated spectra and lab values. They show that the pipeline works and how to evaluate it; they are NOT the accuracy you will get on real feed. Re-train and re-evaluate with real data before any farmer-facing claim.", "",
             "## Nutrient prediction (PLS regression, held-out lots, genuine feed)", "", "| Target | RMSEP | R2 | RPD | bias | PLS comps | Ridge RMSEP | PCA+GBM RMSEP |", "|---|---|---|---|---|---|---|---|"]
    for t in TARGETS:
        m, b = nb[t], M["nutrient_baselines"][t]
        lines.append(f"| {t} | {m['rmsep']:.2f} | {m['r2']:.3f} | {m['rpd']:.1f} | {m['bias']:+.2f} | {m['n_components']} | {b['ridge_rmsep']:.2f} | {b['pca_hgb_rmsep']:.2f} |")
    a = M["adulteration"]
    lines += ["", "RPD = SD of reference values / RMSEP (> 3 is usually regarded as adequate for screening, > 5 for quality control).", "", "## Adulteration detection (RandomForest on pre-processed spectrum + PCA scores + Q/T2 + feed type)", "",
              f"* Accuracy {a['accuracy']:.3f}, macro-F1 {a['macro_f1']:.3f}; any-adulteration recall {a['any_adulteration']['recall']:.3f}, false-positive rate {a['any_adulteration']['false_positive_rate']:.3f}",
              f"* Baseline logistic regression on PCA scores: accuracy {a['baseline_logreg_on_pca_scores_accuracy']:.3f}",
              f"* Detection limit (smallest level bin with >= 90% flagged): urea {M['detection_limit_90pct_recall']['urea']}%, sand {M['detection_limit_90pct_recall']['sand']}%", "",
              "| Class | Precision | Recall | n |", "|---|---|---|---|"]
    lines += [f"| {c} | {v['precision']:.3f} | {v['recall']:.3f} | {v['support']} |" for c, v in a["per_class"].items()]
    rp = M["realistic_prevalence_10pct"]
    lines += ["", f"At a realistic 10% adulteration prevalence (n={rp['n']}): recall {rp['recall']:.2f}, false-positive rate {rp['false_positive_rate']:.3f}, **positive predictive value {rp['positive_predictive_value']:.2f}** - "
              "i.e. a 'suspected adulteration' alert is right about that share of the time, which is why the app words it as a screening result and asks for a confirmatory test."]
    o = M["outlier"]
    lines += ["", f"Spectral outlier flag (PCA Q / T2 at the 99th percentile of valid pure lots): false positives {o['false_positive_rate_pure_test']:.3f}; detection rate urea {o['detection_rate']['urea']:.2f}, sand {o['detection_rate']['sand']:.2f}, both {o['detection_rate']['both']:.2f}.", "",
              "## Effect of adulteration on the nutrient estimate (bias vs lab value of the genuine feed)", "", "| Sample class | CP bias | ash bias | moisture bias |", "|---|---|---|---|"]
    lines += [f"| {k} | {v['cp']['bias']:+.2f} | {v['ash']['bias']:+.2f} | {v['moisture']['bias']:+.2f} |" for k, v in M["nutrient_on_adulterated"].items()]
    d = M["device_shift"]
    lines += ["", "## Second instrument (calibration transfer)", "", "Models trained on device A were applied to simulated device B (wavelength shift 1.6 nm, gain, extra noise). Slope/bias correction from 24 reference samples:", "",
              "| Target | RMSEP before | RMSEP after | R2 before | R2 after |", "|---|---|---|---|---|"]
    lines += [f"| {t} | {d['nutrient_before'][t]['rmsep']:.2f} | {d['nutrient_after_slope_bias'][t]['rmsep']:.2f} | {d['nutrient_before'][t]['r2']:.3f} | {d['nutrient_after_slope_bias'][t]['r2']:.3f} |" for t in TARGETS]
    lines += ["", f"Adulteration accuracy on device B without any correction: {d['adulteration_accuracy_device_b']:.3f}; outlier-flag rate on pure device-B samples: {d['outlier_flag_rate_pure_device_b']:.3f}.", "",
              "## Vision (mould / spoilage)", "", f"Synthetic-only accuracy {M['vision_synthetic_only']['accuracy']:.3f}. {M['vision_synthetic_only']['warning']}.", "",
              "Plots: `nutrient_predictions.png`, `adulteration.png`."]
    (reports / "evaluation.md").write_text("\n".join(lines))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="models")
    ap.add_argument("--reports", default="reports")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    main(a.out, a.reports, a.seed)
