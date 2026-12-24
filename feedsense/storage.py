"""Storage / mould / mycotoxin RISK screening (rule-based heuristic - it does NOT measure toxins).

Warm + humid + wet feed + long storage + visible mould are the well-known drivers of fungal growth and aflatoxin formation. The weights below are a
transparent scoring heuristic for advice ("dry it, ventilate it, test it"), not a calibrated predictive model.
"""


def risk(temp_c=None, humidity_pct=None, feed_moisture_pct=None, storage_days=None, mould_pct=None):
    score, reasons = 0, []
    if feed_moisture_pct is not None:
        if feed_moisture_pct > 14:
            score += 3; reasons.append("feed_wet")
        elif feed_moisture_pct > 12:
            score += 1; reasons.append("feed_damp")
    if humidity_pct is not None:
        if humidity_pct > 80:
            score += 3; reasons.append("humid")
        elif humidity_pct > 70:
            score += 2; reasons.append("humid")
        elif humidity_pct > 60:
            score += 1
    if temp_c is not None:
        if 25 <= temp_c <= 35:
            score += 2; reasons.append("warm")
        elif 20 <= temp_c < 25:
            score += 1
    if storage_days is not None:
        if storage_days > 60:
            score += 2; reasons.append("long_storage")
        elif storage_days > 30:
            score += 1
    if mould_pct is not None:
        if mould_pct > 3:
            score += 5; reasons.append("mould_visible")
        elif mould_pct > 0.5:
            score += 3; reasons.append("mould_visible")
    level = "high" if score >= 7 else "medium" if score >= 4 else "low"
    return {"score": score, "level": level, "reasons": sorted(set(reasons))}


def assess_series(readings, now=None):
    """readings: list of {ts (epoch s), temp_c, humidity_pct}. Counts the hours in the last 24 h that were both warm (>25C) and humid (>70%)."""
    if not readings:
        return {"risk_hours_24h": 0, "level": "unknown", "n": 0}
    now = now or max(r["ts"] for r in readings)
    recent = [r for r in readings if now - r["ts"] <= 86400]
    bad = sum(1 for r in recent if r.get("temp_c", 0) > 25 and r.get("humidity_pct", 0) > 70)
    # readings are roughly evenly spaced: convert the share of bad readings to hours
    hours = round(24 * bad / max(len(recent), 1), 1)
    last = recent[-1] if recent else readings[-1]
    base = risk(last.get("temp_c"), last.get("humidity_pct"))
    level = "high" if hours >= 12 or base["level"] == "high" else "medium" if hours >= 4 or base["level"] == "medium" else "low"
    return {"risk_hours_24h": hours, "level": level, "n": len(recent), "latest": last}
