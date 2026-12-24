import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from feedsense.api import create_app
from feedsense.config import N_CHANNELS
from feedsense.config_app import Settings
from feedsense.strip import synth_strip

KEY = {"X-API-Key": "k"}


@pytest.fixture()
def client(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/t.db", api_key="k", secret="test-secret", base_url="http://farm.test"))
    with TestClient(app) as c:
        yield c


def sample(client, adulterant="none", feed="cattle_feed", seed=1):
    return client.get(f"/api/demo/sample?feed_type={feed}&adulterant={adulterant}&seed={seed}").json()


def png(arr, mode="RGB"):
    b = io.BytesIO()
    Image.fromarray(arr, mode).save(b, "PNG")
    return b.getvalue()


def test_health_meta_and_static(client):
    assert client.get("/health").json()["status"] == "ok" and client.get("/ready").status_code == 200
    m = client.get("/api/meta").json()
    assert m["channels"] == N_CHANNELS and "SIMULATED" in m["data_provenance"] and set(m["languages"]) == {"en", "hi", "kn", "ta", "te"}
    assert client.get("/").status_code == 200 and "FeedSense" in client.get("/").text
    for p in ("/manifest.json", "/sw.js", "/app.js", "/engine.js", "/data/models.json", "/data/advisory_rules.json", "/data/i18n_kn.json", "/demo_samples.json"):
        assert client.get(p).status_code == 200, p
    assert client.get("/data/nope.json").status_code == 404


def test_analyze_urea_sample_in_hindi(client):
    s = sample(client, "urea")
    assert s["simulated"] and s["truth"]["class"] == "urea"
    r = client.post("/api/analyze", json={"feed_type": "cattle_feed", "spectrum": s["spectrum"], "lang": "hi"}).json()
    assert r["analysis"]["adulteration"]["level"] != "none" and r["overall"] in ("critical", "warning")
    assert any("\u0900" <= ch <= "\u097f" for ch in r["advisories"][0]["text"])


def test_analyze_validation(client):
    ok = [0.3] * N_CHANNELS
    assert client.post("/api/analyze", json={"feed_type": "cattle_feed", "spectrum": [0.1] * 5}).status_code == 422
    assert client.post("/api/analyze", json={"feed_type": "gold", "spectrum": ok}).status_code == 422
    assert client.post("/api/analyze", json={"feed_type": "cattle_feed"}).status_code == 422
    assert client.post("/api/analyze", json={"feed_type": "maize_silage", "silage": {"ph": 99}}).status_code == 422
    r = client.post("/api/analyze", json={"feed_type": "cattle_feed", "spectrum": ok, "lang": "xx"}).json()
    assert r["lang"] == "en"


def test_manual_only_analysis(client):
    r = client.post("/api/analyze", json={"feed_type": "maize_silage", "silage": {"ph": 5.4, "dm": 20, "slimy": True}, "lang": "ta"}).json()
    assert r["silage"]["grade"] in ("unsafe", "poor") and r["overall"] in ("critical", "warning")


def test_photo_and_strip_endpoints(client):
    img = np.full((120, 120, 3), (130, 120, 60), np.uint8)
    r = client.post("/api/analyze/photo", files={"file": ("a.png", png(img), "image/png")}).json()
    assert r["class"] in ("ok", "mould", "spoiled") and "mould_pct" in r
    st = client.post("/api/analyze/strip", files={"file": ("s.png", png(synth_strip(0.05), "L"), "image/png")}).json()
    assert st["result"] == "positive"
    st = client.post("/api/analyze/strip", files={"file": ("s.png", png(np.rot90(synth_strip(1.0)).copy(), "L"), "image/png")}).json()
    assert st["result"] == "negative"                                    # a vertically photographed strip is rotated automatically
    assert client.post("/api/analyze/photo", files={"file": ("a.png", b"not an image", "image/png")}).status_code == 422


def test_sync_is_idempotent_and_protected(client):
    s = sample(client, "urea")
    body = {"offline_id": "dev-1", "village": "Kolar", "farm": "F1", "request": {"feed_type": "cattle_feed", "spectrum": s["spectrum"]}}
    assert client.post("/api/tests", json=body).status_code == 401
    r1 = client.post("/api/tests", json=body, headers=KEY)
    assert r1.status_code == 201 and not r1.json()["duplicate"]
    assert client.post("/api/tests", json=body, headers=KEY).json()["duplicate"] is True
    rows = client.get("/api/tests", headers=KEY).json()
    assert len(rows) == 1 and rows[0]["village"] == "Kolar" and rows[0]["overall"] in ("critical", "warning")
    assert client.get("/api/tests").status_code == 401


def test_server_recomputes_instead_of_trusting_client(client):
    s = sample(client, "urea")
    body = {"offline_id": "x1", "request": {"feed_type": "cattle_feed", "spectrum": s["spectrum"]}, "overall": "good", "adult_level": "none"}        # client lies: "good"
    client.post("/api/tests", json=body, headers=KEY)
    row = client.get("/api/tests", headers=KEY).json()[0]
    assert row["overall"] in ("critical", "warning") and row["adult_level"] != "none"   # the server's own analysis wins over what the client claimed


def test_batch_qr_verify_and_recall(client):
    b = client.post("/api/batches", json={"product": "Dairy Mix 50kg", "feed_type": "cattle_feed", "supplier": "ABC Feeds", "lot_no": "L7"}, headers=KEY).json()
    assert b["verify_url"].startswith("http://farm.test/v/") and b["code"].startswith(b["batch_id"])
    assert client.get(b["qr_png"], headers=KEY).content[:4] == b"\x89PNG"
    assert client.get(b["qr_svg"], headers=KEY).content.lstrip()[:5] in (b"<?xml", b"<svg ")
    v = client.get(f"/api/verify/{b['code']}").json()
    assert v["authentic"] and v["product"] == "Dairy Mix 50kg" and v["status"] == "active"
    forged = b["batch_id"] + ".aaaaaaaaaaaa"
    assert client.get(f"/api/verify/{forged}").json() == {"authentic": False, "reason": "invalid_signature"}
    assert "AUTHENTIC" in client.get(f"/v/{b['code']}").text and "NOT VERIFIED" in client.get(f"/v/{forged}").text
    client.post(f"/api/batches/{b['batch_id']}/recall", json={"reason": "urea found"}, headers=KEY)
    assert client.get(f"/api/verify/{b['code']}").json()["status"] == "recalled" and "RECALLED" in client.get(f"/v/{b['code']}").text
    assert client.post("/api/batches/NOPE/recall", json={"reason": "xxx"}, headers=KEY).status_code == 404


def test_batch_links_latest_test_result(client):
    b = client.post("/api/batches", json={"product": "Prod", "feed_type": "cattle_feed", "supplier": "Sup"}, headers=KEY).json()
    s = sample(client, "urea")
    client.post("/api/tests", json={"offline_id": "t9", "batch_id": b["batch_id"], "request": {"feed_type": "cattle_feed", "spectrum": s["spectrum"]}}, headers=KEY)
    lt = client.get(f"/api/verify/{b['code']}").json()["latest_test"]
    assert lt["adulteration"] != "none"


def test_xss_is_escaped_on_public_verify_page(client):
    b = client.post("/api/batches", json={"product": "<script>alert(1)</script>", "feed_type": "cattle_feed", "supplier": "S&S"}, headers=KEY).json()
    page = client.get(f"/v/{b['code']}").text
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


def test_storage_sensor_ingest_and_status(client):
    d = client.post("/api/devices", json={"id": "shed-1", "village": "Kolar"}, headers=KEY).json()
    assert client.post("/api/devices", json={"id": "shed-1"}, headers=KEY).status_code == 409
    url = "/api/devices/shed-1/readings"
    assert client.post(url, json={"temp_c": 30, "humidity_pct": 85}).status_code == 401
    assert client.post(url, json={"temp_c": 30, "humidity_pct": 85}, headers={"X-Device-Token": "bad"}).status_code == 401
    import time
    now = time.time()
    for i in range(60):
        assert client.post(url, json={"ts": now - i * 600, "temp_c": 31, "humidity_pct": 86}, headers={"X-Device-Token": d["token"]}).status_code == 201
    assert client.post(url, json={"temp_c": 300, "humidity_pct": 86}, headers={"X-Device-Token": d["token"]}).status_code == 422
    st = client.get("/api/devices/shed-1/status?lang=kn", headers=KEY).json()
    assert st["level"] == "high" and st["risk_hours_24h"] > 6 and st["advice"][0]["severity"] == "critical"
    assert client.get("/api/devices/none/status", headers=KEY).status_code == 404


def test_dashboard_summary(client):
    for i, (ad, vil) in enumerate([("urea", "Kolar"), ("none", "Kolar"), ("none", "Mandya")]):
        s = sample(client, ad, seed=i + 1)
        client.post("/api/tests", json={"offline_id": f"o{i}", "village": vil, "request": {"feed_type": "cattle_feed", "spectrum": s["spectrum"]}}, headers=KEY)
    d = client.get("/api/dashboard/summary", headers=KEY).json()
    assert d["tests"] == 3 and d["by_village"]["Kolar"]["tests"] == 2 and "cattle_feed" in d["avg_cp_by_feed"] and d["daily"]
    assert client.get("/admin").status_code == 200
