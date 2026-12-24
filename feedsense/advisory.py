"""Facts -> advisories. Rules live in data/advisory_rules.json and are interpreted identically in Python (here) and JavaScript (web/engine.js)."""
import json
from pathlib import Path

from .config import SILAGE_TYPES

DATA = Path(__file__).parent / "data"
RULES = json.loads((DATA / "advisory_rules.json").read_text())
TARGETS = json.loads((DATA / "feed_targets.json").read_text())
CATALOG_DIR = Path(__file__).parent / "i18n"
LANGS = ["en", "hi", "kn", "ta", "te"]
SEV = {s: i for i, s in enumerate(RULES["severity_order"])}


def load_catalog(lang):
    base = json.loads((CATALOG_DIR / "en.json").read_text())
    if lang != "en" and (CATALOG_DIR / f"{lang}.json").exists():
        base.update(json.loads((CATALOG_DIR / f"{lang}.json").read_text()))
    return base


def _isnull(v):
    return v is None


def check(cond, facts):
    if "all" in cond:
        return all(check(c, facts) for c in cond["all"])
    if "any" in cond:
        return any(check(c, facts) for c in cond["any"])
    v = facts.get(cond["fact"])
    op = cond["op"]
    if op == "exists":
        return (not _isnull(v)) == cond.get("value", True)
    if _isnull(v):
        return False
    ref = facts.get(cond["ref"]) if "ref" in cond else cond.get("value")
    if "ref" in cond and _isnull(ref):
        return False
    return {"lt": lambda: v < ref, "lte": lambda: v <= ref, "gt": lambda: v > ref, "gte": lambda: v >= ref, "eq": lambda: v == ref,
            "ne": lambda: v != ref, "in": lambda: v in ref}[op]()


def fmt(v, dec):
    return f"{v:.{dec}f}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)


def supplements(cp, cp_min, limit=2, max_share=0.35):
    """Pearson-square mixing (dry-matter basis): fraction x of a supplement with crude protein cp_s such that x*cp_s + (1-x)*cp = cp_min."""
    out = []
    for s in TARGETS["supplements"]:
        if s["cp"] > cp_min > cp:
            x = (cp_min - cp) / (s["cp"] - cp)
            if x <= max_share:
                out.append({"key": s["key"], "supp_kg": round(100 * x), "feed_kg": round(100 * (1 - x))})
    return sorted(out, key=lambda r: r["supp_kg"])[:limit]


def build_facts(feed_type, analysis=None, silage=None, storage=None, vision=None, strip=None, manual=None):
    """Collect everything known about a test into one flat dict of facts."""
    f = {"feed_type": feed_type, "is_silage": feed_type in SILAGE_TYPES, "has_any": True}
    f.update({k: v for k, v in TARGETS["feeds"].get(feed_type, {}).items()})
    f["is_wet_feed"] = feed_type in ("green_fodder",)
    f["store_moist_max"] = 14 if (f["is_silage"] or f["is_wet_feed"]) else f.get("moist_max", 14)     # dry-feed storage limit (wet feeds are not stored dry)
    f["urea_strip_positive"] = bool(manual and manual.get("urea_strip") is True)
    f["urea_strip_negative"] = bool(manual and manual.get("urea_strip") is False)
    f["sediment_limit"] = TARGETS["sediment_limit_pct"]
    n_issues = 0
    f["has_spectrum"] = analysis is not None
    if analysis:
        n = analysis["nutrients"]
        f.update({k: n[k] for k in ("moisture", "dry_matter", "cp", "ndf", "adf", "ash", "ee", "me")})
        a = analysis["adulteration"]
        f.update({"adult_level": a["level"], "adult_type": a["predicted"], "urea_pct": a["urea_pct"], "sand_pct": a["sand_pct"], "p_adult": a["p_adulterated"],
                  "outlier_flag": analysis["outlier"]["flag"], "reliable": analysis["reliable"],
                  "q_saturated": "saturated" in analysis["quality"]["issues"], "q_noisy": "noisy" in analysis["quality"]["issues"]})
        n_issues += int(a["level"] != "none") + int(analysis["outlier"]["flag"]) + len(analysis["quality"]["issues"])
        if f["cp"] is not None and f.get("cp_min") is not None:
            n_issues += int(f["cp"] < f["cp_min"] or f["ndf"] > f["ndf_max"] or f["ash"] > f["ash_max"] or f["me"] < f["me_min"])
            if not f["is_silage"] and not f["is_wet_feed"]:
                n_issues += int(f["moisture"] > f["moist_max"])
    if silage:
        f.update({"silage_grade": silage["grade"], "silage_score": silage["score"], "silage_dm": silage.get("dm"), "ph": silage.get("ph"), "temp_rise": silage.get("temp_rise_c")})
        for fl in ("ph_high", "too_wet", "too_dry", "heating", "butyric", "ammonia", "yeast", "slimy"):
            f["sil_" + fl] = fl in silage["findings"]
        n_issues += int(silage["grade"] != "good")
    if storage:
        f.update({"storage_level": storage["level"], "humidity": storage.get("humidity"), "temp": storage.get("temp")})
        n_issues += int(storage["level"] != "low")
    if vision:
        f.update({"vision_class": vision["class"], "mould_pct": vision["mould_pct"]})
        n_issues += int(vision["class"] != "ok")
    if strip:
        f["strip_result"] = strip["result"]
        n_issues += int(strip["result"] != "negative")
    for k in ("sediment_pct", "urea_strip"):
        if manual and manual.get(k) is not None:
            f[k] = manual[k]
    n_issues += int(f.get("sediment_pct") is not None and f["sediment_pct"] > f["sediment_limit"]) + int(f.get("urea_strip") is True)
    f["n_issues"] = n_issues
    return f


def advise(facts, lang="en"):
    cat = load_catalog(lang)
    out = []
    for i, r in enumerate(RULES["rules"]):
        if not check(r["when"], facts):
            continue
        params = {}
        for name, spec in r.get("params", {}).items():
            fact, dec = spec.split(":")
            params[name] = fmt(facts.get(fact), int(dec))
        item = {"id": r["id"], "severity": r["severity"], "msg": r["msg"], "params": params, "order": i}
        if r.get("supplement"):
            item["supplements"] = supplements(facts["cp"], facts["cp_min"])
        out.append(item)
    out.sort(key=lambda a: (SEV[a["severity"]] if a["id"] != "disclaimer" else 99, a["order"]))
    for a in out:
        a["text"] = cat[a["msg"]].format(**a["params"])
        for s in a.get("supplements", []):
            s["text"] = cat["adv.supplement"].format(supp_kg=s["supp_kg"], feed_kg=s["feed_kg"], supp_name=cat["supp." + s["key"]])
        a["severity_label"] = cat["sev." + a["severity"]]
    return out
