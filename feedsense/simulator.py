"""Synthetic NIR spectra + 'lab values' for dairy feeds.

IMPORTANT: this is a *simulator* built from approximate NIR band positions (water ~970/1190/1450 nm, protein N-H ~1510 nm, cellulose O-H ~1490 nm,
fat C-H ~1210 nm, urea N-H ~1478 nm ...). It exists so the complete ML pipeline (training, evaluation, export, app) can be built and tested without a
spectrometer or a lab. Accuracy figures obtained on simulated data say NOTHING about accuracy on real feed - re-train on real spectra with the same code.
"""
import numpy as np
from scipy.ndimage import gaussian_filter1d
from .config import ADULT_CLASSES, FEED_TYPES, TARGETS, WAVELENGTHS

# DM-basis priors: (mean, sd) for CP, NDF, ADF, EE, ash and as-fed moisture
FEED_PRIORS = {
    "maize_silage":    dict(m=(68, 4), cp=(8, 1.0), ndf=(45, 4), adf=(26, 3), ee=(3.0, .5), ash=(4.5, .8)),
    "grass_silage":    dict(m=(72, 4), cp=(10, 2.0), ndf=(62, 4), adf=(38, 3), ee=(2.5, .5), ash=(10, 1.5)),
    "green_fodder":    dict(m=(80, 3), cp=(20, 3.0), ndf=(38, 4), adf=(28, 3), ee=(3.0, .5), ash=(11, 1.5)),
    "paddy_straw":     dict(m=(10, 2), cp=(4, 0.8), ndf=(72, 3), adf=(46, 3), ee=(1.2, .3), ash=(14, 2)),
    "wheat_bran":      dict(m=(11, 1.5), cp=(15.5, 1.5), ndf=(42, 4), adf=(12, 2), ee=(4.0, .6), ash=(5.5, .8)),
    "cottonseed_cake": dict(m=(10, 1), cp=(28, 3), ndf=(38, 4), adf=(28, 3), ee=(8, 1), ash=(6, .8)),
    "mustard_cake":    dict(m=(9, 1), cp=(34, 3), ndf=(25, 3), adf=(17, 2), ee=(8, 1), ash=(8, 1)),
    "cattle_feed":     dict(m=(10, 1.5), cp=(21, 2.5), ndf=(28, 4), adf=(14, 2), ee=(4, .7), ash=(9, 1.2)),
    "maize_grain":     dict(m=(12, 1), cp=(9, 0.9), ndf=(12, 2), adf=(3, .8), ee=(4, .5), ash=(1.5, .3)),
}
LAB_SD = dict(moisture=0.3, cp=0.35, ndf=1.0, adf=0.8, ash=0.3, ee=0.25, me=0.15)     # laboratory reference error added to targets

# Gaussian absorption bands: (centre nm, width nm, relative height) per component and an overall scale (absorbance per unit mass fraction)
BANDS = {
    "water":   ([(970, 18, .12), (1190, 25, .25), (1450, 30, 1.0)], 1.9),
    "protein": ([(1020, 20, .15), (1510, 28, .55), (1680, 25, .25)], 2.2),
    "fibre":   ([(1100, 40, .1), (1200, 30, .30), (1490, 32, .45), (1580, 30, .20)], 1.6),
    "nfc":     ([(1170, 28, .25), (1460, 35, .40), (1000, 25, .1)], 1.5),
    "fat":     ([(1160, 14, .2), (1210, 14, .5), (1390, 16, .3), (1690, 18, .35)], 3.0),
    "urea":    ([(1005, 12, .3), (1478, 14, 1.0), (1550, 14, .5)], 6.0),
}


def _band(centres, wl=WAVELENGTHS):
    return sum(h * np.exp(-0.5 * ((wl - c) / w) ** 2) for c, w, h in centres)


COMP = {k: _band(v[0]) * v[1] for k, v in BANDS.items()}


def me_equation(ndf, ash, ee):
    """Illustrative ME (MJ/kg DM). Replace with the lab-derived equation (ME / NEl) you trust."""
    return 14.8 - 0.10 * ndf - 0.04 * ash + 0.12 * ee


def _smooth_lot_vectors(rng, k=3):
    return np.stack([gaussian_filter1d(rng.normal(size=len(WAVELENGTHS)), 8) * 6 for _ in range(k)])


