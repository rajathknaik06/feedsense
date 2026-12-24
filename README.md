# FeedSense - AI-enabled rapid feed & silage quality testing for dairy farmers

Problem statement **T-0D951AA2**. A phone app that works **offline** in five languages (English, Hindi, Kannada, Tamil, Telugu), a Python API, trained ML models,
QR traceability and a monitoring dashboard.

> ### Read this first - what is and is not validated
> The machine-learning models are trained and tested on **simulated** NIR spectra and lab values (`feedsense/simulator.py`). No spectrometer, real feed samples or
> laboratory data were available. The *pipeline* is real and complete (train -> evaluate -> export -> API -> offline phone app), and every accuracy figure is
> reproducible, but **the numbers say nothing about accuracy on real feed**. Before any farmer-facing use: collect real spectra + lab values, re-train with the same
> code (`docs/DATA_AND_RETRAINING.md`) and validate on independent lots. The photo (mould) model is a synthetic-texture demo. Toxin and silage-fermentation outputs are rule-based screening, not measurements.

```
 handheld NIR sensor (CSV)  /  demo sample          phone photo        manual tests (pH, wash test, strips)
            \                                         |                    /
             +----------------  OFFLINE PWA (engine.js, same models as the server) ----------------+
             |  nutrients (PLS)  |  adulteration (random forest)  |  silage / storage rules  |  advisory rules (5 languages)
             +-- IndexedDB history --> sync queue --(when online)--> FastAPI --> PostgreSQL --> dashboard, QR batch verification, alerts
                                                                         ^
                                          storage sensors (temp/humidity) POST readings (token-authenticated)
```

## What it covers (and how completely)
| Requirement in the statement | In this prototype | Status |
|---|---|---|
| Crude protein, moisture, fibre, energy | NIR + PLS regression; moisture/protein/NDF/ADF/ash/fat/energy | Pipeline done; accuracy unproven on real data |
| Mineral deficiencies | only total ash is estimated (weak, R2 0.56 simulated); no individual minerals (Ca, P, ...) | **Partial** |
| Urea adulteration | spectral classifier + amount estimate; plus a manual urea-strip result that can confirm/override | Done (simulated: reliably flagged from ~2%) |
| Sand / silica | washing (sedimentation) test is the main method; NIR only flags it above ~15% | Done, with honest limits |
| Aflatoxin / mycotoxins | camera reader for lateral-flow strips + rule-based storage risk. **No spectral toxin claim** | Screening only |
| Fungal contamination | photo model (colour statistics) + manual "mould seen" | Demo model (synthetic images) |
| Silage pH, moisture, fermentation, spoilage, mould | pH / dry matter / heating / smell checklist -> score and grade; dry matter can come from the NIR scan | Rule-based |
| Results within minutes | inference < 1 ms on a phone; the wait is sampling | Done |
| Low-cost, portable | software accepts a CSV from any 900-1700 nm sensor; **no hardware was built** | Software only |
| Multilingual, voice | 5 languages, read-aloud (browser speech synthesis) | Done; **translations need native review** |
| Works offline | installable PWA, models run on the phone, history in IndexedDB, background sync | Done |
| Advisories and feed recommendations | 34 declarative rules; protein shortfall -> supplement mix via Pearson square | Done |
| Cloud monitoring and traceability | dashboard, tamper-proof QR batch codes + public verify page + recall, storage-sensor ingestion | Done |

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m feedsense                                          # http://localhost:8000   (app)   /docs (API)   /admin (dashboard)
```
Open http://localhost:8000 on a phone on the same network (or use a tunnel / the Docker stack for HTTPS - service workers need HTTPS except on localhost) and "Add to home screen".
Choose a **demo sample** (e.g. *Cattle feed - urea added*) and press **Analyze**. Switch language at the top right; turn on airplane mode - it keeps working.

Full stack with PostgreSQL:
```bash
cp .env.example .env        # set the passwords / key
docker compose up --build -d
scripts/smoke_test.sh http://localhost:8000 "<your FEEDSENSE_API_KEY>"
```
(The Docker/compose/CI files follow standard patterns but were **not executed** where this was built - see `docs/DEPLOYMENT.md`.)

Develop / verify:
```bash
pip install -r requirements-dev.txt && npm install
python -m pytest            # 40 tests: models, rules, translations, API, QR, sensors
npm test                    # 16 tests: JS engine == Python engine (41 golden cases, 5 languages) + offline-app UI under jsdom
python -m feedsense.train   # re-train + evaluate (~25 s) -> models/ and reports/
```

## Demo script (5 minutes)
1. Phone/desktop: open the app, pick *Cattle feed - urea added (simulated)* -> **Analyze**: red "Danger", urea warning, nutrient numbers marked unreliable.
2. Switch to **తెలుగు / हिन्दी / ...**: the same result re-renders in that language; press **Read aloud**.
3. Pick *Mustard cake - normal*: nutrient table + "within expected range". Add a **washing test** value of 3.5% to see sand advice; set the **urea strip** to Negative to see the strip override the spectral flag.
4. **Silage** tab: pH 5.4, dry matter 20, tick "slimy" -> "Unsafe", discard advice. **Storage** tab: 30 C, 88% humidity -> high risk.
5. **Save**, then **History** -> works offline; go online and **Sync now** (Settings holds the access key).
6. `/admin`: enter the key -> tests per day, flagged villages; create a **batch**, print/scan its **QR**, open the verify page, then **recall** it and re-open the page.

## Repository layout
```
feedsense/   simulator.py (synthetic NIR data)  spectra.py  train.py (train+evaluate+export)  engine.py (inference from JSON)  vision.py  strip.py
             silage.py  storage.py  advisory.py + data/*.json (rules, targets)  i18n/*.json (5 languages)  service.py  api.py  db.py  traceability.py
web/         PWA: index.html app.js engine.js (JS port of the engine) sw.js manifest.json admin.html demo_samples.json
models/      feedsense_models.json (served to the phone too)  model_card.json         reports/  evaluation.md metrics.json plots
tests/       pytest (40)        tests_js/  node tests (15)        scripts/  make_golden.py make_demo_samples.py smoke_test.sh
docs/        ARCHITECTURE  EVALUATION  DATA_AND_RETRAINING  SENSOR_INTEGRATION  USER_GUIDE  DEPLOYMENT  SAFETY_AND_LIMITATIONS  TRANSLATION_REVIEW
```
