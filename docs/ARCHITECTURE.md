# Architecture

## Key design decision: one model file, two runtimes
`models/feedsense_models.json` holds every learned parameter (PLS coefficients, PCA outlier model, the random forest, amount regressors, the photo classifier).
The Python engine (`feedsense/engine.py`) and the JavaScript engine (`web/engine.js`) both read **that file**, so the phone and the server cannot drift apart.
`tests_js/parity.test.mjs` proves it on 41 golden cases (nutrient values to 1e-6, forest probabilities to 1e-9, advisory *text* identical in 5 languages),
and `train.py` refuses to finish if the exported forest does not reproduce the scikit-learn forest (max probability difference 4e-5, 100% class agreement).

## Analysis pipeline (per scan)
1. **Quality check** - finite values, absorbance range, noise (2nd-difference) -> "clean the window and rescan" advice.
2. **Pre-processing** - SNV, then Savitzky-Golay 1st derivative (window 15, order 2, edge-replicated; reproducible in JS).
3. **Nutrients** - PLS regression (scikit-learn, exported as a coefficient vector per target). NIR absorbance is linear in *as-fed* mass fractions, so PLS predicts moisture and as-fed protein/fibre/ash/fat;
   dry-matter values are derived with the predicted moisture, and energy (ME) from fibre/ash/fat with an illustrative equation (replace with your lab's). Components per target chosen by grouped 5-fold CV (grouped by lot).
4. **Outlier check** - PCA (8 components) Q-residual and Hotelling T2 against thresholds set on validation lots: "this spectrum is unusual for the selected feed".
5. **Adulteration** - random forest (100 trees, depth 14) on [pre-processed spectrum, PCA scores, Q, T2, raw brightness and contrast, feed type]. Raw brightness/contrast are kept because SNV removes
   exactly what a diluent like sand changes. Output: class (pure / urea / sand / both), probability, level (none / suspected / likely) and an urea amount (PLS; sand amount is not shown - too inaccurate).
6. **Reliability** - if the scan is poor, the spectrum is an outlier, or adulteration is suspected, the nutrient numbers are marked unreliable and nutrient advice is withheld (urea measurably corrupts the protein/moisture estimate).
7. **Facts -> advisories** - all inputs (spectrum result, silage, storage, photo, strip, manual tests) become one flat "facts" dict; `advisory_rules.json` (declarative conditions, severities, message keys) is interpreted by
   identical small interpreters in Python and JS. Messages come from `i18n/<lang>.json`. Protein shortfalls add a supplement suggestion computed with the Pearson square.

## Other components
* **Photo check** (`vision.py`, `engine.js`): 64x64 image -> 8 colour statistics (white fuzz, blue-green, dark, brown, S, V, V-std, edges) -> logistic regression. Identical feature code in both languages (tested to 1e-9).
* **Strip reader** (`strip.py`, server-side OpenCV-free): intensity profile along the strip, control line must be present in the far half, test/control ratio -> negative / inconclusive / positive / invalid. Kit-specific thresholds.
* **Silage** (`silage.py`) and **storage risk** (`storage.py`): transparent rule scores; thresholds in `data/silage_rules.json` and in code comments.
* **Offline app**: static PWA; `sw.js` caches the shell, models, rules and catalogs; tests are stored in IndexedDB with a client-generated id; sync posts them to `/api/tests`, where the **server re-analyses the inputs itself**
  (never trusting client-computed advice) and de-duplicates on that id.
* **Traceability**: batch code = `<id>.<HMAC-SHA256 signature>` (base32, 12 chars); a QR encodes `<base>/v/<code>`; the public page shows authenticity, supplier, recall status and latest linked screening.
* **Storage sensors**: devices are registered by an admin and receive an HMAC token; readings are posted over HTTP; `status` summarises the last 24 h (hours warm and humid) and returns advice.
* **Data**: SQLite for development, PostgreSQL via `DATABASE_URL`; tables `tests`, `batches`, `devices`, `readings`. Tables are created automatically (no migration tool in v1).

## Security model (prototype)
Read endpoints of farm data and all writes require `X-API-Key` (shared secret). A single shared key in a phone app is **not** real per-user authentication; production needs per-farmer or per-officer accounts (OIDC), rate limiting and TLS.
Public endpoints: `/health`, `/api/analyze*` (stateless, stores nothing), `/api/verify/*`, `/v/*`. Uploads are size-limited and verified as images. Page output is HTML-escaped.
