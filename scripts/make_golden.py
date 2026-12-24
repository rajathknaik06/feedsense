"""Create tests/golden.json: inputs + the Python engine's outputs, used by tests_js/parity.test.mjs to prove the phone (JavaScript) engine matches the server (Python)."""
import base64
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from feedsense import vision  # noqa: E402
from feedsense.service import analyze_payload  # noqa: E402
from feedsense.simulator import simulate  # noqa: E402
from feedsense.strip import read_strip, synth_strip  # noqa: E402

LANGS = ["en", "hi", "kn", "ta", "te"]


def conv(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))


def main():
    d = simulate(400, 3, seed=4242, p_adult=0.55)
    rng = np.random.default_rng(1)
    cases, used = [], set()
    want = [(ft, cls) for ft in ("cattle_feed", "wheat_bran", "mustard_cake", "maize_silage", "grass_silage", "paddy_straw", "green_fodder", "cottonseed_cake", "maize_grain")
            for cls in (0, 1, 2, 3)]
    for n, (ft, cls) in enumerate(want):
        idx = [i for i in range(len(d["X"])) if d["feed_type"][i] == ft and d["cls"][i] == cls and i not in used]
        if not idx:
            continue
        i = idx[0]
        used.add(i)
        p = {"feed_type": ft, "spectrum": [float(v) for v in d["X"][i]], "lang": LANGS[n % 5]}
        if n % 3 == 0:
            p["silage"] = {"ph": float(rng.choice([3.9, 4.25, 4.9, 5.3])), "temp_rise_c": float(rng.choice([0, 5, 9])), "butyric": bool(n % 2), "mould": bool(n % 7 == 0)}
        if n % 4 == 1:
            p["storage"] = {"temp_c": float(rng.choice([18, 27, 31])), "humidity_pct": float(rng.choice([55, 72, 85])), "storage_days": float(rng.choice([5, 45, 90]))}
        if n % 5 == 2:
            p["sediment_pct"] = float(rng.choice([0.5, 1.5, 3.25]))
        if n % 6 == 3:
            p["urea_strip"] = bool(rng.integers(2))
        if n % 7 == 4:
            p["strip"] = {"result": str(rng.choice(["negative", "positive", "inconclusive", "invalid"]))}
        if n % 5 == 3:
            p["vision"] = {"class": str(rng.choice(["ok", "mould", "spoiled"])), "mould_pct": float(rng.choice([0.2, 1.7, 8.5]))}
        cases.append({"payload": p, "expected": analyze_payload(p)})
    # extra: advisory-only payloads (no spectrum), reflectance input, and a noisy / saturated scan
    extra = [{"feed_type": "maize_silage", "silage": {"ph": 5.4, "dm": 20, "temp_rise_c": 9, "butyric": True, "slimy": True, "yeast": True, "ammonia": True}, "lang": "hi"},
             {"feed_type": "cattle_feed", "storage": {"temp_c": 30, "humidity_pct": 90, "feed_moisture_pct": 15, "storage_days": 80}, "vision": {"class": "mould", "mould_pct": 6.0}, "lang": "te"},
             {"feed_type": "cattle_feed", "spectrum": [float(10 ** (-v)) for v in d["X"][0] * 0 + 0.3], "spectrum_type": "reflectance", "lang": "en"},
             {"feed_type": "wheat_bran", "spectrum": [float(v * 4) for v in d["X"][5]], "lang": "ta"},
             {"feed_type": "wheat_bran", "spectrum": [float(v) for v in d["X"][7]], "transfer": {"cp": [0.97, 0.4], "moisture": [1.02, -0.3]}, "lang": "kn"}]
    for p in extra:
        cases.append({"payload": p, "expected": analyze_payload(p)})
    # vision golden images
    vis = []
    for k in ("ok", "mould", "spoiled", "ok", "mould", "spoiled"):
        img = vision.synth_image(k, np.random.default_rng(len(vis) + 100))
        vis.append({"rgb_b64": base64.b64encode(img.tobytes()).decode(), "features": vision.features_from_rgb(img).tolist(), "kind": k})
    models = json.loads((ROOT / "models" / "feedsense_models.json").read_text())
    for v in vis:
        v["predicted"] = vision.predict_vision(models["vision"], np.array(v["features"]))
    strips = [{"t": t, "c": c, "result": read_strip(synth_strip(t, c))} for t, c in ((1, 1), (0.5, 1), (0.05, 1), (1, 0))]
    out = ROOT / "tests" / "golden.json"
    out.write_text(json.dumps({"cases": cases, "vision": vis, "strips": strips}, default=conv))
    print("wrote", out, len(cases), "cases,", len(vis), "images,", round(out.stat().st_size / 1024), "kB")


if __name__ == "__main__":
    main()
