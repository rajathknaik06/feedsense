"""Read a lateral-flow mycotoxin test strip (e.g. aflatoxin) from a phone photo.

Assumes a competitive-format strip photographed lengthwise and roughly cropped to the strip: a control (C) line in the far half (must always appear) and a test (T) line in the near half
whose intensity falls as toxin concentration rises (strong T = negative, faint / absent T = positive). Thresholds are kit-specific: calibrate them with the
kit's own known samples (see docs). The reader also reports when it cannot find a valid control line.
"""
import numpy as np
from scipy.signal import find_peaks

DEFAULTS = {"neg_ratio": 0.75, "pos_ratio": 0.35, "min_prominence": 6.0}


def read_strip(gray, control_side="right", thr=None):
    """gray: 2-D uint8 array (strip photographed horizontally). Returns dict(result, ratio, c, t, ...)."""
    thr = {**DEFAULTS, **(thr or {})}
    g = np.asarray(gray, float)
    h, w = g.shape
    band = g[int(h * 0.25):int(h * 0.75), :]
    prof = band.mean(axis=0)
    base = np.median(prof)
    dark = np.convolve(base - prof, np.ones(5) / 5, mode="same")          # lines are darker than the membrane
    peaks, props = find_peaks(dark, prominence=thr["min_prominence"], distance=max(4, w // 30))
    peaks = [p for p in peaks if w * 0.08 < p < w * 0.92]
    if not peaks:
        return {"result": "invalid", "reason": "no lines found", "ratio": None, "c": 0.0, "t": 0.0}
    far = (lambda p: p > w / 2) if control_side == "right" else (lambda p: p < w / 2)    # control line sits in the half furthest from the sample pad
    c_cands = [p for p in peaks if far(p)]
    if not c_cands:
        return {"result": "invalid", "reason": "control line missing", "ratio": None, "c": 0.0, "t": float(max(dark[p] for p in peaks))}
    c_idx = max(c_cands, key=lambda p: dark[p])
    c_int = float(dark[c_idx])
    t_int = float(max((dark[p] for p in peaks if not far(p)), default=0.0))
    ratio = t_int / c_int if c_int else 0.0
    result = "negative" if ratio >= thr["neg_ratio"] else "positive" if ratio <= thr["pos_ratio"] else "inconclusive"
    return {"result": result, "ratio": round(ratio, 3), "c": round(c_int, 2), "t": round(t_int, 2)}


def synth_strip(t_strength=1.0, c_strength=1.0, w=300, h=60, seed=0, control_side="right"):
    """Synthetic strip image for tests / demos: membrane + C line + T line scaled by t_strength."""
    rng = np.random.default_rng(seed)
    img = np.full((h, w), 225.0) + rng.normal(0, 2.0, (h, w))
    xs = np.arange(w)
    t_x, c_x = (110, 190) if control_side == "right" else (190, 110)
    for x0, s in ((t_x, t_strength), (c_x, c_strength)):
        img -= 70 * s * np.exp(-0.5 * ((xs - x0) / 3.0) ** 2)[None, :]
    return np.clip(img, 0, 255).astype(np.uint8)
