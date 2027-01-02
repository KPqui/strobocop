"""Works out a year of evenings in advance for the device: DATA/fixtures.json + state.json -> sundown.txt, plan.txt (vacation)
and conf.json (all private)."""
import datetime
import secrets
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
            continue
        out[-1].update({k: f[k] for k in ("trim", "low", "gain", "tint") if f.get(k) is not None}, room=f.get("room") or "music")
    return out, no


def sundown_lines(state, first, days):
    """["<unix time> 0 <level> <r> <g> <b>"]: SUNDOWN of `days` evenings, a line for every change you can see."""
    sl = {**E.default_state()["sleep"], **(state.get("sleep") or {}), "tonight": None}
    out = []
    for k in range(days):
        day = first + datetime.timedelta(days=k)
        noon = int(time.mktime((day.year, day.month, day.day, 12, 0, 0, 0, 0, -1)))
        last, seen = (0, 0, 0, 0), 0.0
        for t in range(noon, noon + 18 * 3600, 120):
            rgb, lv, _ = E.sundown_level(sl, time.localtime(t))
            lv = E.lifted(lv)
            new, s = (round(lv), *map(round, rgb)), (lv / 100) ** (1 / E.GAMMA)
            if not new[0]:
                new = (0, 0, 0, 0)
            if bool(new[0]) != bool(last[0]) or new[0] and (abs(s - seen) >= 0.025 or max(abs(a - b) for a, b in zip(new[1:], last[1:])) >= 10):
                out.append("%d 0 %d %d %d %d" % (t, *new))
                last, seen = new, s
        if last[0]:                                            # bedtime set after 6 in the morning
            out.append("%d 0 0 0 0 0" % (noon + 18 * 3600))
    return out


def tonight(sl, now):
    """A bedtime moved for tonight, for the device: (from, usual, bed, usual bed) in unix time. What the usual evening shows
    between "usual" and "usual bed" is played between "from" and "bed". All 0 = not moved."""
    t = E.sundown_times(sl, time.localtime(now))
    if t["bed"] == t["base_bed"] and not t["au"]:
        return 0, 0, 0, 0
    usual = t["sunset"] + t["au"] * (t["base_bed"] - t["sunset"])
    return tuple(round(now + (h - t["now"]) * 3600) for h in (t["ah"], usual, t["bed"], t["base_bed"]))


def moved_there(sl, now, a, b, c, d):
    """The other way round: tonight was moved on the device's page. Changes the "sleep" settings."""
    t = E.sundown_times(sl, time.localtime(now))
    ss, bed = t["sunset"], t["base_bed"]
    sl.pop("tonight", None)
    if a < c and b < d and abs(c - d) < 8 * 3600 and abs(a - now) < 86400:
        hour = lambda x: t["now"] + (x - now) / 3600
        ah, au = (hour(a), min(0.99, (hour(b) - ss) / (bed - ss))) if hour(b) > ss else (ss, 0.0)     # before sunset the curve has not begun
        new = max(bed + (c - d) / 3600, ah + 0.1)                             # lights out moved by this much, so bedtime too
        sl["tonight"] = {"day": t["day"], "bed": round(new, 4), "ah": round(ah, 4), "au": round(au, 4)}
        if new > t["now"]:
            sl["asleep"] = sl["done"] = False


def plan_lines(fixtures, state, first, days):
    """["<unix time> <lamp number> <level>"], sorted: the evenings of `days` days from `first`, each with its morning."""
    ls, _ = lamps(fixtures)
    num = {l["id"]: i for i, l in enumerate(ls)}
    sl = dict(E.default_state()["sleep"], **(state.get("sleep") or {}))
    cfg = dict(state.get("vacation") or {}, tv=True)
    wiz = {l["id"] for l in ls if l["kind"] == "wiz"}           # only these can play TV: no pairing, commands cost nothing
    use = [f for f in fixtures if f["id"] in num]
    ch = []
    for k in range(days):
        day = first + datetime.timedelta(days=k)
        noon = time.localtime(time.mktime((day.year, day.month, day.day, 12, 0, 0, 0, 0, -1)))
        for e in vacation.plan(day, use, cfg, E.sunset_hour(sl["lat"], sl["lon"], noon)):
            tv = " 1 1 1" if e["kind"] == "TV" and e["lamp"] in wiz else ""
            for h, lv in ((e["a"], round(e["level"] * 100)), (e["b"], 0)):
                m = round(h * 60)                              # local wall clock, so a summer time change is right
                t = time.mktime((day.year, day.month, day.day, 0, m, 0, 0, 0, -1))
                ch.append((int(t), 1 if lv else 0, num[e["lamp"]], "%d%s" % (lv, tv if lv else "")))     # off first, if both fall on one minute
    return ["%d %d %s" % (t, i, lv) for t, _, i, lv in sorted(ch)]


def conf(fixtures, model, wifi, made, key=None, secret=None):
    return {"lamps": lamps(fixtures)[0], "pins": MODELS[model]["pins"], "wifi": wifi, "made": int(made),
            "key": key or secrets.token_urlsafe(8), "secret": secret or secrets.token_hex(32)}
