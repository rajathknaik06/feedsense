"""FastAPI backend: stateless analysis endpoints, test sync from the offline app, storage-sensor ingestion, batch/QR traceability and dashboard data."""
import hashlib
import hmac
import html
import io
import json
import secrets
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from . import advisory, storage as storage_mod, strip as strip_mod, traceability, vision
from .config import FEED_TYPES, N_CHANNELS
from .config_app import Settings
from .db import Batch, Device, Reading, TestRecord, make_session_factory
from .engine import Engine
from .service import analyze_payload

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


class SilageIn(BaseModel):
    type: str | None = None
    ph: float | None = Field(None, ge=2.5, le=9)
    dm: float | None = Field(None, ge=5, le=95)
    temp_rise_c: float | None = Field(None, ge=-10, le=40)
    butyric: bool = False
    ammonia: bool = False
    yeast: bool = False
    slimy: bool = False
    mould: bool = False


class StorageIn(BaseModel):
    temp_c: float | None = Field(None, ge=-10, le=60)
    humidity_pct: float | None = Field(None, ge=0, le=100)
    feed_moisture_pct: float | None = Field(None, ge=0, le=95)
    storage_days: float | None = Field(None, ge=0, le=3650)


class AnalyzeIn(BaseModel):
    feed_type: str
    spectrum: list[float] | None = None
    spectrum_type: str = "absorbance"
    lang: str = "en"
    silage: SilageIn | None = None
    storage: StorageIn | None = None
    vision: dict | None = None
    strip: dict | None = None
    sediment_pct: float | None = Field(None, ge=0, le=100)
    urea_strip: bool | None = None
    transfer: dict | None = None

    @field_validator("feed_type")
    @classmethod
    def _ft(cls, v):
        if v not in FEED_TYPES:
            raise ValueError(f"feed_type must be one of {FEED_TYPES}")
        return v

    @field_validator("spectrum")
    @classmethod
    def _sp(cls, v):
        if v is not None and (len(v) != N_CHANNELS or not np.all(np.isfinite(v))):
            raise ValueError(f"spectrum must contain {N_CHANNELS} finite numbers")
        return v

    @field_validator("lang")
    @classmethod
    def _lang(cls, v):
        return v if v in advisory.LANGS else "en"


class TestIn(BaseModel):
    offline_id: str | None = Field(None, max_length=64)
    farm: str = Field("", max_length=80)
    village: str = Field("", max_length=80)
    district: str = Field("", max_length=80)
    created: float | None = None
    batch_id: str | None = None
    request: AnalyzeIn


class BatchIn(BaseModel):
    product: str = Field(..., min_length=2, max_length=120)
    feed_type: str
    supplier: str = Field(..., min_length=2, max_length=120)
    lot_no: str = Field("", max_length=60)
    manufactured: str = Field("", max_length=20)


class RecallIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class DeviceIn(BaseModel):
    id: str = Field(..., min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    farm: str = ""
    village: str = ""
    label: str = ""


class ReadingIn(BaseModel):
    ts: float | None = None
    temp_c: float = Field(..., ge=-20, le=70)
    humidity_pct: float = Field(..., ge=0, le=100)
    moisture_pct: float | None = Field(None, ge=0, le=100)


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    st = settings or Settings.from_env()
    sf = make_session_factory(st.database_url)
    eng = engine or Engine()
    vis_model = eng.m["vision"]
    app = FastAPI(title="FeedSense API", version="1.0.0", description="NIR feed & silage quality screening - SIMULATED-data demo models.")

    def require_key(x_api_key: str = Header(default="")):
        if st.api_key and not secrets.compare_digest(x_api_key, st.api_key):
            raise HTTPException(401, "missing or invalid X-API-Key")

    def device_token(device_id):
        return hmac.new(st.secret.encode(), ("dev:" + device_id).encode(), hashlib.sha256).hexdigest()[:32]

    async def read_image(file: UploadFile):
        data = await file.read()
        if len(data) > st.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, "image too large")
        try:
            im = Image.open(io.BytesIO(data))
            im.verify()
            return Image.open(io.BytesIO(data)).convert("RGB")
        except Exception:
            raise HTTPException(422, "not a valid image")

    # ------------------------------------------------------------- health / meta
    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        with sf() as s:
            s.execute(select(func.count()).select_from(TestRecord))
        return {"status": "ready", "model": eng.version}

    @app.get("/api/meta")
    def meta():
        card = json.loads((ROOT / "models" / "model_card.json").read_text()) if (ROOT / "models" / "model_card.json").exists() else {}
        return {"model_version": eng.version, "feed_types": FEED_TYPES, "languages": advisory.LANGS, "channels": N_CHANNELS,
                "wavelength_nm": [eng.m["wavelengths"][0], eng.m["wavelengths"][-1]], "data_provenance": card.get("data_provenance"), "metrics": card.get("metrics")}

    # ------------------------------------------------------------- analysis (stateless)
    @app.post("/api/analyze")
    def analyze(body: AnalyzeIn):
        if body.spectrum is None and not any([body.silage, body.storage, body.vision, body.strip, body.sediment_pct is not None, body.urea_strip is not None]):
            raise HTTPException(422, "send a spectrum and/or silage, storage, vision, strip or manual-test data")
        return analyze_payload(body.model_dump(), eng)

    @app.post("/api/analyze/photo")
    async def analyze_photo(file: UploadFile = File(...)):
        im = await read_image(file)
        rgb = np.asarray(im.resize((vision.SIZE, vision.SIZE), Image.BOX))
        return vision.analyze_rgb(vis_model, rgb)

    @app.post("/api/analyze/strip")
    async def analyze_strip(file: UploadFile = File(...), control_side: str = Query("right", pattern="^(left|right)$")):
        im = await read_image(file)
        gray = np.asarray(im.convert("L"))
        if gray.shape[0] > gray.shape[1]:                                  # strip photographed vertically -> rotate
            gray = np.rot90(gray)
        return strip_mod.read_strip(gray, control_side)

    @app.get("/api/demo/sample")
    def demo_sample(feed_type: str = "cattle_feed", adulterant: str = "none", seed: int = 0):
        """Returns a SIMULATED spectrum for demos (never real measurements)."""
        from .simulator import simulate
        if feed_type not in FEED_TYPES or adulterant not in ("none", "urea", "sand", "both"):
            raise HTTPException(422, "bad parameters")
        want = ["none", "urea", "sand", "both"].index(adulterant)
        for k in range(50):
            d = simulate(40, 1, seed=seed * 100 + k, feed_types=[feed_type], p_adult=1.0 if want else 0.0)
            idx = np.where(d["cls"] == want)[0]
            if len(idx):
                i = int(idx[0])
                return {"simulated": True, "feed_type": feed_type, "spectrum": [round(float(v), 5) for v in d["X"][i]],
                        "truth": {"class": str(d["class_name"][i]), "urea_pct": float(d["urea"][i]), "sand_pct": float(d["sand"][i]),
                                  **{t: round(float(d["lab_" + t][i]), 2) for t in ("moisture", "cp", "ndf", "ash", "me")}}}
        raise HTTPException(500, "could not generate sample")

    # ------------------------------------------------------------- tests (synced from the offline app)
    @app.post("/api/tests", dependencies=[Depends(require_key)], status_code=201)
    def save_test(body: TestIn):
        result = analyze_payload(body.request.model_dump(), eng)          # re-computed server-side: the server never trusts client-computed advice
        a = result["analysis"]
        with sf() as s:
            if body.offline_id:
                ex = s.scalar(select(TestRecord).where(TestRecord.offline_id == body.offline_id))
                if ex:
                    return {"id": ex.id, "duplicate": True}
            rec = TestRecord(offline_id=body.offline_id, created=body.created or time.time(), farm=body.farm, village=body.village, district=body.district,
                             feed_type=body.request.feed_type, lang=body.request.lang, source="phone" if body.offline_id else "server", overall=result["overall"],
                             adult_level=a["adulteration"]["level"] if a else "none", adult_type=a["adulteration"]["predicted"] if a else "pure",
                             cp=a["nutrients"]["cp"] if a else None, moisture=a["nutrients"]["moisture"] if a else None,
                             silage_grade=result["silage"]["grade"] if result["silage"] else None, storage_level=result["storage"]["level"] if result["storage"] else None,
                             batch_id=body.batch_id, payload=body.request.model_dump(), result={k: result[k] for k in ("analysis", "silage", "storage", "overall")})
            s.add(rec)
            s.commit()
            return {"id": rec.id, "duplicate": False, "overall": result["overall"], "advisories": result["advisories"]}

    @app.get("/api/tests", dependencies=[Depends(require_key)])
    def list_tests(limit: int = Query(50, ge=1, le=500), village: str | None = None, level: str | None = None):
        with sf() as s:
            q = select(TestRecord).order_by(TestRecord.created.desc()).limit(limit)
            if village:
                q = q.where(TestRecord.village == village)
            if level:
                q = q.where(TestRecord.overall == level)
            rows = s.scalars(q).all()
        return [{"id": r.id, "created": r.created, "farm": r.farm, "village": r.village, "feed_type": r.feed_type, "overall": r.overall, "adult_level": r.adult_level,
                 "adult_type": r.adult_type, "cp": r.cp, "moisture": r.moisture, "silage_grade": r.silage_grade, "storage_level": r.storage_level, "batch_id": r.batch_id,
                 "source": r.source} for r in rows]

    # ------------------------------------------------------------- batches + QR
    @app.post("/api/batches", dependencies=[Depends(require_key)], status_code=201)
    def create_batch(b: BatchIn):
        if b.feed_type not in FEED_TYPES:
            raise HTTPException(422, "unknown feed_type")
        bid = traceability.new_batch_id()
        with sf() as s:
            s.add(Batch(id=bid, product=b.product, feed_type=b.feed_type, supplier=b.supplier, lot_no=b.lot_no, manufactured=b.manufactured))
            s.commit()
        code = traceability.make_code(bid, st.secret)
        return {"batch_id": bid, "code": code, "verify_url": f"{st.base_url}/v/{code}", "qr_png": f"/api/batches/{bid}/qr.png", "qr_svg": f"/api/batches/{bid}/qr.svg"}

    def batch_qr(bid, kind):
        with sf() as s:
            if not s.get(Batch, bid):
                raise HTTPException(404, "unknown batch")
        url = f"{st.base_url}/v/{traceability.make_code(bid, st.secret)}"
        return Response(traceability.qr_bytes(url, kind), media_type="image/png" if kind == "png" else "image/svg+xml")

    @app.get("/api/batches/{bid}/qr.png", dependencies=[Depends(require_key)])
    def qr_png(bid: str):
        return batch_qr(bid, "png")

    @app.get("/api/batches/{bid}/qr.svg", dependencies=[Depends(require_key)])
    def qr_svg(bid: str):
        return batch_qr(bid, "svg")

    @app.post("/api/batches/{bid}/recall", dependencies=[Depends(require_key)])
    def recall(bid: str, body: RecallIn):
        with sf() as s:
            b = s.get(Batch, bid)
            if not b:
                raise HTTPException(404, "unknown batch")
            b.status, b.recall_reason = "recalled", body.reason
            s.commit()
        return {"batch_id": bid, "status": "recalled"}

    def verify_data(code):
        bid = traceability.parse_code(code, st.secret)
        if not bid:
            return {"authentic": False, "reason": "invalid_signature"}
        with sf() as s:
            b = s.get(Batch, bid)
            if not b:
                return {"authentic": False, "reason": "unknown_batch"}
            tests = s.scalars(select(TestRecord).where(TestRecord.batch_id == bid).order_by(TestRecord.created.desc()).limit(5)).all()
            last = tests[0] if tests else None
            return {"authentic": True, "batch_id": b.id, "product": b.product, "feed_type": b.feed_type, "supplier": b.supplier, "lot_no": b.lot_no, "manufactured": b.manufactured,
                    "status": b.status, "recall_reason": b.recall_reason or None, "tests": len(tests),
                    "latest_test": {"overall": last.overall, "adulteration": last.adult_level, "cp": last.cp, "date": last.created} if last else None}

    @app.get("/api/verify/{code}")
    def verify(code: str):
        return verify_data(code)

    @app.get("/v/{code}", response_class=HTMLResponse)
    def verify_page(code: str):
        d = verify_data(code)
        esc = lambda x: html.escape(str(x if x is not None else "-"), quote=True)
        if not d["authentic"]:
            body = f"<h1 style='color:#b00020'>NOT VERIFIED</h1><p>This code is not genuine ({esc(d['reason'])}). Do not trust this product label.</p>"
        else:
            col = "#b00020" if d["status"] == "recalled" else "#1b7a3a"
            lt = d["latest_test"]
            body = (f"<h1 style='color:{col}'>{'RECALLED' if d['status'] == 'recalled' else 'AUTHENTIC'}</h1><p><b>{esc(d['product'])}</b><br>Supplier: {esc(d['supplier'])}<br>"
                    f"Lot: {esc(d['lot_no'])} | Made: {esc(d['manufactured'])}</p>"
                    + (f"<p style='color:#b00020'>Recall reason: {esc(d['recall_reason'])}</p>" if d["status"] == "recalled" else "")
                    + (f"<p>Latest quality screening: <b>{esc(lt['overall'])}</b>, adulteration: {esc(lt['adulteration'])}, protein {lt['cp']:.1f}%</p>" if lt and lt["cp"] is not None else "<p>No screening results linked yet.</p>")
                    + "<p><small>Screening results only; confirm in a laboratory.</small></p>")
        return HTMLResponse(f"<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><title>FeedSense batch check</title><body style='font-family:sans-serif;max-width:480px;margin:2rem auto;padding:0 1rem'>{body}")

    # ------------------------------------------------------------- IoT storage sensors
    @app.post("/api/devices", dependencies=[Depends(require_key)], status_code=201)
    def register_device(d: DeviceIn):
        with sf() as s:
            if s.get(Device, d.id):
                raise HTTPException(409, "device exists")
            s.add(Device(id=d.id, farm=d.farm, village=d.village, label=d.label))
            s.commit()
        return {"id": d.id, "token": device_token(d.id)}

    @app.post("/api/devices/{did}/readings", status_code=201)
    def post_reading(did: str, r: ReadingIn, x_device_token: str = Header(default="")):
        if not hmac.compare_digest(x_device_token, device_token(did)):
            raise HTTPException(401, "bad device token")
        with sf() as s:
            if not s.get(Device, did):
                raise HTTPException(404, "unknown device")
            s.add(Reading(device_id=did, ts=r.ts or time.time(), temp_c=r.temp_c, humidity_pct=r.humidity_pct, moisture_pct=r.moisture_pct))
            s.commit()
        return {"ok": True}

    @app.get("/api/devices/{did}/status", dependencies=[Depends(require_key)])
    def device_status(did: str, lang: str = "en"):
        with sf() as s:
            if not s.get(Device, did):
                raise HTTPException(404, "unknown device")
            rows = s.scalars(select(Reading).where(Reading.device_id == did).order_by(Reading.ts.desc()).limit(300)).all()
        series = storage_mod.assess_series([{"ts": r.ts, "temp_c": r.temp_c, "humidity_pct": r.humidity_pct} for r in reversed(rows)])
        out = {"device": did, **series}
        if rows:
            last = rows[0]
            r = storage_mod.risk(last.temp_c, last.humidity_pct, last.moisture_pct)
            out["advice"] = advisory.advise(advisory.build_facts("cattle_feed", None, None, {**r, "level": series["level"], "temp": last.temp_c, "humidity": last.humidity_pct}), lang)
        return out

    # ------------------------------------------------------------- dashboard
    @app.get("/api/dashboard/summary", dependencies=[Depends(require_key)])
    def summary(days: int = Query(30, ge=1, le=365)):
        since = time.time() - days * 86400
        with sf() as s:
            rows = s.scalars(select(TestRecord).where(TestRecord.created >= since)).all()
            devices = s.scalars(select(Device)).all()
            batches = s.scalars(select(Batch)).all()
        by_village = defaultdict(lambda: Counter())
        for r in rows:
            by_village[r.village or "(unknown)"]["tests"] += 1
            by_village[r.village or "(unknown)"]["flagged"] += int(r.adult_level != "none")
            by_village[r.village or "(unknown)"]["critical"] += int(r.overall == "critical")
        cps = defaultdict(list)
        for r in rows:
            if r.cp is not None:
                cps[r.feed_type].append(r.cp)
        return {"days": days, "tests": len(rows), "overall": dict(Counter(r.overall for r in rows)), "adulteration": dict(Counter(r.adult_type for r in rows if r.adult_level != "none")),
                "by_village": {k: dict(v) for k, v in by_village.items()}, "avg_cp_by_feed": {k: round(float(np.mean(v)), 2) for k, v in cps.items()},
                "silage_grades": dict(Counter(r.silage_grade for r in rows if r.silage_grade)), "storage_levels": dict(Counter(r.storage_level for r in rows if r.storage_level)),
                "devices": len(devices), "batches": {"total": len(batches), "recalled": sum(b.status == "recalled" for b in batches)},
                "daily": _daily(rows)}

    def _daily(rows):
        c = defaultdict(lambda: Counter())
        for r in rows:
            d = time.strftime("%Y-%m-%d", time.gmtime(r.created))
            c[d]["tests"] += 1
            c[d]["flagged"] += int(r.overall in ("critical", "warning"))
        return [{"date": d, **v} for d, v in sorted(c.items())]

    # ------------------------------------------------------------- static web app (PWA) + shared data files
    @app.get("/data/models.json", include_in_schema=False)
    def models_json():
        return FileResponse(ROOT / "models" / "feedsense_models.json", media_type="application/json")

    @app.get("/data/{name}.json", include_in_schema=False)
    def data_file(name: str):
        mapping = {"advisory_rules": "advisory_rules.json", "feed_targets": "feed_targets.json", "silage_rules": "silage_rules.json"}
        if name in mapping:
            return FileResponse(Path(__file__).parent / "data" / mapping[name], media_type="application/json")
        if name.startswith("i18n_") and name[5:] in advisory.LANGS:
            return FileResponse(Path(__file__).parent / "i18n" / f"{name[5:]}.json", media_type="application/json")
        raise HTTPException(404)

    @app.get("/admin", response_class=HTMLResponse, include_in_schema=False)
    def admin_page():
        return FileResponse(WEB / "admin.html")

    if WEB.exists():
        app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app


def app_factory():
    return create_app()
