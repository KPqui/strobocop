# STROBOCOP · UNIT SC-808

Local light control for KP's room: Govee bulbs driven straight from the PC over Bluetooth.
No Govee app, no cloud, no account. A PC app plus a phone remote with the same controls.

- **MOOD**: lighting curves over the evening (intensity, warmth, colour) with soft drift and breathing.
- **RAVE**: follows the music. FX layers per fixture group (stab, flag run, chase, pulse, strobe, drift),
  triggered by kick / snare / hat / bar, synced across fixtures serial, parallel, bounce or random,
  with phase spread and stab-to-smooth decay. Executors for hits (white hit, blackout, ...).

Design mockup: https://claude.ai/artifact/EfeLPNRMZ72GEwmJAX3DRK

## Run it (Windows)

1. Download this repo (green **Code** button > Download ZIP) and unzip it somewhere, e.g. `Documents\Strobocop`.
2. Double-click `desktop\Strobocop.bat`. The first start installs Python parts (a few minutes).
   Every start checks GitHub and updates itself; your settings in `desktop\DATA` are never touched.
3. Windows Firewall asks about Python: allow **Private networks** only. That lets your phone connect at home.
4. The control page opens in your browser. The **PHONE REMOTE** box shows a link: open it on your phone
   (same Wi-Fi) and "Add to Home Screen". The link holds a pairing key, so other devices on the
   network can't control the lights without it.

It starts in **simulator** mode: nothing is sent to bulbs until `desktop\DATA\fixtures.json` is set up.

## Connect the bulbs

1. Close the Govee app on your phone (it can hold the Bluetooth connection).
2. Run `tools\ble_probe.py` (`py -m pip install bleak`, then `py tools\ble_probe.py`). Note each bulb's
   address and which colour variant (A, B or C) worked.
3. In `desktop\DATA\fixtures.json`: set `"driver": "govee_ble"`, fill in each `address` and `color_cmd`.
4. Restart STROBOCOP.

## Layout

```
desktop/Strobocop.bat        launcher (sets up Python the first time)
desktop/app/server.py        local web server + show loop (40 fps)
desktop/app/engine.py        MOOD curves and RAVE layer engine -> one colour per fixture
desktop/app/audio.py         kick detection from PC sound (loopback) or a mic
desktop/app/drivers/         sim (no hardware) and govee_ble
desktop/app/static/          the control page (PC and phone)
desktop/DATA/                your settings, pairing key, log (not in git)
tools/ble_probe.py           finds bulbs and tests Bluetooth control
```

## Not done yet

- The full mockup UI (curve editor, FX matrix, pixel fonts). The current page is a working control surface.
- Phone as microphone: browsers only allow the mic on HTTPS, so this needs a local certificate step.
- Matter for the H600Cs, if Bluetooth turns out too slow for them.
