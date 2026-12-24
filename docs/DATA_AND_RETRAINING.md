# Data and re-training (turning the simulated prototype into a real one)

## What you need to collect
For **each feed family** you want to support (maize silage, napier silage, green fodder, straw, bran, oil cakes, compounded feed, grain):
1. **Genuine lots** (aim for 300-500 lots per family; more is better; include seasons, regions, suppliers, varieties). Take 3-5 replicate scans per lot with the real sensor (different spots, re-packed sample).
2. **Laboratory reference values for the same sub-sample**, from an accredited lab: moisture (oven), crude protein (Kjeldahl/Dumas), NDF, ADF, ash, ether extract (and ME/NEl if you want energy measured rather than derived).
3. **Adulterated samples made on purpose** (spiking a genuine lot): urea at 0.5, 1, 2, 3, 4.5, 6% and sand at 2, 5, 10, 15, 20% (and mixtures), several lots per level. This is the only honest way to measure the detection limit.
4. **Second sensor / second operator** measurements of a subset (>= 50 lots) to measure calibration transfer.
5. Optional: labelled photos (ok / mould / spoiled) in three folders, and photos of the strip brand you will use with known concentrations.

## Contract for the training data
`feedsense/train.py::load_data(seed)` returns a dict of splits. To use your data, replace that function so it returns, for each of
`train, valid, test, adult_test, device_b, device_b_adult, realistic`, a dict with:

| key | shape | meaning |
|---|---|---|
| `X` | (n, 128) | absorbance spectra on the grid `feedsense.config.WAVELENGTHS` (900-1700 nm; resample with `np.interp` if your sensor differs, absorbance = log10(1/reflectance)) |
| `lot` | (n,) | lot id (splits and cross-validation are grouped by lot) |
| `feed_type` | (n,) | one of `FEED_TYPES` |
| `cls`, `class_name` | (n,) | 0 pure, 1 urea, 2 sand, 3 both (and the matching name) |
| `urea`, `sand` | (n,) | spiked percentage of the final mixture (0 for genuine) |
| `moisture`, `cp`, `ndf`, `adf`, `ash`, `ee`, `me` | (n,) | the genuine feed's reference values (for adulterated rows: the genuine lot's values) |
| `lab_<target>` | (n,) | the measured reference value (use the same as above if you have no separate "truth") |

Split **by lot** (e.g. 70/15/15) so no lot appears in two splits. If you have no second device yet, reuse `test` for `device_b*` and ignore that report section.
A CSV loader for real data is **not included** (nothing could be tested against real files); the contract above is exactly what `simulator.simulate()` produces, so the existing tests show the shapes.

## Re-train
```bash
python -m feedsense.train                 # models/feedsense_models.json, models/model_card.json, reports/*
python scripts/make_golden.py             # refresh JS-vs-Python parity fixtures
python scripts/make_demo_samples.py       # demo samples (replace with real example spectra)
python -m pytest && npm test              # the quality gates in tests/test_models.py use simulated data; relax or replace them with gates for your real accuracy targets
```
Then bump `CACHE` in `web/sw.js` (e.g. `feedsense-v2`) so phones download the new models.

## Validation checklist before any farmer-facing claim
* Independent **test lots** never used for training or tuning; report RMSEP, bias and RPD *per feed family and per target*; compare with the lab's own repeatability.
* Report **sensitivity and false-alarm rate** for each adulterant level on spiked samples, and the positive predictive value at the prevalence you expect (see `docs/EVALUATION.md` for the method).
* Check the **outlier flag** on feeds the model has never seen (new ingredient) - it must say "unusual", not give confident numbers.
* Check **calibration transfer** to every additional sensor (the simulated second device lost much accuracy); use a slope/bias or piecewise direct standardisation procedure with reference samples.
* Re-validate each season; keep adding lots and re-train (model versioning is in `model_card.json`).
* Pilot with an extension officer and a partner lab before releasing to farmers; agree thresholds in `feed_targets.json` and `silage_rules.json` with a livestock nutritionist.
