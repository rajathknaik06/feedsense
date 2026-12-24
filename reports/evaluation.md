# FeedSense evaluation (SIMULATED data)

> All numbers below come from simulated spectra and lab values. They show that the pipeline works and how to evaluate it; they are NOT the accuracy you will get on real feed. Re-train and re-evaluate with real data before any farmer-facing claim.

## Nutrient prediction (PLS regression, held-out lots, genuine feed)

| Target | RMSEP | R2 | RPD | bias | PLS comps | Ridge RMSEP | PCA+GBM RMSEP |
|---|---|---|---|---|---|---|---|
| moisture | 2.60 | 0.993 | 12.0 | -0.02 | 8 | 2.55 | 1.22 |
| cp | 2.09 | 0.952 | 4.5 | -0.31 | 9 | 2.08 | 1.78 |
| ndf | 3.96 | 0.943 | 4.2 | +0.00 | 7 | 3.99 | 3.37 |
| adf | 4.62 | 0.851 | 2.6 | +0.04 | 5 | 4.74 | 3.12 |
| ash | 2.33 | 0.562 | 1.5 | -0.17 | 7 | 2.27 | 1.53 |
| ee | 0.44 | 0.962 | 5.1 | -0.01 | 15 | 0.41 | 0.59 |
| me | 0.41 | 0.953 | 4.6 | +0.01 | None | 0.41 | 0.37 |

RPD = SD of reference values / RMSEP (> 3 is usually regarded as adequate for screening, > 5 for quality control).

## Adulteration detection (RandomForest on pre-processed spectrum + PCA scores + Q/T2 + feed type)

* Accuracy 0.710, macro-F1 0.691; any-adulteration recall 0.816, false-positive rate 0.101
* Baseline logistic regression on PCA scores: accuracy 0.224
* Detection limit (smallest level bin with >= 90% flagged): urea 2%, sand 15%

| Class | Precision | Recall | n |
|---|---|---|---|
| pure | 0.350 | 0.899 | 119 |
| urea | 0.794 | 0.761 | 360 |
| sand | 0.907 | 0.632 | 416 |
| both | 0.803 | 0.682 | 305 |

At a realistic 10% adulteration prevalence (n=1500): recall 0.84, false-positive rate 0.041, **positive predictive value 0.69** - i.e. a 'suspected adulteration' alert is right about that share of the time, which is why the app words it as a screening result and asks for a confirmatory test.

Spectral outlier flag (PCA Q / T2 at the 99th percentile of valid pure lots): false positives 0.005; detection rate urea 0.61, sand 0.04, both 0.67.

## Effect of adulteration on the nutrient estimate (bias vs lab value of the genuine feed)

| Sample class | CP bias | ash bias | moisture bias |
|---|---|---|---|
| pure | -0.13 | -0.41 | +0.21 |
| urea | -10.08 | +0.83 | -11.57 |
| sand | -0.10 | -0.21 | +0.09 |
| both | -11.11 | +1.04 | -13.08 |

## Second instrument (calibration transfer)

Models trained on device A were applied to simulated device B (wavelength shift 1.6 nm, gain, extra noise). Slope/bias correction from 24 reference samples:

| Target | RMSEP before | RMSEP after | R2 before | R2 after |
|---|---|---|---|---|
| moisture | 3.63 | 2.83 | 0.985 | 0.991 |
| cp | 4.33 | 3.61 | 0.802 | 0.863 |
| ndf | 6.68 | 5.17 | 0.846 | 0.908 |
| adf | 5.21 | 5.17 | 0.824 | 0.827 |
| ash | 3.04 | 2.56 | 0.224 | 0.452 |
| ee | 1.06 | 0.69 | 0.790 | 0.911 |
| me | 0.84 | 0.60 | 0.817 | 0.906 |

Adulteration accuracy on device B without any correction: 0.685; outlier-flag rate on pure device-B samples: 0.049.

## Vision (mould / spoilage)

Synthetic-only accuracy 0.962. trained and tested on synthetic textures: demonstrates the pipeline, NOT real-world accuracy.

Plots: `nutrient_predictions.png`, `adulteration.png`.