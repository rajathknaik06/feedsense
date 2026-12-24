"""Spectral pre-processing shared by training, the Python engine and (re-implemented identically) the JavaScript engine."""
import numpy as np
from scipy.signal import savgol_coeffs
from .config import SG_DERIV, SG_POLY, SG_WINDOW


def sg_coeffs():
    # correlation coefficients (so that out[i] = sum_k c[k] * x[i + k - half])
    return savgol_coeffs(SG_WINDOW, SG_POLY, deriv=SG_DERIV, use=("dot")).astype(float)


def snv(X):
    X = np.atleast_2d(X)
    return (X - X.mean(axis=1, keepdims=True)) / (X.std(axis=1, keepdims=True) + 1e-12)


def sg_derivative(X):
    """Savitzky-Golay derivative with edge-replicated padding (easy to reproduce exactly in JavaScript)."""
    X = np.atleast_2d(X)
    c = sg_coeffs()
    half = len(c) // 2
    P = np.pad(X, ((0, 0), (half, half)), mode="edge")
    out = np.zeros_like(X, dtype=float)
    for k, ck in enumerate(c):
        out += ck * P[:, k:k + X.shape[1]]
    return out


def preprocess(X):
    """absorbance spectra (n, 128) -> SNV -> 1st derivative (n, 128)"""
    return sg_derivative(snv(X))


def reflectance_to_absorbance(R):
    return np.log10(1.0 / np.clip(np.asarray(R, float), 1e-4, None))
