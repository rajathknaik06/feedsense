# Safety and limitations

## What the app must never be used for
* Deciding on its own that a feed is safe. A "Good" result only means "no problem found by these screening checks".
* Legal action, compensation or supplier penalties - those need an accredited laboratory.
* Toxin certification: **no spectral toxin detection is claimed**. Aflatoxin/mycotoxin outputs come from a test strip you perform and from a heuristic risk score (heat, humidity, wet feed, storage time, visible mould).

## Known limitations of this prototype
| Area | Limitation |
|---|---|
| Data | All models are trained on simulated spectra/lab values; accuracy on real feed is unknown |
| Nutrients | Ash and ADF are weakly predicted (simulated RPD 1.5 / 2.6); minerals such as Ca and P are not estimated; ME uses an illustrative equation |
| Adulteration | Simulated positive predictive value ~0.69 at 10% prevalence; sand is not reliably detectable by NIR below ~15% (use the washing test); other adulterants (melamine, ammonium salts, starch, ...) are not modelled |
| Sensors | Needs a 900-1700 nm sensor producing 128-channel absorbance; calibration transfer between sensors is not solved; no BLE/USB link; no hardware or firmware was built or tested |
| Photo model | Trained on synthetic textures only; colour statistics are easily fooled by lighting, dyes, pellets; treat as a prompt for human inspection |
| Strip reader | Tested on synthetic strip images only; kit-specific thresholds must be calibrated |
| Silage | Rule-based; no volatile fatty acid / lactic acid / ammonia-N measurement; thresholds are generic guidance values |
| Advisories | Typical ranges in `feed_targets.json` are illustrative; supplement suggestions use dry-matter Pearson-square arithmetic and ignore palatability, price and ration balancing |
| Languages | Translations were machine-drafted and **not reviewed by native speakers or agricultural extension staff** (`docs/TRANSLATION_REVIEW.md`); read-aloud depends on the voices installed on the phone |
| Security | One shared API key; no per-user accounts, rate limiting or audit log; storage-sensor token is a bearer secret |
| Ops | No migrations tool; Docker/Compose/CI were not executed during development; no push notifications/SMS alerts |

## Human-in-the-loop by design
Every result ends with the screening disclaimer; adulteration or unusual-spectrum results suppress the nutrient numbers instead of showing misleading ones; manual confirmatory tests (washing, urea strip, mycotoxin strip) can override or support the automatic result; the server re-computes every synced test itself.
