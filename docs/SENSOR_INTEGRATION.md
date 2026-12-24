# Sensor integration

## 1. NIR spectrometer -> app
The app imports a **CSV** produced by your handheld sensor (or its companion software):
* 128 numbers covering 900-1700 nm, one per line **or** one row of 128 values **or** two columns "wavelength,value" (the last numeric column is used); header lines are ignored.
* Values must be **absorbance** (log10(1/R)). If the file holds reflectance, tick "File has reflectance values".
* A sensor with a different wavelength range or channel count must be resampled onto `feedsense.config.WAVELENGTHS` and the models re-trained on that sensor's own spectra. A model trained on one sensor does **not** transfer to another without calibration transfer.
* Not implemented: direct Bluetooth/USB connection from the browser (Web Bluetooth / WebUSB). Needs the vendor's protocol and real hardware to build and test.

Server-side equivalent: `POST /api/analyze` with `{"feed_type":"cattle_feed","spectrum":[...128...],"lang":"hi"}`.

## 2. Storage sensor (temperature + humidity) -> cloud
1. Admin registers the device: `POST /api/devices {"id":"shed-1","village":"Kolar"}` (needs the API key) -> returns a **token** (shown once).
2. The device posts readings every 5-15 minutes:
```bash
curl -X POST https://your-host/api/devices/shed-1/readings -H "X-Device-Token: <token>" -H "Content-Type: application/json" \
     -d '{"temp_c": 29.5, "humidity_pct": 81, "moisture_pct": 13.2}'
```
3. `GET /api/devices/shed-1/status?lang=te` (API key) returns the hours in the last 24 h that were warm (> 25 C) and humid (> 70%), the risk level and advice. A dashboard/SMS/WhatsApp alert on "high" is the natural next step (not built).

Arduino-style sketch for an ESP32 + DHT22 (**untested - no hardware was available**):
```cpp
#include <WiFi.h>
#include <HTTPClient.h>
#include <DHT.h>
DHT dht(4, DHT22);
const char* URL = "https://your-host/api/devices/shed-1/readings";
const char* TOKEN = "<token>";
void setup(){ dht.begin(); WiFi.begin("ssid","password"); while(WiFi.status()!=WL_CONNECTED) delay(500); }
void loop(){
  float t = dht.readTemperature(), h = dht.readHumidity();
  if(!isnan(t) && !isnan(h)){
    HTTPClient http; http.begin(URL); http.addHeader("Content-Type","application/json"); http.addHeader("X-Device-Token",TOKEN);
    http.POST("{\"temp_c\":"+String(t,1)+",\"humidity_pct\":"+String(h,0)+"}"); http.end();
  }
  delay(10UL*60UL*1000UL);
}
```
Use HTTPS with certificate validation in production; consider a LoRa/GSM gateway where Wi-Fi is not available.

## 3. Lateral-flow strips (mycotoxin, urea)
* Mycotoxin strips: choose the result by hand in the app (works offline), or photograph the strip (needs internet) and the server reads the control/test line ratio (`feedsense/strip.py`).
  Thresholds (`neg_ratio` 0.75, `pos_ratio` 0.35) are placeholders for a competitive-format strip - **calibrate them with your kit's known samples** and keep the strip in the frame, lines horizontal, control line on the right.
* The reader only tests the strip's validity and line intensity; it does not give a concentration.
