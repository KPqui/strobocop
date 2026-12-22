"""Works out the evenings in advance for the device: DATA/fixtures.json + state.json -> plan.txt + conf.json (private)."""
import datetime
import time

import engine as E
import vacation

MODELS = {   # pins as in M5Stack's documentation
    "atom-lite": {"name": "M5Stack Atom Lite", "pins": {"button": 39, "neopixel": 27}},
    "atoms3-lite": {"name": "M5Stack AtomS3 Lite", "pins": {"button": 41, "neopixel": 35}},
    "stickc-plus2": {"name": "M5StickC Plus2", "pins": {"button": 37, "led": 19, "rtc": [21, 22], "hold": 4}},
    "other": {"name": "other ESP32 board", "pins": {"button": 0}},
}


def lamps(fixtures):
    """(lamps for the device, names of lamps it can't control)."""
    out, no = [], []
    for f in fixtures:
        wiz = f.get("driver") == "wiz" or str(f.get("model", "")).upper().startswith("WIZ")
        mac = "".join(c for c in str(f.get("mac") or "").lower() if c in "0123456789abcdef")
        if wiz and mac:
            out.append({"id": f["id"], "name": f.get("name", f["id"]), "kind": "wiz", "mac": mac})
        elif not wiz and f.get("address"):
            out.append({"id": f["id"], "name": f.get("name", f["id"]), "kind": "govee", "address": f["address"],
                        "color_cmd": f.get("color_cmd") or "B", "bri_scale": f.get("bri_scale")})
        else:
            no.append(f.get("name", f["id"]))
    return out, no


def plan_lines(fixtures, state, first, days):
    """["<unix time> <lamp number> <level>"], sorted: the evenings of `days` days from `first`, each with its morning."""
    ls, _ = lamps(fixtures)
    num = {l["id"]: i for i, l in enumerate(ls)}
    sl = dict(E.default_state()["sleep"], **(state.get("sleep") or {}))
    cfg = dict(state.get("vacation") or {}, tv=False)          # no TV flicker: too many commands for the bulbs
    use = [f for f in fixtures if f["id"] in num]
    ch = []
    for k in range(days):
        day = first + datetime.timedelta(days=k)
        noon = time.localtime(time.mktime((day.year, day.month, day.day, 12, 0, 0, 0, 0, -1)))
        for e in vacation.plan(day, use, cfg, E.sunset_hour(sl["lat"], sl["lon"], noon)):
            for h, lv in ((e["a"], round(e["level"] * 100)), (e["b"], 0)):
                m = round(h * 60)                              # local wall clock, so a summer time change is right
                t = time.mktime((day.year, day.month, day.day, 0, m, 0, 0, 0, -1))
                ch.append((int(t), 1 if lv else 0, num[e["lamp"]], lv))     # off first, if both fall on one minute
    return ["%d %d %d" % (t, i, lv) for t, _, i, lv in sorted(ch)]


def conf(fixtures, model, wifi, made):
    return {"lamps": lamps(fixtures)[0], "pins": MODELS[model]["pins"], "wifi": wifi, "made": int(made)}
