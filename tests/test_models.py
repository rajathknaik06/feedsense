"""Model quality gates (on freshly simulated data) + export consistency. These guard against regressions; they are NOT real-world accuracy claims."""
import json
from pathlib import Path

import numpy as np
import pytest

from feedsense.config import FEED_TYPES, N_CHANNELS
from feedsense.engine import Engine
from feedsense.simulator import simulate
from feedsense.spectra import preprocess, snv

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def engine():
    return Engine()


@pytest.fixture(scope="module")
def data():
    return simulate(120, 3, seed=31337, p_adult=0.0)


def test_simulator_shapes_and_ranges(data):
    assert data["X"].shape[1] == N_CHANNELS
    assert set(np.unique(data["feed_type"])) <= set(FEED_TYPES)
    assert data["moisture"].min() >= 5 and data["cp"].min() >= 2 and (data["adf"] < data["ndf"]).all()


def test_snv_properties():
    X = np.random.default_rng(0).normal(0.5, 0.2, (5, N_CHANNELS))
    Z = snv(X)
    assert np.allclose(Z.mean(axis=1), 0, atol=1e-9) and np.allclose(Z.std(axis=1), 1, atol=1e-6)
    assert preprocess(X).shape == X.shape


def test_nutrient_accuracy_gates_on_pure_samples(engine, data):
    res = [engine.analyze(data["X"][i], data["feed_type"][i])["nutrients"] for i in range(len(data["X"]))]
    for t, max_rmse in (("moisture", 3.5), ("cp", 3.0), ("ndf", 5.5), ("me", 0.9)):
        p = np.array([r[t] for r in res])
        rmse = float(np.sqrt(np.mean((p - data["lab_" + t]) ** 2)))
        assert rmse < max_rmse, f"{t} RMSE {rmse:.2f} >= {max_rmse}"
    sd = np.std(data["lab_cp"])
    assert np.corrcoef([r["cp"] for r in res], data["lab_cp"])[0, 1] > 0.9 and sd > 3


def test_adulteration_detection_gates():
    d = simulate(150, 3, seed=777, p_adult=0.6)
    e = Engine()
    pred = [e.analyze(d["X"][i], d["feed_type"][i])["adulteration"] for i in range(len(d["X"]))]
    flagged = np.array([p["level"] != "none" for p in pred])
    truth = d["cls"] > 0
    assert flagged[truth].mean() > 0.7, "recall too low"
    assert flagged[~truth].mean() < 0.15, "false-positive rate too high"
    urea = (d["cls"] == 1) & (d["urea"] > 2.5)
    assert np.mean([pred[i]["predicted"] in ("urea", "both") for i in np.where(urea)[0]]) > 0.85, "urea >2.5% should be caught"


def test_unusual_spectrum_is_flagged_as_outlier(engine):
    rng = np.random.default_rng(0)
    r = engine.analyze(0.4 + 0.3 * np.sin(np.linspace(0, 40, N_CHANNELS)) + rng.normal(0, 0.05, N_CHANNELS), "cattle_feed")
    assert r["outlier"]["flag"] and not r["reliable"]


def test_scan_quality_checks(engine):
    x = simulate(1, 1, seed=1, adulterate=False)["X"][0]
    assert engine.analyze(x, "cattle_feed")["quality"]["ok"]
    assert "saturated" in engine.analyze(x * 5, "cattle_feed")["quality"]["issues"]
    noisy = x + np.random.default_rng(1).normal(0, 0.05, N_CHANNELS)
    assert "noisy" in engine.analyze(noisy, "cattle_feed")["quality"]["issues"]


def test_input_validation(engine):
    with pytest.raises(ValueError):
        engine.analyze(np.zeros(10), "cattle_feed")
    with pytest.raises(ValueError):
        engine.analyze(np.zeros(N_CHANNELS), "not_a_feed")


def test_model_files_are_consistent():
    m = json.loads((ROOT / "models" / "feedsense_models.json").read_text())
    assert len(m["wavelengths"]) == N_CHANNELS and m["feed_types"] == FEED_TYPES
    assert all(len(v) == N_CHANNELS for v in m["nutrient"]["coef"].values())
    assert len(m["adulteration"]["trees"]) >= 50
    card = json.loads((ROOT / "models" / "model_card.json").read_text())
    assert "SIMULATED" in card["data_provenance"]
    assert card["metrics"]["export_check"]["class_agreement"] > 0.995


def test_engine_is_fast(engine, data):
    import time
    t = time.time()
    for i in range(50):
        engine.analyze(data["X"][i], data["feed_type"][i])
    assert (time.time() - t) / 50 < 0.05
