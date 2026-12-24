# Translation review

The Hindi, Kannada, Tamil and Telugu texts (`feedsense/i18n/*.json`, 161 strings each) were drafted by an AI model and have **not** been reviewed by native speakers or agricultural-extension staff. Do not ship them to farmers before review.

**How to review:** open `en.json` next to `hi.json` / `kn.json` / `ta.json` / `te.json`; each line is `"key": "text"`. Check meaning, tone (simple, respectful, spoken style), local dairy/feed vocabulary, and units. Keep placeholders such as `{cp}`, `{score}`, `{temp_rise}` exactly as they are.
`python -m pytest tests/test_rules.py -k translations` and `npm test` fail if a key or placeholder is missing, so edits are safe.

**Terms most likely to need local wording:** silage / sailej, "dry matter", NDF / ADF fibre, ash (minerals), crude protein, urea adulteration, "washing test", mycotoxin, "inoculant", "oil cake" names (groundnut, soybean, mustard, cottonseed), "compounded cattle feed", pH.
Numbers are shown with Western digits in every language; change `fmt` if you prefer native digits.
