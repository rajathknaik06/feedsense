"""Rule-based silage fermentation / spoilage assessment from pH, dry matter, heating and smell/appearance flags."""
import json
from pathlib import Path

RULES = json.loads((Path(__file__).parent / "data" / "silage_rules.json").read_text())
FLAGS = ("butyric", "ammonia", "yeast", "slimy", "mould")


def assess(silage_type, ph=None, dm=None, temp_rise_c=None, **flags):
    r, pen = RULES, RULES["penalties"]
    score, found = 100, []
    lo, hi = r["ph_ideal"].get(silage_type, r["ph_ideal"]["grass_silage"])
    if ph is not None:
        if ph > r["ph_poor_above"]:
            score -= pen["ph_poor"]; found.append("ph_high")
        elif ph > hi + 0.2:
            score -= pen["ph_slightly_high"]; found.append("ph_high")
    dlo, dhi = r["dm_ideal"].get(silage_type, r["dm_ideal"]["grass_silage"])
    if dm is not None:
        if dm < dlo - 2:
            score -= pen["too_wet"]; found.append("too_wet")
        elif dm > dhi + 2:
            score -= pen["too_dry"]; found.append("too_dry")
    if temp_rise_c is not None:
        if temp_rise_c >= r["temp_rise_severe_c"]:
            score -= pen["heating_severe"]; found.append("heating")
        elif temp_rise_c >= r["temp_rise_warn_c"]:
            score -= pen["heating"]; found.append("heating")
    for f in FLAGS:
        if flags.get(f):
            score -= pen[f]; found.append(f)
    score = max(0, min(100, score))
    grade = next(g for thr, g in r["grades"] if score >= thr)
    if flags.get("mould") or flags.get("slimy"):
        grade = "unsafe" if score < 60 else "poor"
    return {"score": score, "grade": grade, "findings": found, "ideal_ph": [lo, hi], "ideal_dm": [dlo, dhi]}
