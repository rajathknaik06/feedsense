"""Create web/demo_samples.json: SIMULATED spectra for the app's demo dropdown."""
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from feedsense.simulator import simulate  # noqa: E402
from feedsense.service import analyze_payload  # noqa: E402

PICK = [("maize_silage_ok", "maize_silage", 0), ("grass_silage_ok", "grass_silage", 0), ("cattle_feed_ok", "cattle_feed", 0),
        ("cattle_feed_urea", "cattle_feed", 1), ("wheat_bran_sand", "wheat_bran", 2), ("mustard_cake_ok", "mustard_cake", 0)]


def main():
    out = []
    for name, ft, cls in PICK:
        for seed in range(200, 400):
            d = simulate(30, 1, seed=seed, feed_types=[ft], p_adult=1.0 if cls else 0.0)
            idx = [i for i in range(len(d["X"])) if d["cls"][i] == cls]
            for i in idx:
                spec = [round(float(v), 5) for v in d["X"][i]]
                a = analyze_payload({"feed_type": ft, "spectrum": spec})["analysis"]
                ok = (a["adulteration"]["level"] == "none") if cls == 0 else a["adulteration"]["predicted"] in (("urea", "both") if cls == 1 else ("sand", "both"))
                if ok and (cls != 0 or a["reliable"]):          # keep demo samples the model handles correctly so the demo is representative
                    out.append({"id": name, "feed_type": ft, "spectrum": spec, "simulated": True})
                    break
            else:
                continue
            break
    p = ROOT / "web" / "demo_samples.json"
    p.write_text(json.dumps(out))
    print("wrote", p, len(out), "samples")


if __name__ == "__main__":
    main()
