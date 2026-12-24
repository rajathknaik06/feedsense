"""Inference engine. Runs purely from models/feedsense_models.json (the SAME file the offline web app loads), so server and phone share one model."""
import json
from pathlib import Path

import numpy as np

from .config import FEED_TYPES
from .simulator import me_equation
from .spectra import preprocess

MODELS_PATH = Path(__file__).resolve().parent.parent / "models" / "feedsense_models.json"
AF = ["cp", "ndf", "adf", "ash", "ee"]


class Engine:
    def __init__(self, models=None):
        m = models or json.loads(Path(MODELS_PATH).read_text())
        self.m = m
        self.nut = {t: (np.array(m["nutrient"]["coef"][t]), float(m["nutrient"]["intercept"][t])) for t in m["nutrient"]["coef"]}
        self.out_pca = {k: np.array(v) for k, v in m["outlier"].items() if isinstance(v, list)}
        self.q_thr, self.t2_thr = m["outlier"]["q_thr"], m["outlier"]["t2_thr"]
        self.trees = m["adulteration"]["trees"]
        self.classes = m["adulteration"]["classes"]
        self.amt = {k: (np.array(v["coef"]), float(v["intercept"])) for k, v in m["amounts"].items()}
        self.clip = m["nutrient"]["clip"]
        self.version = m["version"]

    # ------------------------------------------------------------------ quality
    def quality(self, x):
        q = self.m["quality"]
        issues = []
        if not np.all(np.isfinite(x)):
            return {"ok": False, "issues": ["invalid_values"]}
        if x.max() > q["max_abs"]:
            issues.append("saturated")
        if x.min() < q["min_abs"]:
            issues.append("negative")
        noise = float(np.std(np.diff(x, n=2)) / np.sqrt(6))
        if noise > q["noise_thr"]:
            issues.append("noisy")
        return {"ok": not issues, "issues": issues, "noise": round(noise, 5)}

    # ------------------------------------------------------------------ models
    def _forest(self, f):
        f32 = np.float32(f).astype(float)                 # sklearn compares float32 features with float64 thresholds
        acc = np.zeros(len(self.classes))
        for t in self.trees:
            i = 0
            left, right, feat, thr = t["left"], t["right"], t["feat"], t["thr"]
            while left[i] != -1:
                i = left[i] if f32[feat[i]] <= thr[i] else right[i]
            acc += t["val"][i]
        return acc / len(self.trees)

    def analyze(self, absorbance, feed_type, transfer=None):
        x = np.asarray(absorbance, float)
        if x.shape != (len(self.m["wavelengths"]),):
            raise ValueError(f"expected {len(self.m['wavelengths'])} absorbance values")
        if feed_type not in FEED_TYPES:
            raise ValueError(f"unknown feed_type {feed_type}")
        quality = self.quality(x)
        pre = preprocess(x[None, :])[0]
        raw = {t: float(pre @ c + b) for t, (c, b) in self.nut.items()}
        dm = max(100 - raw["moisture"], 5.0)
        nut = {"moisture": raw["moisture"]}
        for t in AF:
            nut[t] = raw[t + "_af"] / dm * 100.0
        nut["me"] = me_equation(nut["ndf"], nut["ash"], nut["ee"])
        if transfer:                                       # optional slope/bias correction for a second instrument: {target: [slope, bias]}
            for t, (a, b) in transfer.items():
                if t in nut:
                    nut[t] = a * nut[t] + b
        for t, (lo, hi) in self.clip.items():
            nut[t] = float(min(max(nut[t], lo), hi))
        as_fed = {t: float(max(raw[t + "_af"], 0.0)) for t in AF}
        nut["dry_matter"] = 100 - nut["moisture"]
        # outlier statistics
        mean, comps, var = self.out_pca["mean"], self.out_pca["components"], self.out_pca["var"]
        scores = comps @ (pre - mean)
        resid = (pre - mean) - comps.T @ scores
        q = float(resid @ resid)
        t2 = float(np.sum(scores ** 2 / var))
        outlier = {"q": q, "t2": t2, "flag": bool(q > self.q_thr or t2 > self.t2_thr)}
        # adulteration classifier
        onehot = np.array([1.0 if f == feed_type else 0.0 for f in self.m["feed_types"]])
        feats = np.concatenate([pre, scores, [q, t2, x.mean(), x.std()], onehot])
        p = self._forest(feats)
        pred = self.classes[int(np.argmax(p))]
        p_adult = float(1 - p[0])
        level = "none" if pred == "pure" else "likely" if p_adult >= 0.65 else "suspected"
        amounts = {k: float(max(pre @ c + b, 0.0)) for k, (c, b) in self.amt.items()}
        adult = {"probabilities": {c: float(v) for c, v in zip(self.classes, p)}, "predicted": pred, "p_adulterated": p_adult, "level": level,
                 "urea_pct": amounts["urea"] if pred in ("urea", "both") else 0.0, "sand_pct": amounts["sand"] if pred in ("sand", "both") else 0.0}
        notes = []
        if outlier["flag"]:
            notes.append("outlier")
        if level != "none":
            notes.append("adulteration")
        if not quality["ok"]:
            notes.append("scan_quality")
        return {"version": self.version, "feed_type": feed_type, "quality": quality, "nutrients": nut, "as_fed": as_fed, "outlier": outlier,
                "adulteration": adult, "reliable": not notes, "reliability_notes": notes}
