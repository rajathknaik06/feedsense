"""Mould / spoilage screening from a phone photo of the feed surface.

Features are simple colour statistics computed on a 64x64 RGB image, defined identically in Python (here) and JavaScript (web/engine.js) so the app works offline.
The bundled classifier is trained on SYNTHETIC textures (no real labelled photos were available) - it is a working pipeline and a demo, not a validated detector.
To train on real photos:  python -m feedsense.vision train --data <folder with ok/ mould/ spoiled/ sub-folders> --out models/vision_real.json
"""
import json
import sys
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter

from .config import VISION_CLASSES

FEATURES = ["white_fuzz", "blue_green", "dark", "brown_wet", "mean_s", "mean_v", "std_v", "edges"]
SIZE = 64


def hsv_opencv(rgb):
    """RGB uint8 (h,w,3) -> H in [0,180), S,V in [0,255] (OpenCV convention) using float math reproducible in JS."""
    a = rgb.astype(float)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    v = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    d = v - mn
    s = np.where(v > 0, 255.0 * d / np.where(v > 0, v, 1), 0.0)
    dd = np.where(d > 0, d, 1)
    h = np.where(v == r, 60.0 * (g - b) / dd, np.where(v == g, 120.0 + 60.0 * (b - r) / dd, 240.0 + 60.0 * (r - g) / dd))
    h = np.where(d == 0, 0.0, h)
    h = np.where(h < 0, h + 360.0, h) / 2.0
    return h, s, v


def features_from_rgb(rgb):
    h, s, v = hsv_opencv(rgb)
    n = h.size
    white = np.sum((s < 45) & (v > 165)) / n
    bluegreen = np.sum((h >= 60) & (h <= 95) & (s >= 50) & (v >= 60)) / n
    dark = np.sum(v < 60) / n
    brown = np.sum((h >= 8) & (h <= 22) & (s >= 60) & (v >= 30) & (v <= 110)) / n
    gx = np.abs(np.diff(v, axis=1))[:-1, :]
    gy = np.abs(np.diff(v, axis=0))[:, :-1]
    edges = np.mean((gx + gy) > 40)
    return np.array([white, bluegreen, dark, brown, s.mean() / 255, v.mean() / 255, v.std() / 255, edges])


def load_resized(path):
    import cv2
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("unreadable image")
    return cv2.cvtColor(cv2.resize(img, (SIZE, SIZE), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)


# ----------------------------------------------------------------------------- synthetic training images
def _hsv_to_rgb(h, s, v):
    import colorsys
    r, g, b = colorsys.hsv_to_rgb((h * 2) / 360.0, s / 255.0, v / 255.0)
    return np.array([r, g, b]) * 255


def _texture(rng, base_rgb, jitter=18):
    t = gaussian_filter(rng.normal(0, 1, (SIZE, SIZE)), (0.6, 1.8))
    t = t / (t.std() + 1e-9)
    img = np.clip(base_rgb[None, None, :] + t[..., None] * jitter + rng.normal(0, 6, (SIZE, SIZE, 3)), 0, 255)
    return img


def _blobs(rng, img, color, n, rmin, rmax, soft=2.0, alpha=0.85):
    yy, xx = np.mgrid[0:SIZE, 0:SIZE]
    for _ in range(n):
        cx, cy, r = rng.uniform(0, SIZE), rng.uniform(0, SIZE), rng.uniform(rmin, rmax)
        m = np.clip(1 - np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / r, 0, 1) ** (1 / soft)
        m = gaussian_filter(m, 0.8) * alpha
        img = img * (1 - m[..., None]) + np.asarray(color)[None, None, :] * m[..., None]
    return img


def synth_image(kind, rng):
    base_kind = rng.choice(["silage", "hay", "pellet", "fresh"])
    hue, sat, val = {"silage": ((20, 38), (90, 160), (90, 170)), "hay": ((16, 26), (60, 110), (150, 210)),
                     "pellet": ((10, 18), (80, 140), (70, 130)), "fresh": ((38, 55), (120, 200), (110, 200))}[base_kind]
    base = _hsv_to_rgb(rng.uniform(*hue), rng.uniform(*sat), rng.uniform(*val))
    img = _texture(rng, base)
    if kind == "mould":
        for _ in range(rng.integers(1, 4)):
            col = _hsv_to_rgb(rng.uniform(75, 90), rng.uniform(60, 120), rng.uniform(110, 190)) if rng.random() < .5 else _hsv_to_rgb(rng.uniform(0, 40), rng.uniform(5, 30), rng.uniform(200, 245))
            img = _blobs(rng, img, col, rng.integers(2, 6), 5, 14)
    elif kind == "spoiled":
        col = _hsv_to_rgb(rng.uniform(8, 18), rng.uniform(80, 160), rng.uniform(25, 70))
        img = _blobs(rng, img, col, rng.integers(3, 8), 10, 24, alpha=0.9)
    else:                                         # healthy, with the occasional shadow / bright highlight as a hard negative
        if rng.random() < .3:
            img = img * rng.uniform(0.75, 1.0)
        if rng.random() < .2:
            img = _blobs(rng, img, [235, 235, 225], 1, 3, 6, alpha=0.5)
    return np.clip(img, 0, 255).astype(np.uint8)


def synth_dataset(n_per_class=300, seed=0):
    rng = np.random.default_rng(seed)
    X, y = [], []
    for ci, k in enumerate(VISION_CLASSES):
        for _ in range(n_per_class):
            X.append(features_from_rgb(synth_image(k, rng)))
            y.append(ci)
    return np.array(X), np.array(y)


# ----------------------------------------------------------------------------- model
def fit_logreg(X, y):
    from sklearn.linear_model import LogisticRegression
    mu, sd = X.mean(0), X.std(0) + 1e-9
    clf = LogisticRegression(C=5.0, max_iter=3000).fit((X - mu) / sd, y)
    return {"classes": VISION_CLASSES, "features": FEATURES, "mean": mu.tolist(), "std": sd.tolist(), "coef": clf.coef_.tolist(), "intercept": clf.intercept_.tolist()}, clf


def predict_vision(model, feats):
    z = (np.asarray(feats) - np.array(model["mean"])) / np.array(model["std"])
    logits = np.array(model["coef"]) @ z + np.array(model["intercept"])
    e = np.exp(logits - logits.max())
    p = e / e.sum()
    return {"class": model["classes"][int(p.argmax())], "probabilities": {c: float(x) for c, x in zip(model["classes"], p)},
            "mould_pct": float(100 * (feats[0] + feats[1])), "dark_pct": float(100 * feats[2])}


def analyze_rgb(model, rgb):
    f = features_from_rgb(rgb)
    out = predict_vision(model, f)
    out["features"] = dict(zip(FEATURES, [float(x) for x in f]))
    return out


def train_from_folder(folder, out):
    X, y = [], []
    for ci, k in enumerate(VISION_CLASSES):
        for p in sorted((Path(folder) / k).glob("*")):
            try:
                X.append(features_from_rgb(load_resized(p)))
                y.append(ci)
            except Exception:
                continue
    if len(set(y)) < 3:
        raise SystemExit("need images in all three folders: ok/ mould/ spoiled/")
    model, _ = fit_logreg(np.array(X), np.array(y))
    Path(out).write_text(json.dumps(model))
    print("trained on", len(y), "images ->", out)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "train":
        import argparse
        ap = argparse.ArgumentParser()
        ap.add_argument("cmd")
        ap.add_argument("--data", required=True)
        ap.add_argument("--out", default="models/vision_real.json")
        a = ap.parse_args()
        train_from_folder(a.data, a.out)
