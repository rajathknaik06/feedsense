# User guide

## For farmers (phone app)
**First time:** open the web address you were given in Chrome, tap *Add to home screen*. After the first load the app works **without internet**. Choose your language at the top right (English, हिन्दी, ಕನ್ನಡ, தமிழ், తెలుగు). Use **Read aloud** to hear the advice.

**Testing a feed (Feed test tab)**
1. Choose the *Feed type*.
2. Load the sensor scan (CSV from your handheld sensor). *Demo samples* are simulated and only for practice.
3. Optional extra checks that make the result more reliable:
   * **Washing test** (for sand): stir 100 g of feed in a jar of water, let it settle for 5 minutes, weigh the sand at the bottom, enter the percentage of the sample weight.
   * **Urea strip** and **mycotoxin strip** results, if you have the strips.
   * **Photo** of the feed: daylight, no shadow, 20-30 cm.
4. Press **Analyze**. The colour at the top says **Danger / Warning / Note / Good**. Read the advice from the top; the most serious items come first.
5. **Save result** keeps it on your phone; it uploads automatically when you are online (History tab shows *waiting to sync* / *synced*).

**Silage tab:** measure pH (pocket meter) and dry matter if you can, note how much warmer the silage is than the air, tick any smell/appearance problems, press **Check**. **Storage tab:** enter temperature, humidity, feed moisture and days stored.

**Important:** this is a *screening* tool. If it says Danger (urea, mould, toxins, unsafe silage) do **not** feed the animals until it has been confirmed by a laboratory or a veterinarian. A "Good" result is not a guarantee of safety. The banner says the demo models were trained on simulated data - they are not ready for real decisions until re-trained with real data.

**Settings tab:** farm name, village, district and the access key from your extension officer (so your tests can be sent to the monitoring dashboard).

## For extension officers / supervisors (`/admin`)
* Enter the access key, press **Load**: tests per day, overall results, adulteration flags by village, recent tests.
* **New batch / QR label:** enter product, supplier, lot; the system creates a batch id and a QR code (right-click the image to save/print). Scanning it opens a public page showing *AUTHENTIC / RECALLED* and the latest linked screening result. A forged code shows *NOT VERIFIED*.
* **Recall:** enter the batch id and a reason; the QR page then shows RECALLED.
* **Register storage sensor:** gives a device token to put into the sensor firmware (see `docs/SENSOR_INTEGRATION.md`).

## For administrators
Set the secrets in `.env` (see `docs/DEPLOYMENT.md`). **Never reuse the example keys.** Changing `FEEDSENSE_SECRET` invalidates every printed QR label and device token.
