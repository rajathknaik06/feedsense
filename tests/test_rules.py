import json
import re
from pathlib import Path

import numpy as np
import pytest

from feedsense import advisory, silage, storage, vision
from feedsense.advisory import LANGS, advise, build_facts, check, supplements
from feedsense.service import analyze_payload
from feedsense.simulator import simulate
from feedsense.strip import read_strip, synth_strip

I18N = Path(__file__).resolve().parent.parent / "feedsense" / "i18n"


# ------------------------------------------------------------------ silage / storage / strip / vision
def test_silage_good_and_bad():
    good = silage.assess("maize_silage", ph=3.9, dm=33, temp_rise_c=1)
    assert good["grade"] == "good" and good["score"] == 100
    bad = silage.assess("grass_silage", ph=5.4, dm=20, temp_rise_c=9, butyric=True, mould=True)
    assert bad["grade"] == "unsafe" and {"ph_high", "too_wet", "heating", "butyric", "mould"} <= set(bad["findings"])
    assert silage.assess("maize_silage", ph=4.0, dm=33, slimy=True)["grade"] in ("poor", "unsafe")      # slimy/mould can never be 'good'
    assert "too_dry" in silage.assess("maize_silage", dm=48)["findings"]


def test_storage_risk_levels():
    assert storage.risk(30, 85, 15, 70)["level"] == "high"
    assert storage.risk(22, 55, 11, 10)["level"] == "low"
    assert storage.risk(None, None, None, None, mould_pct=5)["level"] == "medium" or storage.risk(None, None, None, None, mould_pct=5)["score"] >= 4
    assert storage.risk(27, 75, 13, 40)["level"] == "medium"


def test_storage_series():
    now = 1_000_000
    hot = [{"ts": now - i * 600, "temp_c": 30, "humidity_pct": 80} for i in range(144)]
    cool = [{"ts": now - i * 600, "temp_c": 20, "humidity_pct": 50} for i in range(144)]
    assert storage.assess_series(hot, now)["level"] == "high"
    assert storage.assess_series(cool, now)["level"] == "low"
    assert storage.assess_series([])["level"] == "unknown"


@pytest.mark.parametrize("t,expected", [(1.0, "negative"), (0.05, "positive")])
def test_strip_reader(t, expected):
    assert read_strip(synth_strip(t))["result"] == expected


def test_strip_without_control_line_is_invalid():
    assert read_strip(synth_strip(1.0, 0.0))["result"] == "invalid"
    assert read_strip(np.full((60, 300), 200, np.uint8))["result"] == "invalid"


def test_vision_pipeline_on_synthetic_images():
    from feedsense.engine import Engine
    model = Engine().m["vision"]
    rng = np.random.default_rng(5)
    hits = {k: np.mean([vision.analyze_rgb(model, vision.synth_image(k, rng))["class"] == k for _ in range(30)]) for k in ("ok", "mould", "spoiled")}
    assert all(v > 0.8 for v in hits.values()), hits        # synthetic data only - checks the pipeline, not real-world accuracy


# ------------------------------------------------------------------ advisory rules
def test_condition_language():
    f = {"a": 5, "b": 3, "s": "x", "n": None, "ok": True}
    assert check({"fact": "a", "op": "gt", "ref": "b"}, f) and not check({"fact": "a", "op": "lt", "ref": "b"}, f)
    assert check({"fact": "s", "op": "in", "value": ["x", "y"]}, f)
    assert not check({"fact": "n", "op": "eq", "value": None}, f) and not check({"fact": "missing", "op": "gt", "value": 0}, f)
    assert check({"fact": "missing", "op": "exists", "value": False}, f) and check({"fact": "a", "op": "exists"}, f)
    assert check({"all": [{"fact": "ok", "op": "eq", "value": True}, {"any": [{"fact": "a", "op": "lt", "value": 1}, {"fact": "b", "op": "eq", "value": 3}]}]}, f)


def test_pearson_square_supplement():
    s = supplements(cp=15.0, cp_min=18.0)
    assert s and all(x["supp_kg"] + x["feed_kg"] == 100 for x in s)
    first = s[0]                                                    # check the mixing equation: x*CP_s + (1-x)*cp ~ target
    cps = {c["key"]: c["cp"] for c in advisory.TARGETS["supplements"]}[first["key"]]
    assert abs(first["supp_kg"] / 100 * cps + first["feed_kg"] / 100 * 15.0 - 18.0) < 0.4
    assert supplements(cp=25, cp_min=18) == []                      # already enough protein
    assert supplements(cp=5, cp_min=20, max_share=0.05) == []        # impractical share is not suggested