def apply_device(A, device, rng):
    """Device B: wavelength shift, gain, extra noise and baseline ripple (used to test calibration transfer)."""
    if device == "A":
        return A
    wl_shift = 1.6
    A = np.stack([np.interp(WAVELENGTHS, WAVELENGTHS + wl_shift, a) for a in A])
    ripple = 0.012 * np.sin(2 * np.pi * (WAVELENGTHS - 900) / 380 + rng.uniform(0, 6.28, (len(A), 1)))
    return 0.95 * A + 0.01 + ripple + rng.normal(0, 0.003, A.shape)


def simulate(n_lots, per_lot=5, seed=0, adulterate=True, device="A", feed_types=None, p_adult=0.35, silage_extra=True):
    """Returns dict: X (n,128 absorbance), y_<target> (lab values of the *genuine feed*), urea, sand (% of mix), cls (0..3), lot, feed_type, truth fields."""
    rng = np.random.default_rng(seed)
    feeds = feed_types or FEED_TYPES
    rows, X = [], []
    for lot in range(n_lots):
        ft = feeds[rng.integers(len(feeds))]
        pr = FEED_PRIORS[ft]
        lot_vec = _smooth_lot_vectors(rng)
        lot_amp = rng.normal(0, 0.006, 3)        # unmodelled lot-to-lot spectral variation (variety, particle size, ...)
        lot_shift = {k: rng.normal(0, 0.35 * pr[k][1]) for k in ("m", "cp", "ndf", "ee", "ash")}      # lot-level composition drift
        for _ in range(per_lot):
            m = float(np.clip(rng.normal(pr["m"][0] + lot_shift["m"], pr["m"][1] * 0.8), 5, 88))
            cp = float(np.clip(rng.normal(pr["cp"][0] + lot_shift["cp"], pr["cp"][1] * 0.8), 2, 45))
            ndf = float(np.clip(rng.normal(pr["ndf"][0] + lot_shift["ndf"], pr["ndf"][1] * 0.8), 8, 80))
            adf = float(np.clip(rng.normal(pr["adf"][0] + 0.55 * (ndf - pr["ndf"][0]), pr["adf"][1] * 0.6), 2, ndf - 2))
            ee = float(np.clip(rng.normal(pr["ee"][0] + lot_shift["ee"], pr["ee"][1] * 0.8), 0.5, 14))
            ash = float(np.clip(rng.normal(pr["ash"][0] + lot_shift["ash"], pr["ash"][1] * 0.8), 0.8, 22))
            nfc = 100 - cp - ndf - ee - ash
            if nfc < 2:                                     # keep composition feasible
                ndf = max(8, ndf + nfc - 2)
                nfc = 100 - cp - ndf - ee - ash
            dm = 100 - m
            u = s = 0.0
            cls = 0
            if adulterate and rng.random() < p_adult:
                cls = int(rng.choice([1, 2, 3], p=[.35, .35, .30]))
                if cls in (1, 3):
                    u = float(rng.uniform(0.5, 6.0))
                if cls in (2, 3):
                    s = float(rng.uniform(2.0, 20.0))
            pure = 1 - (u + s) / 100.0
            frac = lambda x: pure * dm / 100.0 * x / 100.0              # as-fed mass fraction of a DM-basis component
            w = dict(water=pure * m / 100.0, protein=frac(cp), fibre=frac(ndf), nfc=frac(nfc), fat=frac(ee), urea=u / 100.0)
            A = sum(w[k] * COMP[k] for k in w)
            mult = rng.normal(1.0, 0.08)
            offset = rng.normal(0.25, 0.05) + 0.012 * s                   # sand makes the surface brighter / more scattering
            slope = rng.normal(0, 0.05) * (WAVELENGTHS - 1300) / 400
            lotpart = (lot_amp[:, None] * lot_vec).sum(axis=0)
            spec = mult * A + offset + slope + lotpart + rng.normal(0, 0.002, A.shape)
            rows.append(dict(lot=lot, feed_type=ft, urea=u, sand=s, cls=cls, moisture=m, cp=cp, ndf=ndf, adf=adf, ash=ash, ee=ee, me=me_equation(ndf, ash, ee),
                             ))
            X.append(spec)
    X = apply_device(np.array(X), device, rng)
    out = {k: np.array([r[k] for r in rows]) for k in ("lot", "urea", "sand", "cls", *TARGETS)}
    out["feed_type"] = np.array([r["feed_type"] for r in rows])
    out["X"] = X
    # lab reference error on the targets
    for t in TARGETS:
        out["lab_" + t] = out[t] + rng.normal(0, LAB_SD[t], len(rows))
    out["class_name"] = np.array([ADULT_CLASSES[c] for c in out["cls"]])
    return out


def subset(d, mask):
    return {k: (v[mask] if isinstance(v, np.ndarray) and len(v) == len(d["X"]) else v) for k, v in d.items()}
