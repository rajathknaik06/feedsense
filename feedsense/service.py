"""One entry point that combines spectrum analysis, silage, storage, photo and strip results into facts + advisories."""

import numpy as np

from . import advisory, silage as silage_mod, storage as storage_mod
from .config import SILAGE_TYPES
from .engine import Engine
from .spectra import reflectance_to_absorbance

_ENGINE = None


def get_engine():
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = Engine()
    return _ENGINE


def analyze_payload(p, engine=None):
    """p: dict with feed_type, optional spectrum (+spectrum_type), silage{}, storage{}, vision{}, strip{}, sediment_pct, urea_strip, transfer, lang."""
    eng = engine or get_engine()
    ft = p["feed_type"]
    lang = p.get("lang", "en")
    analysis = None
    if p.get("spectrum") is not None:
        x = np.asarray(p["spectrum"], float)
        if p.get("spectrum_type") == "reflectance":
            x = reflectance_to_absorbance(x)
        analysis = eng.analyze(x, ft, p.get("transfer"))
    sil = None
    if p.get("silage") is not None:
        s = p["silage"]
        stype = s.get("type") or (ft if ft in SILAGE_TYPES else "maize_silage")
        dm = s.get("dm") if s.get("dm") is not None else (analysis["nutrients"]["dry_matter"] if analysis else None)
        sil = silage_mod.assess(stype, ph=s.get("ph"), dm=dm, temp_rise_c=s.get("temp_rise_c"),
                                **{k: bool(s.get(k)) for k in silage_mod.FLAGS})
        sil.update({"dm": dm, "ph": s.get("ph"), "temp_rise_c": s.get("temp_rise_c"), "type": stype})
    sto = None
    if p.get("storage") is not None:
        s = p["storage"]
        moist = s.get("feed_moisture_pct")
        if moist is None and analysis and ft not in SILAGE_TYPES:
            moist = analysis["nutrients"]["moisture"]
        mould = (p.get("vision") or {}).get("mould_pct")
        sto = storage_mod.risk(s.get("temp_c"), s.get("humidity_pct"), moist, s.get("storage_days"), mould)
        sto.update({"temp": s.get("temp_c"), "humidity": s.get("humidity_pct")})
    manual = {"sediment_pct": p.get("sediment_pct"), "urea_strip": p.get("urea_strip")}
    facts = advisory.build_facts(ft, analysis, sil, sto, p.get("vision"), p.get("strip"), manual)
    adv = advisory.advise(facts, lang)
    worst = min((advisory.SEV[a["severity"]] for a in adv if a["id"] != "disclaimer"), default=3)
    return {"feed_type": ft, "lang": lang, "analysis": analysis, "silage": sil, "storage": sto, "vision": p.get("vision"), "strip": p.get("strip"),
            "manual": manual, "facts": facts, "advisories": adv, "overall": advisory.RULES["severity_order"][worst]}