def test_every_rule_has_messages_in_every_language():
    rules = advisory.RULES["rules"]
    for lang in LANGS:
        cat = json.loads((I18N / f"{lang}.json").read_text())
        for r in rules:
            assert r["msg"] in cat, (lang, r["msg"])
        for k in ("adv.supplement", "sev.critical", "sev.warning", "sev.info", "sev.good"):
            assert k in cat
        for k in ("maize_silage", "wheat_bran", "cattle_feed"):
            assert "feed." + k in cat


def test_translations_complete_and_placeholders_match():
    en = json.loads((I18N / "en.json").read_text())
    ph = lambda s: sorted(re.findall(r"\{(\w+)\}", s))
    for lang in LANGS[1:]:
        cat = json.loads((I18N / f"{lang}.json").read_text())
        assert set(cat) == set(en), (lang, set(en) ^ set(cat))
        assert all(ph(en[k]) == ph(cat[k]) for k in en), lang
        assert not any(v.strip() == "" for v in cat.values())
    script = {"hi": r"[\u0900-\u097F]", "kn": r"[\u0C80-\u0CFF]", "ta": r"[\u0B80-\u0BFF]", "te": r"[\u0C00-\u0C7F]"}
    for lang, rx in script.items():
        cat = json.loads((I18N / f"{lang}.json").read_text())
        assert sum(bool(re.search(rx, v)) for v in cat.values()) > 130, f"{lang} strings should be in the native script"


def test_all_placeholders_get_values():
    """Every advisory renders in every language without leaving '{...}' or raising."""
    base = {"feed_type": "cattle_feed", "lang": "en"}
    payloads = [{**base, "silage": {"ph": 5.4, "dm": 20, "temp_rise_c": 9, "butyric": True, "ammonia": True, "yeast": True, "slimy": True, "mould": True}},
                {**base, "storage": {"temp_c": 30, "humidity_pct": 90, "feed_moisture_pct": 15, "storage_days": 80}, "vision": {"class": "mould", "mould_pct": 4.0}},
                {**base, "sediment_pct": 4.0, "urea_strip": True, "strip": {"result": "positive"}}]
    d = simulate(200, 2, seed=99, p_adult=0.7)
    for i in range(40):
        payloads.append({"feed_type": d["feed_type"][i], "spectrum": d["X"][i].tolist()})
    seen = set()
    for p in payloads:
        for lang in LANGS:
            for a in analyze_payload({**p, "lang": lang})["advisories"]:
                seen.add(a["id"])
                assert "{" not in a["text"] and a["text"], (lang, a["id"])
                for s in a.get("supplements", []):
                    assert "{" not in s["text"]
    assert len(seen) >= 18, seen


def test_urea_strip_negative_overrides_spectral_flag():
    d = simulate(300, 2, seed=5, p_adult=1.0)
    i = next(i for i in range(len(d["X"])) if d["cls"][i] == 1 and d["urea"][i] > 3 and d["feed_type"][i] == "cattle_feed")
    base = {"feed_type": "cattle_feed", "spectrum": d["X"][i].tolist()}
    ids = lambda p: [a["id"] for a in analyze_payload(p)["advisories"]]
    assert "urea_likely" in ids(base)
    assert "urea_likely" not in ids({**base, "urea_strip": False})
    assert "urea_manual" in ids({**base, "urea_strip": True})


def test_good_sample_gets_all_good_and_disclaimer_last():
    d = simulate(300, 2, seed=11, p_adult=0.0)
    for i in range(len(d["X"])):
        r = analyze_payload({"feed_type": d["feed_type"][i], "spectrum": d["X"][i].tolist()})
        if r["overall"] == "good":
            assert r["advisories"][-1]["id"] == "disclaimer" and r["advisories"][0]["id"] == "all_good"
            return
    pytest.fail("no clean sample produced an 'all good' result")


def test_low_protein_gets_supplement_advice():
    facts = build_facts("cattle_feed")
    facts.update({"has_spectrum": True, "reliable": True, "cp": 15.0, "ndf": 25, "ash": 8, "me": 12, "moisture": 9, "n_issues": 1})
    adv = advise(facts, "en")
    cp = next(a for a in adv if a["id"] == "cp_low")
    assert "15.0%" in cp["text"] and cp["supplements"] and "kg" in cp["supplements"][0]["text"]


def test_unreliable_numbers_suppress_nutrient_advice():
    facts = build_facts("cattle_feed")
    facts.update({"has_spectrum": True, "reliable": False, "cp": 5.0, "ndf": 60, "ash": 30, "me": 5, "moisture": 9, "n_issues": 3})
    ids = [a["id"] for a in advise(facts)]
    assert "unreliable" in ids and not {"cp_low", "ash_high", "fibre_high", "energy_low", "all_good"} & set(ids)
