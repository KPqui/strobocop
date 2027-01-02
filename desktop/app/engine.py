"""
STROBOCOP engine: turns the show state (MOOD curves or RAVE layers) into one colour per fixture,
many times a second. Pure Python, no hardware here: drivers take the colours and send them out.
"""
import datetime
import math
import random
import re
import time

import directors as DIR
import newyear
import vacation
import effects as FXE
import psy as PSY

COLOURS = ["#35E0FF", "#FF2E88", "#FFB000", "#9DFF3A", "#7A5CFF", "#F2F6FA"]
EASE = ["SMOOTH", "LINEAR", "STEP", "EASE IN"]


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def balance(rgb, gain):
    """COLOUR BALANCE of a lamp (gain, % per red/green/blue). It was set by eye on warm light, where some bulbs look
    greener than others; on daylight and blue the same correction turned them purple, so it fades out there."""
    m = max(rgb)
    k = max(0.0, min(1.0, ((rgb[0] - rgb[2]) / m - 0.3) / 0.3)) if m > 0 else 0.0
    return tuple(c * (1 - k * (1 - max(0.0, min(100.0, float(g))) / 100)) for c, g in zip(rgb, gain))


def kelvin_rgb(k):
    t = k / 100
    if t <= 66:
        r, g = 255, 99.47 * math.log(t) - 161.12
        b = 0 if t <= 19 else 138.52 * math.log(t - 10) - 305.04
    else:
        r = 329.7 * (t - 60) ** -0.1332
        g = 288.12 * (t - 60) ** -0.0755
        b = 255
    return tuple(max(0, min(255, v)) for v in (r, g, b))


# daylight-ish at sunset -> warm white -> incandescent -> candle -> dark red at bedtime
SUNDOWN_STOPS = [
    {"at": 0.0, "colour": "#FFE4CE", "intensity": 80},    # ~5000 K, close to the light outside
    {"at": 0.12, "colour": "#FFD1A3", "intensity": 80},   # ~4000 K
    {"at": 0.35, "colour": "#FFB46B", "intensity": 70},   # ~3000 K, incandescent
    {"at": 0.55, "colour": "#FF9329", "intensity": 50},   # ~2000 K, candle
    {"at": 0.8, "colour": "#FF5A10", "intensity": 28},
    {"at": 1.0, "colour": "#C81000", "intensity": 5},     # dark red
]
OLD_STOPS = [["#FFE4C4", 85], ["#FFB060", 65], ["#FF6A1E", 35], ["#FF2200", 4]]


VAC = vacation.Vacation()


def default_state():
    return {
        "mode": "direct",
        "direct": {"group": "C", "assign": {},
                   # gentle movement on top of the chosen colours
                   "motion": {"type": "STILL", "period": 20, "depth": 40, "spread": 90,
                              "ratio": 1.5, "index": 2.0, "hits": 3, "steps": 8, "step_s": 1.0,
                              # sync: lengths follow the tempo in musical steps instead of seconds
                              "sync": False, "period_beats": 16, "step_beats": 1}},   # assign: fixture_id -> {"type": "colour"|"white", "colour", "kelvin", "intensity"}
        "master": 100,            # MASTER 1..100 %: the one brightness over everything, applied last (Engine.level)
        "boost": 0,               # 0..100: the slider above its comfort spot, up to all the bulbs can give (Engine.boost)
        "master_global": True,    # settings without this are from before 0.40, when every page had its own master
        "snappy": False,          # True = one packet per change (faster, slightly less exact colours when dim)
        "blackout": False,
        "power": True,            # ON/OFF on PLAY: all lamps (fade out, then the bulbs are switched off)
        "lamp_off": [],
        "room_hold": {},          # rooms with their own light, picked on HOME: {room: {n, assign, motion, rotation} or {n, sundown}}
        "pin": "",                # password for ADVANCED and SETUP on phones and tablets ("" = none; the PC never asks)
        "room_level": {},         # per room, %: the slider on a room card, on every lamp of the room, lit or not (Engine._rooms)
        "work": {"ids": [], "level": 100, "kelvin": 3600},   # WORK LIGHT lamps: bright cooler white, out of every show
        "show_rooms": ["music"],
        "move_amount": 100,       # HOME's movement strength, % of each movement's own depth
        "scene_evening": False,   # HOME scenes dim like SUNDOWN and go out at bedtime, colour and movement their own
        "set_rooms": ["music"],   # the rooms a recorded set or album plays in: its own choice, music room only unless picked
        "follow_on": False,       # another app on this PC (screen visuals) may follow the set or album: off unless switched on
        "rooms_mode": "COPY",     # COPY: every room gets the main room's show by place; FLAT: one show over all of them  # rooms the RAVE / SET shows play in (others copy the main room); lamps elsewhere keep DIRECT / SUNDOWN light           # ids of single lamps switched off on the PLAY stage
        "sleep": {
            "auto": False,                          # SUNDOWN ACTIVE: takes over the lamps every evening
            "bright": 100,                          # overall brightness of the whole curve, as the eye sees it (10..150 %)
            "warm": 0,                              # warmth shift of the whole curve: -100 cooler .. +100 warmer
            "lead_min": 30, "out_min": 20, "start_elev": 10,
            # start_elev: lamps start fading in when the sun is this low (degrees), full by dark
            # (lead_min: old setting, minutes before sunset, used only if start_elev is None)
            # out_min: after bedtime the last colour fades away over this long
            "bedtime": "00:00",                     # lights are off from here
            "lat": 52.52, "lon": 13.40,             # for the sunset time; change in the page
            "curve": "SMOOTH",                      # how stops blend: SMOOTH | LINEAR | EASE IN | EASE OUT
            "stops": [dict(x) for x in SUNDOWN_STOPS],  # at: 0 = sunset, 1 = bedtime
            "fade_min": 25,
        },
        "mood": {
            "program": "WIND DOWN",
            "start_hour": 18, "length_h": 8,
            "group": "C",
            "drift": 35, "breathe": 8, "period": 60, "wave": "SERIAL",
            "tint": "#7A5CFF",
            "lanes": {
                # keys: [hours from start, value, ease index into EASE]
                "intensity": {"min": 0, "max": 100, "keys": [[0, 80, 0], [2, 70, 0], [4.5, 45, 0], [6.5, 20, 0], [8, 5, 0]]},
                "warmth": {"min": 1800, "max": 6500, "keys": [[0, 4200, 0], [1.5, 3400, 0], [4, 2700, 1], [8, 2000, 0]]},
                "colour": {"min": 0, "max": 100, "keys": [[0, 0, 0], [3, 10, 0], [5, 35, 2], [8, 60, 0]]},
            },
        },
        "rave": {
            "bpm": 128.0,
            "bpm_lock": False,        # True = typed/tapped tempo wins over the detected one
            "auto_one": True,
            "fills": {"mode": "CHANGE", "style": "AUTO"},   # FILL into each change (rotation / arrangement / cue)         # find the 1 by itself from where the track's sections change
            "psy": {"on": False, "mode": "DRIFT", "amount": 50, "bars": 16},   # PSYCHEDELIC add-on (psy.py)
            "speed": 1,               # SPEED on PLAY: looks play at 1/4, 1/2, 1x or 2x the tempo
            "latency": 60,            # ms the lamps lag behind; the show runs this far ahead to land on the beat
            "floor": 0, "ceiling": 100,   # RANGE: every look is squeezed between these levels
            "dark": "BLACK",          # between hits: BLACK = colour 0,0,0 (fast, dark), DIM = dimmest step, OFF = switched off (slow)
            "palette": 0,
            "palettes": [dict(p, colours=list(p["colours"])) for p in FXE.PALETTES],
            "preset": "PRESSURE",
            "layers": [dict(x) for x in next(p for p in FXE.PRESETS if p["name"] == "PRESSURE")["layers"]],
            # ROTATION: plays the chosen looks and colours in turn, switching every N bars (on the phrase)
            "rotate": {"on": False, "looks": [], "palettes": [], "bars": 16, "order": "NEXT", "deep": 50},
            # AUTO DJ: follows the set by itself. No beat for N bars (breakdown) -> ambient look;
            # kicks back (the drop) -> the look from before, at once; silence -> slow fade to dark
            "arrange": {"on": False, "loop": True, "steps": []},
            "auto": {"on": True, "ambient_bars": 2, "ambient_look": "TIDE", "fade_bars": 16, "drop_hit": True},
        },
    }


def sunset_hour(lat, lon, lt=None, zenith=90.833):
    """Local sunset as decimal hours (sunrise equation, good to a few minutes). No internet needed.
    zenith 96 gives the end of civil dusk: properly dark outside."""
    lt = lt or time.localtime()
    n = lt.tm_yday
    lng_h = lon / 15
    t = n + ((18 - lng_h) / 24)
    m = 0.9856 * t - 3.289
    rad = math.radians
    L = (m + 1.916 * math.sin(rad(m)) + 0.020 * math.sin(rad(2 * m)) + 282.634) % 360
    ra = math.degrees(math.atan(0.91764 * math.tan(rad(L)))) % 360
    ra = (ra + (math.floor(L / 90) * 90 - math.floor(ra / 90) * 90)) / 15
    sin_dec = 0.39782 * math.sin(rad(L))
    cos_dec = math.cos(math.asin(sin_dec))
    cos_h = (math.cos(rad(zenith)) - sin_dec * math.sin(rad(lat))) / (cos_dec * math.cos(rad(lat)))
    if cos_h < -1 or cos_h > 1:      # polar day/night
        return 18.0
    h = math.degrees(math.acos(cos_h)) / 15
    ut = (h + ra - 0.06571 * t - 6.622 - lng_h) % 24
    return (ut + lt.tm_gmtoff / 3600) % 24


def hhmm(text):
    hh, mm = (text or "00:00").split(":")
    return int(hh) + int(mm) / 60


def ease(u, curve):
    if curve == "LINEAR":
        return u
    if curve == "EASE IN":
        return u * u
    if curve == "EASE OUT":
        return 1 - (1 - u) * (1 - u)
    return u * u * (3 - 2 * u)


GAMMA = 2.2      # eyes see brightness roughly as level^(1/2.2): fades are planned in "seen" brightness


def _monotone(xs, ys):
    """Slopes for a smooth curve through the points that never overshoots (Fritsch-Carlson)."""
    n = len(xs)
    d = [(ys[i + 1] - ys[i]) / max(1e-9, xs[i + 1] - xs[i]) for i in range(n - 1)]
    m = [d[0]] + [0.0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2 for i in range(1, n - 1)] + [d[-1]]
    for i in range(n - 1):
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / d[i], m[i + 1] / d[i]
        h = a * a + b * b
        if h > 9:
            t = 3 / math.sqrt(h)
            m[i], m[i + 1] = t * a * d[i], t * b * d[i]
    return m


def _hermite(xs, ys, ms, x):
    i = max(0, min(len(xs) - 2, next((j for j in range(len(xs) - 1) if x <= xs[j + 1]), len(xs) - 2)))
    h = max(1e-9, xs[i + 1] - xs[i])
    t = (x - xs[i]) / h
    t2, t3 = t * t, t * t * t
    return ((2 * t3 - 3 * t2 + 1) * ys[i] + (t3 - 2 * t2 + t) * h * ms[i]
            + (-2 * t3 + 3 * t2) * ys[i + 1] + (t3 - t2) * h * ms[i + 1])


def sleep_colour(sl, u):
    """Colour and intensity at position u (0 = sunset, 1 = bedtime) along the stops.
    SMOOTH = one continuous curve through all stops (no pause or bend at a stop);
    brightness is blended as the eye sees it, so the dim end fades as evenly as the bright part."""
    st = sorted(sl["stops"], key=lambda x: x["at"])
    curve = sl.get("curve", "SMOOTH")
    xs = [x["at"] for x in st]
    chans = [[hex_rgb(x["colour"])[c] for x in st] for c in range(3)]
    seen = [(max(0, x["intensity"]) / 100) ** (1 / GAMMA) for x in st]
    if len(st) == 1 or u <= xs[0]:
        rgb, p = tuple(ch[0] for ch in chans), seen[0]
    elif u >= xs[-1]:
        rgb, p = tuple(ch[-1] for ch in chans), seen[-1]
    elif curve == "SMOOTH":
        xs2 = list(xs)
        for i in range(1, len(xs2)):           # stops on the same spot: nudge apart
            xs2[i] = max(xs2[i], xs2[i - 1] + 1e-4)
        rgb = tuple(max(0, min(255, _hermite(xs2, ch, _monotone(xs2, ch), u))) for ch in chans)
        p = max(0.0, _hermite(xs2, seen, _monotone(xs2, seen), u))
    else:
        for i in range(len(st) - 1):
            if u <= xs[i + 1]:
                break
        k = ease((u - xs[i]) / max(1e-6, xs[i + 1] - xs[i]), curve)
        rgb = tuple(ch[i] + (ch[i + 1] - ch[i]) * k for ch in chans)
        p = seen[i] + (seen[i + 1] - seen[i]) * k
    return rgb, 100 * p ** GAMMA


def sleep_position(sl, lt=None):
    """(u, info) for now: u<0 before sunset, 0..1 during, >1 after bedtime."""
    lt = lt or time.localtime()
    h = lt.tm_hour + lt.tm_min / 60 + lt.tm_sec / 3600
    ss = sunset_hour(sl["lat"], sl["lon"], lt)
    bt = hhmm(sl["bedtime"])
    if bt <= ss:
        bt += 24
    if h < ss - 6:              # early morning still belongs to last night
        h += 24
    return (h - ss) / (bt - ss), ss, bt % 24


def sundown_shift(sl, rgb, inten):
    """Apply the SUNDOWN offsets: same curve, warmer/cooler and brighter/darker."""
    w = max(-100, min(100, float(sl.get("warm", 0)))) / 100
    if w:
        k = 6500 - w * 4600 if w > 0 else 6500 - w * 5500     # warmer towards ~1900 K, cooler towards ~12000 K
        t, ref = kelvin_rgb(k), kelvin_rgb(6500)
        m = max(rgb) or 1
        rgb = tuple(c * a / max(1, b) for c, a, b in zip(rgb, t, ref))
        m2 = max(rgb) or 1
        rgb = tuple(min(255, c * m / m2) for c in rgb)        # keep the brightest channel where it was
    b = max(0.1, min(1.5, float(sl.get("bright", 100)) / 100))
    return rgb, min(100.0, inten * b ** GAMMA)


def sundown_times(sl, lt=None):
    """Tonight's timeline in decimal hours: fade-in start, sunset, dark, bedtime, and now (all on one axis)."""
    lt = lt or time.localtime()
    h = lt.tm_hour + lt.tm_min / 60 + lt.tm_sec / 3600
    ss = sunset_hour(sl["lat"], sl["lon"], lt)
    dark = sunset_hour(sl["lat"], sl["lon"], lt, 96)
    if dark < ss:
        dark += 24
    dark = min(dark, ss + 1.5)
    el = sl.get("start_elev")
    if el is not None:
        # start when the sun sinks below this height: the room starts losing daylight long before sunset
        # (in Berlin's winter that's early afternoon). Never later than 30 min before, never over 4 h before.
        st = sunset_hour(sl["lat"], sl["lon"], lt, 90 - float(el))
        start = min(ss - 0.5, max(ss - 4.0, st if st < ss else ss - 2.0))
    else:
        start = ss - sl.get("lead_min", 30) / 60
    bt = hhmm(sl["bedtime"])
    if bt <= ss:
        bt += 24
    early = h < ss - 6
    if early:                   # early morning still belongs to last night
        h += 24
    t = {"start": start, "sunset": ss, "dark": max(dark, ss + 0.1), "bed": bt, "base_bed": bt, "now": h,
         "day": evening_day(lt, early), "ah": ss, "au": 0.0}
    tn = sl.get("tonight") or {}
    if tn.get("day") == t["day"] and tn.get("bed"):
        # LATER / EARLIER TONIGHT: bedtime moved for this evening only. From the moment it was moved the rest of
        # the curve is stretched (or squeezed) to the new bedtime, so nothing jumps and the deep late colours last longer
        t["bed"] = float(tn["bed"])
        t["ah"], t["au"] = float(tn.get("ah", ss)), float(tn.get("au", 0.0))
    return t


def evening_day(lt, early):
    """Which evening it is ("2026-12-19"); after midnight it is still yesterday's evening."""
    sec = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 12, 0, 0, 0, 0, -1)) - (86400 if early else 0)
    return time.strftime("%Y-%m-%d", time.localtime(sec))


def sundown_u(t, h=None):
    """Position on the stops (0 = sunset, 1 = bedtime) at hour h, following tonight's moved bedtime if any."""
    h = t["now"] if h is None else h
    ss, ah, au, bed = t["sunset"], t["ah"], t["au"], t["bed"]
    if h >= ah:
        return au + (1 - au) * (h - ah) / max(1e-6, bed - ah)
    return au * (h - ss) / max(1e-6, ah - ss) if ah > ss else (h - ss) / max(1e-6, bed - ss)


def sundown_du(t):
    """How fast u moves near bedtime (per hour): the lights-out fade continues at this speed."""
    return (1 - t["au"]) / max(1e-6, t["bed"] - t["ah"])


def sundown_phase(sl, lt=None):
    """(phase, weight, u): how much SUNDOWN owns the lamps right now (0..1) and where it is on the stops."""
    t = sundown_times(sl, lt)
    h = t["now"]
    u = sundown_u(t)
    if h < t["start"]:
        return "WAITING", 0.0, u
    if h < t["dark"]:
        return "FADING IN", ease((h - t["start"]) / (t["dark"] - t["start"]), "SMOOTH"), u
    if h < t["bed"]:
        return "RUNNING", 1.0, u
    out_h = sl.get("out_min", 20) / 60
    if h < t["bed"] + out_h:                   # after bedtime: dark red slides softly to nothing
        return "LIGHTS OUT", 1.0 - (h - t["bed"]) / max(1e-6, out_h), u
    return "BEDTIME", 1.0, u


def sundown_level(sl, lt):
    """What SUNDOWN shows at local time lt, starting from a dark room: (rgb, intensity %, phase). Same maths as
    Engine._sleep (fade-in, the stops curve, offsets, lights-out), without touching any state."""
    phase, w, u = sundown_phase(sl, lt)
    if phase in ("WAITING", "BEDTIME"):
        return (0, 0, 0), 0.0, phase
    rgb, inten = sleep_colour(sl, min(1.0, max(0.0, u)))
    rgb, inten = sundown_shift(sl, rgb, inten)
    if phase == "LIGHTS OUT":
        _, i1 = sleep_colour(sl, 1.0)
        _, i0 = sleep_colour(sl, 0.99)
        s1, s0 = (i1 / 100) ** (1 / GAMMA), (i0 / 100) ** (1 / GAMMA)
        t = sundown_times(sl, lt)
        per_out = (s0 - s1) / 0.01 * sundown_du(t) * sl.get("out_min", 20) / 60
        m0 = -min(3.0, per_out / max(1e-6, s1))
        x = 1.0 - w
        f = (2 * x ** 3 - 3 * x * x + 1) + (x ** 3 - 2 * x * x + x) * m0
        inten *= max(0.0, f) ** GAMMA
    elif phase == "FADING IN":
        inten *= w ** GAMMA
    return rgb, inten, phase


def evening_factor(sl, lt):
    """How bright a scene that follows the evening is at lt: 1 by day, down SUNDOWN's curve, 0 as it goes out;
    None = the night (after lights out, before morning)."""
    phase, _, u = sundown_phase(sl, lt)
    if phase == "WAITING":
        return 1.0
    if phase == "BEDTIME":
        return 1.0 if 5 <= lt.tm_hour < 17 else None       # (in summer "last night" lasts into the afternoon)
    full = sundown_shift(sl, *sleep_colour(sl, 0.0))[1] or 1
    now = sundown_level(sl, lt)[1] if phase == "LIGHTS OUT" else sundown_shift(sl, *sleep_colour(sl, min(1.0, max(0.0, u))))[1]
    return min(1.0, now / full)


def in_range(v, low, high):
    """A lamp's light inside its own range: full strength lands on high, the dimmest lit on low, black stays black."""
    m = max(v) / 255
    if m <= 0 or not low and high >= 1:
        return v
    floor = min(low, high) * min(1.0, m / 0.04)            # a fade to black still ends in black
    return tuple(c * (floor + (high - floor) * m) / m for c in v)


FLICK_S = 300                   # s: light after a flick of the wall switch


def flick_colour(r, g, b):
    """SUNDOWN's colour, but at least as yellow as a candle: deep red is no light to do things by."""
    return (255, max(g, 120), max(b, 34)) if r else (255, 150, 62)


def sparkle(i, t, rate):
    """0..1 for lamp i at time t: a new random glow `rate` times a second, melting into the next (never a hard flash)."""
    k = int(t * rate)
    x = t * rate - k
    a, b = (random.Random(i * 7919 + j).random() for j in (k, k + 1))
    return a + (b - a) * x * x * (3 - 2 * x)


def sundown_lift(inten):
    """SUNDOWN at the comfort spot of MASTER: how much of BOOST (0..1) is in it. The early evening is bright (all the lamps give
    in this colour, a touch of white), towards bedtime less and less, and nothing when the lights are low: it stays dark late."""
    return 0.625 * max(0.0, min(1.0, (inten - 20) / 40))


def lifted(inten):
    """What SUNDOWN's intensity (0-100) becomes with it."""
    up = min(1.0, 2 * sundown_lift(inten))
    return inten + up * max(0.0, 100 - inten)


def sundown_curve(sl, n=240):
    """Tonight's whole SUNDOWN as the lamps will show it: from a bit before the fade-in to after lights out."""
    lt = time.localtime()
    t = sundown_times(sl, lt)
    mid = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    if lt.tm_hour + lt.tm_min / 60 < t["sunset"] - 6:     # after midnight: tonight started yesterday
        mid -= 86400
    h0, h1 = t["start"] - 0.4, t["bed"] + sl.get("out_min", 20) / 60 + 0.25
    pts = []
    for i in range(n):
        h = h0 + (h1 - h0) * i / (n - 1)
        rgb, inten, ph = sundown_level(sl, time.localtime(mid + h * 3600))
        pts.append([round(h, 4), "#%02x%02x%02x" % tuple(int(max(0, min(255, c))) for c in rgb), round(inten, 2)])
    return {"h0": h0, "h1": h1, "start": t["start"], "sunset": t["sunset"], "dark": t["dark"], "bed": t["bed"],
            "out": t["bed"] + sl.get("out_min", 20) / 60, "now": t["now"], "pts": pts, "gamma": GAMMA}


def rgb_hsv(rgb):
    r, g, b = (c / 255 for c in rgb)
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    h = 0.0
    if d:
        if mx == r:
            h = ((g - b) / d) % 6
        elif mx == g:
            h = (b - r) / d + 2
        else:
            h = (r - g) / d + 4
    return (h * 60) % 360, (d / mx if mx else 0), mx


def hsv_rgb(h, s, v):
    def f(n):
        k = (n + h / 60) % 6
        return v - v * s * max(0, min(k, 4 - k, 1))
    return tuple(f(n) * 255 for n in (5, 3, 1))


def euclid(hits, steps):
    """Bjorklund-style evenly spread pattern, e.g. (3, 8) -> x..x..x."""
    hits = max(0, min(hits, steps))
    return [1 if (i * hits) % steps < hits else 0 for i in range(steps)]


BEAT_DIVS = [0.25, 0.5, 1, 2, 4, 8, 16, 32, 64]          # in beats: 1/16 note ... 16 bars
BEAT_LABELS = ["1/16", "1/8", "1/4", "1/2", "1 BAR", "2 BARS", "4 BARS", "8 BARS", "16 BARS"]

MOTIONS = ["STILL", "DRIFT", "BREATHE", "ROTATE", "FM", "EUCLID", "TWINKLE", "WANDER", "FOCUS", "GOLDEN", "CANDLE", "SPARKLE"]


def lane_value(lane, h):
    keys = lane["keys"]
    if h <= keys[0][0]:
        return keys[0][1]
    for a, b in zip(keys, keys[1:]):
        if h <= b[0]:
            u = (h - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 1
            e = a[2] if len(a) > 2 else 0
            if e == 0:
                u = u * u * (3 - 2 * u)
            elif e == 2:
                u = 0
            elif e == 3:
                u = u * u
            return a[1] + (b[1] - a[1]) * u
    return keys[-1][1]


class Engine:
    def __init__(self, fixtures, groups, state=None):
        self.fixtures = fixtures                       # list of dicts with "id" (only the show rooms while a show renders)
        self.all_fixtures = fixtures
        self.show_set = None
        self.vac_prev = None
        self.work_full = set()
        self.groups = groups                           # {"A": {"fixtures": [...]}, ...}
        self.state = state or default_state()
        self.t0 = time.perf_counter()
        self.step = -1
        self.flash_until = 0.0
        self.beat = 0.0                                # beat clock: beats since start, runs smoothly at the BPM
        self.beat_t = self.t0
        self.misses = 0
        self.filling = False
        self.realigned = 0.0                           # beats the 1 was moved by a press or a drop (phrase finder keeps up)
        self.taps = []
        self.kicks = 0
        self.exec = {}                                 # running executors: name -> start beat
        self.frozen = None
        self.fade = None                               # (start, seconds, from_frame) for "going to bed now"
        self.ev, self.evening_over = None, False       # a scene that follows the evening (_evening)
        self.last = {f["id"]: (0, 0, 0) for f in fixtures}

    # ---- inputs -------------------------------------------------------------
    def beat_now(self, now=None):
        """Advance the beat clock to now. Tempo changes never make it jump."""
        now = now or time.perf_counter()
        bpm = max(30.0, float(self.state["rave"]["bpm"]))
        self.beat += (now - self.beat_t) * bpm / 60
        self.beat_t = now
        return self.beat

    def on_beat(self, bpm=None, downbeat=False, when=None):
        """Audio analysis calls this on each detected kick. The clock is nudged towards it gently
        (like a DJ riding the pitch), so one late or false kick can't throw the show off."""
        self.kicks += 1
        if self.set_playing():
            return                                    # SET MODE: the recording's beat grid is the clock
        prev = getattr(self, "kick_t", None)
        self.kick_t = when or time.perf_counter()
        if prev and self.kick_t - prev < 2.2 * 60 / max(60.0, float(self.state["rave"]["bpm"])):
            self.kick2_t = self.kick_t                # two kicks in a row = a real beat (not one stray bass hit)
            self.kick2_first = prev                   # ...and the first of them is where it started
        if bpm and not self.state["rave"].get("bpm_lock"):
            self.state["rave"]["bpm"] = float(bpm)
        b = self.beat_now(when)
        err = b - round(b)                        # how far the kick is from a quarter note, in beats
        if not self.state["rave"].get("bpm_lock"):
            # AUTO: the beat finder places the beat from the whole last 8 s; single kicks (or hi-hats the
            # kick detector mistakes for kicks) only nudge a little and never make the clock jump
            if abs(err) < 0.15:
                self.beat -= err * 0.1
            return
        if abs(err) < 0.2:
            self.beat -= err * 0.3
            self.misses = 0
        else:
            self.misses += 1
            if self.misses >= 4:                  # steadily off: the music moved, jump onto it
                self.beat -= err
                self.misses = 0

    def on_phase(self, when):
        """Automatic beat phase from the tempo finder: where the beats sit over the last 8 s.
        Pulls the clock onto the beat by itself, so nobody has to press TAP during a set."""
        if self.state["rave"].get("bpm_lock") or self.set_playing():
            return
        spb = 60 / max(30.0, float(self.state["rave"]["bpm"]))
        tr = getattr(self, "trim", None)
        if tr and abs(tr[1] - spb) > spb * 0.02:
            self.trim = tr = None                    # the tempo changed: the tapped correction no longer applies
        if tr:
            when += tr[0] * spb                      # the beats sit where the taps put them, not where the finder says
        b = self.beat_now(when)
        err = b - round(b)
        if abs(err) < 0.45:
            self.beat -= err * 0.2
        self.auto_when = when - (tr[0] * spb if tr else 0.0)

    def tap(self):
        """TAP = 'this is beat one'. Tapping several times also sets the tempo (and switches to MANUAL).
        Taps may come on every beat, every 2 beats or on every 1 (every bar): the tempo is read from the steps
        between them (the one that fits 90-180 BPM nearest the current tempo). A tap far off the others starts over."""
        now = time.perf_counter()
        taps = [t for t in self.taps if now - t < 9.0]
        if len(taps) >= 2:
            iv = [b - a for a, b in zip(taps, taps[1:])]
            m = sum(iv) / len(iv)
            if abs((now - taps[-1]) - m) > 0.3 * m:     # not the same rhythm as before: start a new series
                taps = [taps[-1]] if abs((now - taps[-1]) - m) < 2 * m else []
        self.taps = (taps + [now])[-8:]
        info = {"t": now, "n": len(self.taps), "bpm": None}
        if len(self.taps) >= 3:
            iv = [b - a for a, b in zip(self.taps, self.taps[1:])]
            m = sum(iv) / len(iv)
            cur = float(self.state["rave"]["bpm"])
            opts = [60 * k / m for k in (1, 2, 4) if 90 <= 60 * k / m <= 180] or [60 / m]
            bpm = min(opts, key=lambda x: abs(x - cur))
            self.state["rave"]["bpm"] = round(bpm * 2) / 2
            self.state["rave"]["bpm_lock"] = True
            info["bpm"] = self.state["rave"]["bpm"]
        self.tap_info = info
        b = self.beat_now(now)
        self.beat = round(b / 4) * 4               # nearest bar line = now
        self.realigned += self.beat - b

    def bed_now(self, minutes=None):
        mins = minutes or self.state["sleep"].get("fade_min", 25)
        self.fade = (time.perf_counter(), mins * 60, dict(self.last))

    def bed_shift(self, minutes=0, reset=False):
        """LATER / EARLIER TONIGHT: move tonight's bedtime by minutes (or back to the usual one). The curve from now
        on is stretched to the new bedtime, starting from exactly where it is, so the lamps don't jump; a later
        bedtime gives the deep late colours more time and the lights peter out later."""
        sl = self.state["sleep"]
        t = sundown_times(sl)
        h = t["now"]
        target = t["base_bed"] if reset else t["bed"] + minutes / 60
        target = max(t["base_bed"] - 3, min(t["base_bed"] + 6, target))   # up to 3 h earlier, 6 h later
        target = max(target, t["sunset"] + 1, h + 0.25)                  # never in the past
        phase, _, u = sundown_phase(sl)
        if h <= t["sunset"]:
            ah, au = t["sunset"], 0.0
        elif phase in ("LIGHTS OUT", "BEDTIME") or sl.get("asleep") or u >= 1:
            if minutes <= 0 and not reset:
                return
            ah, au = h, 0.9                       # already past bedtime: back to the deep late colours
            target = max(target, h + 0.5)
            sl["asleep"] = False
            sl["done"] = False
            self.fade = None
            self.bed_wake = time.time()           # lights come back with a slow fade, not a switch
        else:
            ah, au = h, max(0.0, min(0.99, u))
        if reset and abs(target - t["base_bed"]) < 1e-3 and au == 0.0:
            sl.pop("tonight", None)
        else:
            sl["tonight"] = {"day": t["day"], "bed": round(target, 4), "ah": round(ah, 4), "au": round(au, 4)}

    def cancel_fade(self):
        self.fade = None
        self.state["sleep"]["asleep"] = False

    TEST_RATES = [1, 2, 3, 4, 6, 8]          # changes per second, 4 s each

    def testing(self):
        return time.perf_counter() < getattr(self, "test_until", 0)

    def test_info(self):
        if not self.testing():
            return None
        el = time.perf_counter() - self.test_t0
        return {"rate": self.TEST_RATES[min(len(self.TEST_RATES) - 1, int(el // 4))], "kind": self.test_kind,
                "left": int(self.test_until - time.perf_counter()) + 1}

    # measured 2026-12-06 with LAMP TEST: every Govee bulb crossfades colour changes over ~1 s;
    # on/off hits: the E14 (H600C) stays clean up to 8 a second, the E27 (H6008) only 1 a second
    # filmed 2026-12-06: H6008 starts ~150 ms after the H600C and needs 0.5-0.8 s to go dark again,
    # so it can't show hits even at 1 a second -> pattern at quarter time; colour black is darker than the 1% step
    SPEED_DEFAULTS = {"H600C": (8, 1), "H6008": (0.5, 0.5), "WIZ": (6, 1)}   # WIZ: KP LAMP TEST 2026-12-18: black/white clean to ~6/s, colours crossfade (purple) even at 1/s

    @classmethod
    def lamp_hz(cls, fx):
        """(hits per second, colour changes per second) this lamp can show cleanly."""
        d = cls.SPEED_DEFAULTS.get(fx.get("model", ""), (4, 1))
        return float(fx.get("max_hz") or d[0]), float(fx.get("colour_hz") or d[1])

    def lamp_grid(self, fx, bpm, colour=False):
        """Shortest note (in beats) this lamp can follow cleanly at this tempo, from its measured speed."""
        hz = self.lamp_hz(fx)[1 if colour else 0]
        for g in (0.25, 0.5, 1, 2, 4):
            if g * 60 / bpm >= 0.85 / hz:
                return g
        return 4

    def hit(self, name):
        b = self.beat_now()
        if name in ("SPEED TEST", "TEST COLOUR", "TEST HIT", "TEST DIP"):
            if self.testing():
                self.test_until = 0                 # pressing again stops it
            else:
                self.test_t0 = time.perf_counter()
                self.test_kind = {"TEST HIT": "HIT", "TEST DIP": "DIP"}.get(name, "COLOUR")
                self.test_until = self.test_t0 + 4 * len(self.TEST_RATES)
        elif name == "STAB":
            self.exec[name] = b
        elif name == "DROP":                         # lands on the next 1 (pressed just after a 1: on that one)
            self.drop_at = self.next_one(b)
        elif name == "BUILD" and "BUILD" not in self.exec:
            self.exec["BUILD"] = self.next_one(b)    # starts on a 1, runs 8 bars, the drop lands on the 1 after
        elif name == "BUILD TO NEXT" and "BUILD" not in self.exec:
            # MUSIC page: the build ends with the drop on the 1 where the rotation brings the next pattern
            # (when that is 2-16 bars away); otherwise the usual 8 bars
            start = self.next_one(b)
            nxt = getattr(self, "rot_next", None) if (self.state["rave"].get("rotate") or {}).get("on") else None
            if nxt is not None and 8 <= nxt - start <= 64:
                start = nxt - 32                     # closer than 8 bars: it joins the riser part-way
            self.exec["BUILD"] = start
        elif name in ("BUILD", "STROBE"):
            if name in self.exec:
                self.exec.pop(name)
            else:
                self.exec[name] = b
        elif name == "FILL":                         # fill into the next bar's 1 (or the one after, if that is too close)
            nb = (math.floor(b / 4 + 1e-6) + 1) * 4
            self.fill_end = nb if nb - b >= 1 else nb + 4
        elif name == "NEXT COLOUR":
            self.next_colour()
        elif name == "FREEZE":
            self.frozen = None if self.frozen else dict(self.last)
        if name == "WHITE HIT":
            self.flash_until = time.perf_counter() + 0.12
        elif name == "BLACKOUT":
            self.state["blackout"] = not self.state["blackout"]

    @staticmethod
    def next_one(b, grace=0.35):
        """The beat number of the next bar's 1; a press up to a third of a beat late still counts for the 1 just gone."""
        last = math.floor(b / 4 + 1e-6) * 4
        return last if b - last < grace else last + 4

    def mark_one(self, when=None):
        """The "1" button: the press you just made is the 1 (beat one of a new phrase), always.
        Several presses in a row, like a tap-tempo pedal (on every 1 or every beat), also move the beats
        onto the presses; that correction stays until the tempo changes. A press that disagrees with the
        earlier ones (you corrected yourself) starts a new series instead of being averaged with them.
        After a press the automatic phrase finder leaves the 1 alone for 32 bars."""
        when = when or time.perf_counter()
        spb = 60 / max(30.0, float(self.state["rave"]["bpm"]))
        taps = [t for t in getattr(self, "one_taps", []) if when - t < 4.5 * 4 * spb]
        # keep only earlier presses that sit on the same beat position as this one (within 1/4 beat)
        taps = [t for t in taps if abs(((when - t) / spb + 0.5) % 1 - 0.5) < 0.25][-3:] + [when]
        self.one_taps = taps
        est = None
        if len(taps) >= 3:                                    # what tempo the presses suggest (shown up top)
            iv = [b - a for a, b in zip(taps, taps[1:])]
            m = sum(iv) / len(iv)
            nb = max(1, round(m / spb))
            est = round(60 * nb / m * 2) / 2
        self.tap_info = {"t": when, "n": len(taps), "bpm": est, "one": True}
        if len(taps) >= 2:
            ph = [(self.beat_now(t) % 1.0) for t in taps]
            self.beat_now(when)
            ang = [2 * math.pi * x for x in ph]
            f = math.atan2(sum(math.sin(a) for a in ang), sum(math.cos(a) for a in ang)) / (2 * math.pi)
            self.beat -= f                                    # beats now land on the presses
            self.realigned -= f
            aw = getattr(self, "auto_when", None)
            if aw is not None:                                # remember it against the automatic beat finder
                ang = [2 * math.pi * ((t - aw) / spb) for t in taps]
                tf = math.atan2(sum(math.sin(a) for a in ang), sum(math.cos(a) for a in ang)) / (2 * math.pi)
                self.trim = (tf, spb)
        k = round(self.beat_now(when))
        target = math.ceil(k / 64 - 1e-6) * 64
        self.beat += target - k
        self.realigned += target - k
        self.one_hold = self.beat_now(when) + 32 * 4           # phrase finder: hands off (32 bars, or until a tempo change)
        self.one_hold_spb = spb
        rv = self.state["rave"]
        if getattr(self, "rot_next", None) is not None:
            self.rot_next = target + 4 * max(1, int((rv.get("rotate") or {}).get("bars", 16)))
        if getattr(self, "cue_at", None) is not None:
            self.cue_at = None
        if getattr(self, "arr_pos", None) is not None:
            self.arr_start = target
        return target

    FILL_STYLES = ("AUTO", "SWELL", "ROLL", "CHASE", "GAP")

    def _fill_line(self, b):
        """The next 1 where the show changes (rotation, arrangement, a cued look), or every 16 bars in PHRASE mode."""
        rv = self.state["rave"]
        mode = (rv.get("fills") or {}).get("mode", "CHANGE")
        if mode == "OFF":
            return None
        if mode == "PHRASE":
            return (math.floor(b / 64 + 1e-6) + 1) * 64
        if getattr(self, "arr_pos", None) is not None and self.arr_pos < len((rv.get("arrange") or {}).get("steps", [])):
            return self.arr_start + 4 * max(1, int(rv["arrange"]["steps"][self.arr_pos].get("bars", 16)))
        for k in ("rot_next", "cue_at"):
            if getattr(self, k, None) is not None:
                return getattr(self, k)
        return None

    def _fill(self, b, bq, best, pal, all_ids):
        """FILL: the last bar before a change builds into the next 1, in the look's own way.
        DEEP looks SWELL (rise, then a breath of black before the 1), DRIVE looks ROLL (hits getting faster)."""
        if getattr(self, "fill_end", None) is not None and b >= self.fill_end:
            self.fill_end = None
        self.filling = False
        L = getattr(self, "fill_end", None)
        if L is None:
            L = self._fill_line(b)
            if L is None or not L - 4 <= b < L:
                return
        self.filling = True
        rv = self.state["rave"]
        style = (rv.get("fills") or {}).get("style", "AUTO")
        if self.set_playing() and self.set.get("fill_style"):
            style = self.set["fill_style"]
        if style not in self.FILL_STYLES[1:]:
            pr = next((p for p in FXE.PRESETS if p["name"] == rv.get("preset")), {})
            if pr.get("soft"):
                self.filling = False
                return                                        # SOFT looks stay soft: no fill on AUTO
            bank = pr.get("bank")
            style = "SWELL" if bank == "DEEP" else "ROLL"
        u = max(0.0, min(1.0, (b - (L - 4)) / 4))           # 0 .. 1 over the bar before the 1
        hot = FXE.hex_rgb(pal[-1])
        n = len(all_ids)
        for i, fid in enumerate(all_ids):
            g = self.lamp_grid(self.fixtures[i], rv["bpm"]) if i < len(self.fixtures) else 0.25
            q = bq.get(fid, b)
            r = L - q                                         # beats left to the 1, on this lamp's grid
            if style == "GAP":
                if r <= 1:
                    best[fid] = (0.0, best[fid][1])           # everything drops out on the last beat
            elif style == "SWELL":
                lvl = 0.0 if r <= 0.5 else max(best[fid][0], u ** 1.5)   # rises, then a half beat of black
                best[fid] = (lvl, best[fid][1] if u < 0.5 else hot)
            elif style == "ROLL":
                step = 1.0 if r > 2 else 0.5 if r > 1 else 0.25      # 1/4, then 1/8, then 1/16 notes
                h = max(g, step / 2)                          # on for the first half of each note (or every other step)
                on = int(math.floor((q - (L - 4)) / h + 1e-6)) % 2 == 0
                best[fid] = ((0.4 + 0.6 * u) if on else 0.0, hot)
            elif style == "CHASE":
                step = max(g, 0.5 if r > 1 else 0.25)
                k = int(math.floor((q - (L - 4)) / step + 1e-6))
                best[fid] = ((0.5 + 0.5 * u) if k % n == i or r <= step else 0.0, hot)

    def auto_one(self, d):
        """Phrase finder heard a section start off our grid: move the 1 there (whole beats).
        After a "1" press the person's 1 wins for 32 bars (or until the tempo changes), then it checks again."""
        hs = getattr(self, "one_hold_spb", None)
        spb = 60 / max(30.0, float(self.state["rave"]["bpm"]))
        if hs and abs(hs - spb) > hs * 0.02:
            self.one_hold = -1e9                              # new tempo = new track: AUTO 1 may help again
        if self.beat_now() < getattr(self, "one_hold", -1e9):
            return False
        self.beat += d
        self.one_moved = (time.perf_counter(), d)

    def _fire_drop(self, at):
        self.drop_at = None
        self.exec.pop("BUILD", None)
        self.exec.pop("STROBE", None)
        self.exec["DROP"] = at
        self.next_colour()
        # the drop is the 1 of a new phrase: bar count and rotation start again from here
        target = math.ceil(at / 64 - 1e-6) * 64
        self.beat += target - at
        self.realigned += target - at
        self.exec["DROP"] = target
        rv = self.state["rave"]
        if getattr(self, "rot_next", None) is not None:
            self.rot_next = target + 4 * max(1, int((rv.get("rotate") or {}).get("bars", 16)))
        self._arr_drop(target)
        return target

    def next_colour(self):
        rv = self.state["rave"]
        for ly in rv["layers"]:
            ly["colour_slot"] = int(ly.get("colour_slot", 0)) + 1

    def group_ids(self, key):
        if key not in self.groups:                     # ALL: every lamp of the show, in the order of their places
            return [f["id"] for f in self.fixtures]
        ids = list(self.groups[key].get("fixtures", []))
        if self.show_set is not None:                  # a show only plays in its rooms
            ids = [i for i in ids if i in self.show_set] or [f["id"] for f in self.fixtures]
        return ids

    def _by_room(self, ids, angles, space=None):
        """[(lamps, angles)] a look is drawn for. EACH ROOM ITS OWN draws it room by room; a room with one lamp gets no
        angles, so it follows the look's front (a side swing would hold such a lamp still)."""
        if not getattr(self, "per_room", False):
            return [(ids, angles)]
        room = {f["id"]: f.get("room") or self.MAIN_ROOM for f in self.fixtures}
        parts = {}
        for i in ids:
            parts.setdefault(room.get(i), []).append(i)
        out = []
        for p in parts.values():
            if len(p) < 2:
                out.append((p, None))
                continue
            a = angles
            if space == "FRONT/BACK" and angles and all(abs(angles.get(i, 0)) <= 90 for i in p):
                # no lamp behind in this room: its middle / main lamp answers as the back, or half the look is missing
                mid = [f["id"] for f in self.fixtures if f["id"] in p and
                       any(w in (f.get("name", "") + " " + f["id"]).lower() for w in ("middle", "centre", "center", "mid", "main"))]
                a = dict(angles, **{i: 180.0 for i in mid})
            out.append((p, a))
        return out

    MAIN_ROOM = "music"

    def show_ids(self):
        """Lamps of the main room: the show is designed for them (other show rooms copy it, see _show_only)."""
        rooms = {(f.get("room") or self.MAIN_ROOM) for f in self.all_fixtures}
        main = self.MAIN_ROOM if self.MAIN_ROOM in rooms else max(rooms, key=lambda r: sum((f.get("room") or self.MAIN_ROOM) == r for f in self.all_fixtures))
        return {f["id"] for f in self.all_fixtures if (f.get("room") or self.MAIN_ROOM) == main}

    @staticmethod
    def _slot(f):
        n = (f.get("name", "") + " " + f.get("id", "")).lower()
        if DIR.is_back(n):
            return "back"
        return "left" if "left" in n else "right" if "right" in n else \
            "middle" if any(w in n for w in ("middle", "centre", "center", "mid", "main")) else None

    def _show_only(self, fn, now_clock):
        """EACH ROOM ITS OWN: every room switched on for shows runs the look on its own lamps, all on the same beat.
        The live SHOWS and SET MODE are choreographed for the main room; there the other rooms COPY it, lamp by
        lamp by place (left from left, right from right, middle/main from middle, corridor/behind from behind; a lamp
        without a place gets the room's average). Rooms that are off keep their DIRECT colour or the SUNDOWN light."""
        self.rest_out = None
        ids = self.show_ids()
        allf = self.all_fixtures
        flat = self.state.get("rooms_mode") == "FLAT"  # WHOLE FLAT: one show over every lamp of the rooms that are on
        st = getattr(self, "set", None)
        in_set = self.set_playing() or bool(st and st.get("show") and not st.get("parked"))
        choreo = in_set or self.state["rave"].get("show") in DIR.DIRECTORS
        on_rooms = set(self.state.get("set_rooms" if in_set else "show_rooms") or []) | {
            (f.get("room") or self.MAIN_ROOM) for f in allf if f["id"] in ids}
        if flat or not choreo:
            ids = {f["id"] for f in allf if (f.get("room") or self.MAIN_ROOM) in on_rooms}
        self.per_room = not flat and not choreo
        if len(ids) == len(allf):
            try:
                return fn()
            finally:
                self.per_room = False
        self.fixtures, self.show_set = [f for f in allf if f["id"] in ids] or allf, ids
        try:
            out = fn()
        finally:
            self.fixtures, self.show_set, self.per_room = allf, None, False
        src = {}
        for f in allf:
            if f["id"] in ids:
                src.setdefault(self._slot(f), []).append(out.get(f["id"], (0, 0, 0)))
        avg = lambda xs: tuple(sum(c[i] for c in xs) / len(xs) for i in range(3)) if xs else (0, 0, 0)
        every = [v for k in src for v in src[k]]
        rest = []
        for f in allf:
            if f["id"] in ids:
                continue
            if (f.get("room") or self.MAIN_ROOM) in on_rooms:
                sl = f.get("copy") or self._slot(f)
                same = src.get(sl) or (src.get("middle") if sl == "back" else None)
                out[f["id"]] = max(same, key=sum) if same else avg(every)     # the brightest of that place: no half light
            else:
                rest.append(f["id"])
        if not rest:
            return out
        d = self._direct()
        ro = {k: d.get(k, (0, 0, 0)) for k in rest}
        if self.state["sleep"].get("auto"):
            w, sd = self._sleep(now_clock)
            if w > 0:
                ro = {k: tuple(a + (b - a) * w for a, b in zip(ro[k], sd.get(k, (0, 0, 0)))) for k in rest}
        self.rest_out = ro
        return out

    def palette(self):
        rv = self.state["rave"]
        pals = rv.get("palettes") or FXE.PALETTES
        return pals[int(rv.get("palette", 0)) % len(pals)]["colours"]

    # ---- output -------------------------------------------------------------
    def arm(self, mode):
        """A choice was made in this mode: let it take over the lamps (see the tab hold in frame)."""
        if getattr(self, "hold_mode", None) == mode:
            self.hold = None
            self.hold_mode = None

    @property
    def waiting(self):
        return getattr(self, "hold", None) is not None and self.state.get("mode") == getattr(self, "hold_mode", None)

    MELT_S = 5.0          # every change of light that nobody asked for takes this long

    def melt(self, secs=MELT_S):
        """Something changed the light by itself (a fallback, a timer that ran out, the calm look once the beat is gone):
        it glides there from what the lamps show now."""
        if getattr(self, "shown", None):
            self.melting = (time.perf_counter(), secs, self.shown)

    def frame(self, now_clock=None):
        out = self._output(now_clock)
        m = getattr(self, "melting", None)
        if m:
            k = (time.perf_counter() - m[0]) / m[1]
            if k >= 1 or self.testing() or self.state["blackout"]:
                self.melting = None
            else:
                k = k * k * (3 - 2 * k)
                out = {i: tuple(a + (b - a) * k for a, b in zip(m[2].get(i, v), v)) for i, v in out.items()}
        self.shown = out
        return out

    def _output(self, now_clock=None):
        """Return {fixture_id: (r, g, b)} for this instant, master, blackout and each lamp's own range applied.
        Each lamp works between its lowest (fixture "low", %: everyday light only, so shows can go dark) and its
        highest (fixture "trim"). Not the lamp tests (they measure the lamp itself)."""
        out = self._frame(now_clock)
        if self.testing():
            return out
        out = self._holds(out, now_clock)
        out = self._evening(out, now_clock)
        out = self._work(out)
        out = self._power(out)
        inten = self.sundown_now()
        base = min(1.0, 2 * sundown_lift(inten))
        if base:                                          # by a factor, so a fade stays a fade
            out = {k: v if k in self.held else tuple(min(255.0, c * lifted(inten) / inten) for c in v) for k, v in out.items()}
        m = self.level()
        out = {k: tuple(min(255.0, c * m) for c in v) for k, v in out.items()}   # fractions kept for fine dimming
        out = self._quick(out)
        up, _ = self.boost()
        if up:                                            # first every lit lamp to its full level ...
            out = {k: tuple(c * (1 + up * (255 / max(v) - 1)) for c in v) if max(v) > 0 and k not in self.off_ids else v
                   for k, v in out.items()}
        out = self._rooms(out)
        out = self._house(out)
        out = self._newyear(out)
        # each lamp's range, then its COLOUR BALANCE (gain, % per red/green/blue): a lamp without a shade, or with a
        # different shade, shows the same colour warmer or cooler than the others; its balance evens that out
        st = self.state
        show = st.get("mode") == "rave" and not (st.get("vacation") or {}).get("on") and not self.vac_prev
        g = {}
        for f in self.fixtures:
            if f["id"] in self.work_full:
                continue                                  # WORK LIGHT is its own fixed white
            t = float(f.get("trim", 100) or 100) / 100
            t += (1 - t) * max(up, base)                             # at the very top a lamp's highest no longer holds it back
            low = 0.0 if show and f["id"] not in self.held else float(f.get("low") or 0) / 100
            gn = f.get("gain") or [100, 100, 100]
            if low or t < 1 or any(float(x) < 100 for x in gn[:3]):
                g[f["id"]] = (low, t, gn[:3])
        if not g:
            return out
        return {k: (balance(in_range(v, *g[k][:2]), g[k][2]) if k in g else v) for k, v in out.items()}

    def _holds(self, out, now_clock):
        """A room given its own light on HOME keeps it whatever the rest of the flat does: also through shows, sync
        flashes, party tricks, New Year and LIGHT FOLLOWS ME. Not over VACATION, BLACKOUT or a running fade-out."""
        self.held = set()
        holds = self.state.get("room_hold") or {}
        if not holds or self.fade or self.state["blackout"] or (self.state.get("vacation") or {}).get("on") or self.vac_prev:
            return out
        out = dict(out)
        for room, h in holds.items():
            ids = [f["id"] for f in self.fixtures if (f.get("room") or self.MAIN_ROOM) == room and f["id"] in out]
            if not ids:
                continue
            try:
                if h.get("sundown"):
                    w, sd = self._sleep(now_clock)
                    new = {i: tuple(c * w for c in sd[i]) for i in ids}
                else:
                    d = self._direct(h)
                    new = {i: d[i] for i in ids}
            except (AttributeError, KeyError, TypeError, ValueError, ZeroDivisionError, IndexError):
                continue                          # a damaged entry: the room just follows the flat
            out.update(new)
            self.held.update(ids)
        return out

    def _evening(self, out, now_clock):
        """FOLLOW THE EVENING: a HOME scene keeps its colour and movement, and dims with SUNDOWN's curve. One that is
        still on when bedtime comes goes out (evening_over: the server gives its lamps back to SUNDOWN). One picked after
        bedtime is a night light and stays as it is."""
        s = self.state
        if not s.get("scene_evening") or s.get("blackout") or (s.get("vacation") or {}).get("on") or self.vac_prev:
            return out
        holds = s.get("room_hold") or {}
        room = {f["id"]: f.get("room") or self.MAIN_ROOM for f in self.fixtures}
        scene = [i for i in out if i in self.held and not (holds.get(room.get(i)) or {}).get("sundown")]
        if s.get("mode") == "direct" and s.get("home_scene"):
            scene += [i for i in out if i not in self.held]
        if not scene:
            return out
        sl, lt = s["sleep"], now_clock or time.localtime()
        f, was = evening_factor(sl, lt), getattr(self, "ev", None)
        night = lambda: min(1.0, sleep_colour(sl, 0.8)[1] / max(1.0, sleep_colour(sl, 0.0)[1]))
        if f is None and was in ("lit", "over"):
            self.evening_over = self.evening_over or was == "lit"
            self.ev, f = "over", 0.0
        elif f is None or was == "night" and sundown_phase(sl, lt)[0] in ("WAITING", "BEDTIME"):
            self.ev, f = "night", night()
        else:
            self.ev = "lit"
        return {i: tuple(c * f for c in v) if i in scene else v for i, v in out.items()}

    def _rooms(self, out):
        """The room sliders: one factor for every lamp of a room, so a lamp switched on later comes on like the others.
        Not for the wall switch (the emergency light) nor WORK LIGHT (asked for as full light)."""
        lv = self.state.get("room_level") or {}
        if not lv:
            return out
        now, q = time.perf_counter(), getattr(self, "quick", {})
        floor = self.MASTER_FLOOR if self.floored() else 1
        out = dict(out)
        for f in self.fixtures:
            i, e = f["id"], q.get(f["id"])
            if i not in out or i in self.work_full or (e and e["what"] == "flick" and e["until"] > now):
                continue
            try:
                k = max(floor, min(100.0, float(lv.get(f.get("room") or "music", 100)))) / 100
            except (TypeError, ValueError):
                continue
            out[i] = tuple(c * k for c in out[i])
        return out

    MASTER_FLOOR = 40           # %: a forgotten low MASTER must not make VACATION or the fallback look dark

    def level(self):
        """MASTER as a factor 0.01..1. VACATION and the sync checks (which must be seen) never go below 40 %."""
        try:
            m = max(1.0, min(100.0, float(self.state.get("master", 100))))
        except (TypeError, ValueError):
            m = 100.0
        if self.floored():
            m = max(m, self.MASTER_FLOOR)
        return m / 100

    def floored(self):
        """VACATION and the sync checks: no brightness setting goes under MASTER_FLOOR."""
        return bool((self.state.get("vacation") or {}).get("on") or self.vac_prev or getattr(self, "sync_on", False))

    def sundown_now(self):
        """SUNDOWN's intensity (0-100) while it runs, 0 in everything else."""
        s = self.state
        if (s.get("mode") != "mood" or not s["sleep"].get("auto") or (s.get("vacation") or {}).get("on") or self.vac_prev
                or self.testing() or getattr(self, "sync_on", False)):
            return 0.0
        _, inten, phase = sundown_level(s["sleep"], time.localtime())
        return inten if phase in ("FADING IN", "RUNNING") else 0.0

    def boost(self):
        """(how far lit lamps go up to their full level, how far the white LEDs join in), 0..1 each. Nothing in shows
        (their hits are at full level already), VACATION, tests or while SUNDOWN fades the lights out."""
        try:
            b = max(0.0, min(1.0, float(self.state.get("boost") or 0) / 100))
        except (TypeError, ValueError):
            b = 0.0
        s, low = self.state, sundown_lift(self.sundown_now())
        if (not b and not low or s.get("mode") == "rave" or (s.get("vacation") or {}).get("on") or self.vac_prev or self.testing()
                or getattr(self, "sync_on", False) or getattr(self, "house", None)
                or s.get("mode") == "mood" and s["sleep"].get("auto") and sundown_phase(s["sleep"])[0] in ("LIGHTS OUT", "BEDTIME")):
            return 0.0, 0.0
        return min(1.0, b * 2), max(0.0, (low + (1 - low) * b) * 2 - 1)

    WORK_RGB = (255, 200, 145)          # about 3600 K: bright, clearly cooler, still homely (not office 5000 K)

    def _work(self, out):
        """WORK LIGHT per lamp (e.g. kitchen main over the counter): that lamp leaves the show / SUNDOWN and gives a
        bright, cooler white to work by. Fades in over 1.5 s and back out the same way, no jumps. Once it is
        fully on, the WiZ driver uses the bulb's own white (temperature) instead of mixing it."""
        ws = self.state.get("work") or {}
        ids = set(ws.get("ids") or [])
        lvl = max(0.1, min(1.0, float(ws.get("level", 100)) / 100))
        kk = float(ws.get("kelvin", 3600))
        u = max(0.0, min(1.0, (kk - 2700) / 2800))          # 2700 K .. 5500 K
        self.WORK_RGB = (255, round(170 + 60 * u), round(100 + 120 * u))
        now = time.perf_counter()
        dt = min(0.25, max(0.0, now - getattr(self, "wk_t", now)))
        self.wk_t = now
        env = self.wk_env = getattr(self, "wk_env", {})
        self.work_full = set()
        res = dict(out)
        for fid, v in out.items():
            e = env.get(fid, 0.0)
            e = min(1.0, e + dt / 1.5) if fid in ids else max(0.0, e - dt / 1.5)
            env[fid] = e
            if e <= 0:
                continue
            k = e * e * (3 - 2 * e)
            tgt = tuple(c * lvl for c in self.WORK_RGB)
            res[fid] = tuple(a + (b - a) * k for a, b in zip(v, tgt))
            if e >= 1:
                self.work_full.add(fid)
        return res

    def _power(self, out):
        """ON/OFF: all lamps (state power) or single ones (state lamp_off) fade out in 1.5 s and in again in 1 s.
        Lamps that have faded out completely are reported in self.off_ids, so the driver really switches them off."""
        s = self.state
        now = time.perf_counter()
        dt = min(0.25, max(0.0, now - getattr(self, "pw_t", now)))
        self.pw_t = now
        env = self.pw_env = getattr(self, "pw_env", {})
        offs = set(s.get("lamp_off") or [])
        self.off_ids = set()
        res = {}
        for fid, v in out.items():
            on = s.get("power", True) and fid not in offs
            e = env.get(fid, 1.0)
            e = min(1.0, e + dt / 1.0) if on else max(0.0, e - dt / 1.5)
            env[fid] = e
            if e <= 0.0:
                self.off_ids.add(fid)
            res[fid] = v if e >= 1.0 else tuple(x * e * e for x in v)
        dark = set(getattr(self, "follow_dark", ())) - getattr(self, "held", set())     # LIGHT FOLLOWS ME: rooms nobody is in, slowly out and in
        env = self.fw_env = getattr(self, "fw_env", {})
        if dark or env:
            for f in self.fixtures:
                i = f["id"]
                e = env.get(i, 1.0)
                away = (f.get("room") or "music") in dark
                e = max(0.0, e - dt / self.MELT_S) if away else min(1.0, e + dt / self.MELT_S)
                env[i] = e
                if i in res and e < 1:
                    res[i] = tuple(x * (e * e if away else e) for x in res[i])     # coming back: light to walk by at once
                    if not e:
                        self.off_ids.add(i)
            if not dark and all(e >= 1 for e in env.values()):
                env.clear()
        return res

    def lightable(self):
        """False while nothing can light: power off, BLACKOUT, or every lamp switched off singly."""
        s = self.state
        offs = set(s.get("lamp_off") or [])
        return bool(s.get("power", True) and not s.get("blackout") and any(f["id"] not in offs for f in self.all_fixtures))

    def make_lightable(self):
        """Every lamp takes part again: power on, no BLACKOUT, no lamp switched off singly or held as WORK LIGHT
        (that one would shine bright white all day long)."""
        s = self.state
        s["power"], s["blackout"], s["lamp_off"] = True, False, []
        if s.get("work"):
            s["work"]["ids"] = []

    PREVIEW_S = 90

    def vac_preview(self):
        """VACATION PREVIEW: one whole evening in 90 s on the lamps and the page. Tonight first; tapping again after
        it ended shows the next day. Tapping while it runs stops it."""
        if self.vac_prev:
            self.vac_prev["t0"] = -1e9
            return
        self.vac_day = (getattr(self, "vac_day", -1) + 1) % 5
        s = self.state
        keep = {k: s.get(k) for k in ("power", "blackout", "lamp_off")}
        keep["work"] = dict(s.get("work") or {})
        self.make_lightable()
        self.vac_prev = {"t0": time.perf_counter(), "day": datetime.date.today() + datetime.timedelta(days=self.vac_day), "keep": keep}

    def _vacation(self):
        """The VACATION frame (or its preview), None if neither runs."""
        vc, sl = self.state.get("vacation") or {}, self.state["sleep"]
        sun = lambda lt: sunset_hour(sl["lat"], sl["lon"], lt)
        p = self.vac_prev
        if p:
            k = (time.perf_counter() - p["t0"]) / self.PREVIEW_S
            if 0 <= k < 1:
                a, b = VAC.evening(p["day"], self.all_fixtures, vc, sun)
                a, b = a - 0.15, b + 0.15
                now = datetime.datetime.combine(p["day"], datetime.time()) + datetime.timedelta(hours=a + (b - a) * k)
                p["clock"] = now
                return VAC.frame(self.all_fixtures, vc, sun, now)
            self.vac_prev = None
            self.melt()
            if not vc.get("on"):
                self.state.update(p["keep"])           # lamps that were off before go off again
            self.rot_changed = True                    # tells the pages
        return VAC.frame(self.all_fixtures, vc, sun) if vc.get("on") else None

    QUICK = {                           # QUICK LIGHT presets: (rgb at full, what it's for)
        "glow": (20, 8, 2),             # a hint of warm light in the night: find the fridge, not wake up
        "dim": (90, 45, 15),            # soft warm light
        "light": (255, 190, 130),       # proper warm light
        "bright": (255, 215, 170),      # bright, for someone leaving
        "dinner": (150, 70, 22),        # ROOM MOODS on HOME: warm and low, for eating
        "movie": (40, 17, 5),           # just enough to find the remote
        "read": (255, 175, 105),        # warm reading light
        "tv": (77, 42, 18),             # ROOM SETUP TV: one soft lamp, about 30 %
        "dark": (0, 0, 0),              # ROOM SETUPS: the lamps of the room that stay out (e.g. kitchen main for cosy)
    }

    def quick_on(self, ids, what="glow", secs=60):
        """QUICK LIGHT: these lamps show a preset for secs, over everything else (power off, SUNDOWN asleep,
        shows), then fade back to what they would do anyway. Tapping again restarts the time."""
        rgb = self.QUICK.get(what, self.QUICK["glow"])
        now = time.perf_counter()
        q = self.quick = getattr(self, "quick", {})
        for fid in ids:
            old = q.get(fid)
            q[fid] = {"rgb": rgb, "until": now + max(3.0, min(4 * 3600.0, float(secs))), "what": what,
                      "t0": old["t0"] if old and old["until"] > now else now}

    def flick(self, fid):
        """Switched off and on at the wall: the lamp's room gets light for a while, whatever is on. In the look of SUNDOWN
        right now, but never darker or redder than one can see by; on VACATION an hour of full white (for visitors).
        The emergency light: it works during shows too."""
        s = self.state
        room = next(((f.get("room") or "music") for f in self.fixtures if f["id"] == fid), None)
        if room is None or self.testing():
            return
        ids = [f["id"] for f in self.fixtures if (f.get("room") or "music") == room]
        if (s.get("vacation") or {}).get("on"):
            rgb, secs = self.WORK_RGB, 3600
        else:
            (r, g, b), inten, _ = sundown_level(s["sleep"], time.localtime())
            rgb, secs = tuple(c * max(60, lifted(inten)) / 100 for c in flick_colour(r, g, b)), FLICK_S
        self.quick_on(ids, "flick", secs)
        for i in ids:
            self.quick[i]["rgb"] = rgb

    def quick_off(self, ids=None):
        now = time.perf_counter()
        for fid, e in getattr(self, "quick", {}).items():
            if ids is None or fid in ids:
                e["until"] = min(e["until"], now)

    def quick_left(self):
        now = time.perf_counter()
        return {fid: round(e["until"] - now) for fid, e in getattr(self, "quick", {}).items() if e["until"] > now}

    def _quick(self, out):
        q = getattr(self, "quick", None)
        if not q:
            return out
        now = time.perf_counter()
        out = dict(out)
        for fid, e in list(q.items()):
            if fid not in out:
                continue
            k = min(1.0, (now - e["t0"]) / 0.8)             # fade in 0.8 s
            if now > e["until"]:
                k = min(k, 1.0 - (now - e["until"]) / self.MELT_S)  # its time is up: slowly back
            if k <= 0:
                del q[fid]
                continue
            k = k * k * (3 - 2 * k)
            m = max(self.level(), min(1.0, 20 / max(1, max(e["rgb"]))))     # MASTER dims it too, but never below a glow
            out[fid] = tuple(a + (b * m - a) * k for a, b in zip(out[fid], e["rgb"]))
            self.off_ids.discard(fid)
            self.work_full.discard(fid)
        return out

    # HOUSE EFFECTS (PLAY page, for fun): short moments over the whole flat, then everything goes back.
    # Lamps run in flat order (rooms as listed, lamps left to right). WiZ colours glide, so they move in light, not hits.
    COSY_RED = (230, 24, 30)
    HOUSE = {"WAVE": 10.0, "SPIN": 14.0, "ROULETTE": 13.0, "HEART": 15.0, "CHAMPAGNE": 20.0, "RAID": 14.0}

    def house_start(self, kind):
        if kind not in self.HOUSE:
            return
        rooms = []
        for f in self.fixtures:
            r = f.get("room") or "music"
            if r not in rooms:
                rooms.append(r)
        spots = self.cosy_spots() if rooms else []
        spots = [x for x in spots if not set(x[0]) & getattr(self, "held", set())] or spots     # not the room left in peace
        self.house = {"kind": kind, "t0": time.perf_counter(), "len": self.HOUSE[kind],
                      "winner": random.choice(spots) if spots else None, "done": False}

    # COSY SPOTS: (room, words in the lamp's name, what the page says). A spot counts when one of its lamps exists.
    COSY = (("bedroom", r"\bbed\b", "the bed"), ("bedroom", r"couch|sofa", "the bedroom couch"),
            ("kitchen", r"couch|sofa", "the kitchen couch"),
            ("music", r"couch|sofa|window left|wall (right|left)", "the music room couch"))

    def cosy_spots(self):
        """[(lamp ids, name)]; a flat without such lamp names gets its rooms instead."""
        out = []
        for room, words, name in self.COSY:
            ids = [f["id"] for f in self.fixtures if (f.get("room") or "music") == room
                   and re.search(words, str(f.get("name") or f["id"]).lower().replace(room, " "))]
            if ids:
                out.append((ids, name))
        if not out:
            for r in dict.fromkeys(f.get("room") or "music" for f in self.fixtures):
                out.append(([f["id"] for f in self.fixtures if (f.get("room") or "music") == r], "the " + r + (" room" if r == "music" else "")))
        return out

    # NEW YEAR (newyear.py): armed on PLAY, it starts by itself at 23:59 by this PC's clock
    def newyear_x(self):
        """(seconds from midnight, finale) while the countdown or its preview plays, else None."""
        p = getattr(self, "ny_preview", None)
        if p:
            x = newyear.preview_x(time.perf_counter() - p["t0"], p["finale"])
            if x is not None:
                return x, p["finale"]
            self.ny_preview = None
        ny = self.state.get("newyear") or {}
        if ny.get("at"):
            x = time.time() - ny["at"]
            if x >= newyear.END.get(ny.get("finale"), 0):
                self.state["newyear"], self.rot_changed = None, True     # over (or the PC was off at midnight)
            elif x >= -newyear.BUILD:
                return x, ny["finale"]
        return None

    def newyear_running(self):
        return self.newyear_x() is not None

    def _newyear(self, out):
        now = self.newyear_x()
        if now is None:
            return out
        x, finale = now
        flick = {i for i, e in getattr(self, "quick", {}).items() if e["what"] == "flick" and e["until"] > time.perf_counter()}
        flick |= getattr(self, "held", set())              # a room with its own light stays calm
        ids = [f["id"] for f in self.fixtures if f["id"] in out and f["id"] not in flick]     # a wall switch still works
        if getattr(self, "ny_preview", None):
            k = 1.0
        else:                                              # in over 3 s, back out over 5
            k = max(0.0, min(1.0, (x + newyear.BUILD) / 3, (newyear.END[finale] - x) / 5))
        out = dict(out)
        for fid, c in zip(ids, newyear.light(x, finale, len(ids))):
            if c is None:
                c = (0, 0, 0)
                self.off_ids.add(fid)                      # really off, also during a show
            else:
                self.off_ids.discard(fid)
            self.work_full.discard(fid)
            out[fid] = c if k >= 1 else tuple(a + (b - a) * k for a, b in zip(out[fid], c))
        return out

    def _house(self, out):
        h = getattr(self, "house", None)
        if not h:
            return out
        now = time.perf_counter()
        t, ln = now - h["t0"], h["len"]
        ids = [f["id"] for f in self.fixtures if f["id"] in out and f["id"] not in getattr(self, "held", ())]
        n = len(ids)
        if h["kind"] == "ROULETTE" and t >= ln and not h["done"]:
            h["done"] = True
            self.house_result = h["winner"]               # the server makes the cosy spot stay (rooms, scene)
        if t > ln + 3 or not n:
            self.house = None
            return out
        out = dict(out)
        back = max(0.0, min(1.0, (t - ln) / 3)) if t > ln and h["kind"] != "ROULETTE" else 0.0          # last 3 s: glide back to the program
        warm, rose, white = (255, 120, 40), (230, 40, 90), (255, 230, 200)
        for i, fid in enumerate(ids):
            if h["kind"] == "WAVE":                       # la-ola: a warm wave runs round the flat 3 times
                ph = (t / ln * 3 - i / n) % 1.0
                k = max(0.0, 1 - abs(ph - 0.5) * 6)
                c = tuple(20 + (w - 20) * k for w in warm)
            elif h["kind"] == "SPIN":                     # one light runs round faster and faster, brighter, then all flash
                if t < ln - 1.5:
                    u = t / (ln - 1.5)
                    pos = (u * u * 14) % 1.0               # accelerates: 14 rounds in all, most at the end
                    d = min(abs(pos - i / n), 1 - abs(pos - i / n)) * n
                    k = max(0.0, 1 - d) * (0.35 + 0.65 * u)
                    c = tuple(w * k for w in (rose if u < 0.6 else white))      # the others are really off
                else:
                    k = max(0.0, 1 - (t - (ln - 1.5)) / 1.5)
                    c = tuple(w * k for w in white)
            elif h["kind"] == "HEART":                    # a slow double beat in deep red
                ph = t % 1.3
                k = 0.1 + 0.9 * math.exp(-((ph - 0.12) / 0.09) ** 2) + 0.6 * math.exp(-((ph - 0.45) / 0.1) ** 2)
                c = tuple(w * min(1.0, k) for w in (255, 12, 2))
            elif h["kind"] == "CHAMPAGNE":                # golden bubbles
                c = tuple(w * (0.2 + 0.8 * sparkle(i, t, 2.0) ** 2) for w in (255, 165, 55))
            elif h["kind"] == "RAID":                     # a slow police beacon goes round: red on one side, blue on the other
                x = math.cos(2 * math.pi * (t * 0.7 - i / n))
                c = tuple(w * (0.08 + 0.92 * x * x) for w in ((255, 0, 20) if x > 0 else (0, 40, 255)))
            else:                                         # ROULETTE: a light hops lamp to lamp, slows down, stops on a room
                win = h["winner"][0]
                stop = ln - 4.0
                if t < stop:
                    u = t / stop
                    steps = int(40 * (1 - (1 - u) ** 2.2))  # many hops first, fewer and fewer
                    k = 1.0 if ids[steps % n] == fid else 0.06
                    c = tuple(w * k for w in rose)
                else:
                    k = min(1.0, (t - stop) / 2.0)          # settles on the cosy glow the server then keeps
                    c = tuple(w * (0.5 * k if fid in win else 0.06 * (1 - k)) for w in self.COSY_RED)
            if back:
                c = tuple(a + (b - a) * back for a, b in zip(c, out[fid]))
            out[fid] = c
            self.off_ids.discard(fid)
        return out

    def _frame(self, now_clock=None):
        s = self.state
        if s["blackout"]:
            return {f["id"]: (0, 0, 0) for f in self.fixtures}
        if time.perf_counter() < self.flash_until:
            return {f["id"]: (255, 255, 255) for f in self.fixtures}
        if self.testing():                     # steps 1..8 changes a second: shows where each lamp stops keeping up
            ti = self.test_info()
            ph = (time.perf_counter() - self.test_t0) * ti["rate"]
            flip = int(ph) % 2
            if self.test_kind == "DIP" and (ph % 1) / ti["rate"] < 0.12:
                c = (0, 0, 0)                  # DIP: 120 ms black before every colour change (hides the bulb's fade?)
            elif self.test_kind == "HIT":
                c = (255, 255, 255) if flip else (0, 0, 0)
            else:
                c = (255, 0, 0) if flip else (0, 0, 255)
            return {f["id"]: c for f in self.fixtures}
        if self.fade:
            t0, dur, start = self.fade
            u = (time.perf_counter() - t0) / dur
            if u >= 1:
                self.fade = None
                s["sleep"]["asleep"] = True       # stays off until the next day, then the program resumes
                s["room_hold"] = {}               # FADE OUT means everything: no room keeps its own light
                return {f["id"]: (0, 0, 0) for f in self.fixtures}
            red = hex_rgb(s["sleep"]["stops"][-1]["colour"]) if s["sleep"]["stops"] else (255, 34, 0)
            k = ease(u, "SMOOTH")
            out = {}
            for fid, c in start.items():
                lvl = max(c) / 255 if max(c) else 0
                tgt = tuple(x * lvl for x in red)
                mix = tuple(a + (b - a) * min(1, k * 1.6) for a, b in zip(c, tgt))
                out[fid] = tuple(int(x * (1 - k)) for x in mix)
            return out
        out = self._vacation()
        if out is not None:                    # VACATION: the flat looks lived in; nothing else runs
            self.last = out
            return out
        waiting = self.waiting
        if waiting:
            out = dict(self.hold)                 # just switched tabs: nothing changes until you choose something
        elif self.frozen and s["mode"] == "rave":
            return dict(self.frozen)
        elif s["mode"] == "rave":
            out = self._show_only(lambda: self._intermission(self._psy(self._flow(self._rave()))), now_clock)
        elif s["mode"] == "mood":
            out = {f["id"]: (0, 0, 0) for f in self.fixtures}   # SUNDOWN tab: lamps only come on with the program
        else:
            out = self._direct()
        if not waiting and s["mode"] == "rave" and getattr(self, "rest_out", None):
            out.update(self.rest_out)                     # rooms outside the show keep their own light
        self.sundown_w = 0.0
        # SUNDOWN runs by itself every evening (AUTO on): it takes over every mode except a RAVE that is really
        # playing; a RAVE that is only waiting (app just started, nothing picked) is taken over too
        set_loaded = getattr(self, "set", None) is not None and s["mode"] == "rave"   # SET MODE is never taken over
        direct_pick = s["mode"] == "direct" and getattr(self, "direct_pick", False)   # a colour you just picked wins
        if (s["mode"] == "mood" and not waiting) or (s["sleep"].get("auto") and not set_loaded and not direct_pick
                                                     and (s["mode"] != "rave" or waiting)):
            w, sd = self._sleep(now_clock)
            self.sundown_w = w if s["mode"] != "mood" or waiting else 1.0
            if w > 0:
                out = {k: tuple(a + (b - a) * w for a, b in zip(out.get(k, (0, 0, 0)), sd[k])) for k in sd}
        out = self._keep_on(out)
        self.last = out
        return out

    def _flow(self, out):
        """PUNCH <-> FLOW for the looks (rotation, AUTO DJ, tapped looks): PUNCH = every change as it comes,
        FLOW = lamps glide into a change and fade out of it (rises faster than falls, like a light desk's fade times).
        SET MODE and the live SHOWS have their own PUNCH/FLOW."""
        rv = self.state["rave"]
        p = float(rv.get("look_punch", 1.0))
        now = time.perf_counter()
        dt = min(0.2, max(0.0, now - getattr(self, "flow_t", now)))
        self.flow_t = now
        prev = self.flow_prev = getattr(self, "flow_prev", {})
        if p >= 0.99 or self.set_playing() or rv.get("show"):
            prev.clear()
            return out
        up, down = 0.03 + (1 - p) * 0.25, 0.05 + (1 - p) * 0.9      # seconds
        res = {}
        for fid, c in out.items():
            o = prev.get(fid, c)
            res[fid] = tuple(a + (b - a) * (1 - math.exp(-dt / (up if b > a else down))) for a, b in zip(o, c))
        self.flow_prev = res
        return res

    def _psy(self, out):
        """PSYCHEDELIC add-on (psy.py): hue morphing on top of the look or the set show."""
        cfg = self.state["rave"].get("psy") or {}
        if not cfg.get("on"):
            return out
        now = time.perf_counter()
        dt = now - getattr(self, "psy_t", now)
        self.psy_t = now
        b = getattr(self, "psy_b", 0.0)
        if not hasattr(self, "psy"):
            self.psy = PSY.Psy()
        # KICK WALK steps on kicks live, on the recording's beats in SET MODE
        kicks = int(math.floor(b)) if self.set_playing() else self.kicks
        return self.psy.apply(out, cfg, b, self.lamp_angles(), kicks, dt)

    def really_off(self):
        """Lamps that are off when their colour is black, also during a show: switched off, or in a room outside the show
        (the lamps in the show glow as faintly as they can instead, so a hit comes at once)."""
        return set(getattr(self, "off_ids", ())) | set(getattr(self, "rest_out", None) or ())

    def _keep_on(self, out):
        """KEEP ON (per lamp, e.g. the lamp over the DJ mixer), during shows and sets only: the lamp never goes below its MIN level, in its
        current or last colour; whatever the program does above that (hits, chases) stays. KP 2026-12-18: the
        earlier "only after 1 s of total darkness" gave no usable light at the mixer.
        Never in everyday light (there "off" means off) and not while SUNDOWN has taken over."""
        if self.state.get("mode") != "rave" or self.sundown_w >= 0.5:
            return out
        mem = self.keep_col = getattr(self, "keep_col", {})
        for f in self.fixtures:
            k = float(f.get("keep_on") or 0) / 100
            fid = f["id"]
            if k <= 0 or fid not in out:
                continue
            c = out[fid]
            mx = max(c)
            if mx >= 12:
                mem[fid] = tuple(x / mx for x in c)       # remember the colour (shape, not level)
            if mx < 255 * k:
                hue = tuple(x / mx for x in c) if mx >= 12 else (mem.get(fid) or (1.0, 0.55, 0.25))   # never lit: warm white
                out[fid] = tuple(min(255.0, x * 255 * k) for x in hue)
        return out

    def _sleep(self, now_clock):
        """(weight, frame): the SUNDOWN program and how strongly it takes over the lamps."""
        sl = self.state["sleep"]
        phase, w, u = sundown_phase(sl, now_clock)
        day = sundown_times(sl, now_clock)["day"]
        if sl.setdefault("day", day) != day:      # the PC was off all afternoon: last night's "asleep" is over
            sl["day"], sl["asleep"], sl["done"] = day, False, False
        black = {f["id"]: (0, 0, 0) for f in self.fixtures}
        if phase == "WAITING":
            sl["asleep"] = False                  # a new day: tonight's program runs again
            sl["done"] = False
            sl.pop("tonight", None)               # a moved bedtime is for one evening only
        elif phase == "BEDTIME" and not sl.get("done"):
            sl["asleep"] = True                   # bedtime: lights off until touched or tomorrow
            sl["done"] = True
        if sl.get("asleep"):
            return 1.0, black
        if phase == "BEDTIME":
            return 0.0, black                     # woken up after bedtime: your other modes are back
        rgb, inten = sleep_colour(sl, min(1.0, max(0.0, u)))
        rgb, inten = sundown_shift(sl, rgb, inten)
        if phase == "LIGHTS OUT":                 # fade the brightness out as the eye sees it,
            # continuing at the speed the evening curve was dimming at, easing to zero: no bend at bedtime
            _, i1 = sleep_colour(sl, 1.0)
            _, i0 = sleep_colour(sl, 0.99)
            s1, s0 = (i1 / 100) ** (1 / GAMMA), (i0 / 100) ** (1 / GAMMA)
            t = sundown_times(sl, now_clock)
            per_out = (s0 - s1) / 0.01 * sundown_du(t) * sl.get("out_min", 20) / 60
            m0 = -min(3.0, per_out / max(1e-6, s1))        # starting speed, as a share of what is left
            x = 1.0 - w
            f = (2 * x ** 3 - 3 * x * x + 1) + (x ** 3 - 2 * x * x + x) * m0   # smooth start and smooth landing at 0
            inten *= max(0.0, f) ** GAMMA
            w = 1.0
        elif phase == "FADING IN" and self.state["mode"] == "mood":
            inten *= w ** GAMMA                   # from dark: even fade-in as the eye sees it
            w = 1.0
        k = (time.time() - getattr(self, "bed_wake", 0)) / 12
        if 0 <= k < 1:                            # woken by LATER TONIGHT after bedtime: 12 s fade up
            inten *= ease(k, "SMOOTH") ** GAMMA
        out = {f["id"]: tuple(c * inten / 100 for c in rgb) for f in self.fixtures}
        return w, self._breathe(out, sl)

    def _breathe(self, out, sl):
        """SUNDOWN BREATHING (optional): each lamp drifts very slowly and a little in brightness and warmth,
        like candle-light seen from far away or a room that breathes. Several slow waves with unrelated periods
        (13-47 s) per lamp, so it never repeats visibly and lamps never move in step. Never a jump."""
        br = sl.get("breathe") or {}
        if not br.get("on"):
            return out
        a = max(0.0, min(1.0, float(br.get("amount", 40)) / 100))
        t = time.time()
        res = {}
        for i, (fid, c) in enumerate(out.items()):
            ph = (hash(fid) % 1000) / 1000 * 6.283
            n = (0.55 * math.sin(t * 6.283 / (23 + 7 * (i % 3)) + ph) + 0.30 * math.sin(t * 6.283 / 47.0 + 2 * ph)
                 + 0.15 * math.sin(t * 6.283 / (13 + 2 * (i % 4)) + 3 * ph))          # -1..1, organic
            m = math.sin(t * 6.283 / 61.0 + 1.7 * ph)                                   # warmth, even slower
            k = 1 + 0.18 * a * n                                                        # +-18 % at full amount
            warm = 0.06 * a * m                                                         # a touch warmer / cooler
            r, g, b = c
            res[fid] = (min(255.0, r * k), max(0.0, g * k * (1 - warm)), max(0.0, b * k * (1 - 2 * warm)))
        return res

    def _direct(self, dr=None):
        dr = self.state.get("direct", {}) if dr is None else dr
        a = dr.get("assign", {})
        mo = dr.get("motion") or {"type": "STILL"}
        n = len(self.fixtures)
        base, kel = [], []

        def look(assign, fid):
            d = assign.get(fid) or {"type": "white", "kelvin": 3000, "intensity": 70}
            rgb = kelvin_rgb(d.get("kelvin", 3000)) if d.get("type") == "white" else hex_rgb(d.get("colour", "#FFFFFF"))
            return d, rgb, d.get("intensity", 70) / 100

        ro, mix, old = dr.get("rotation") or {}, 1.0, a
        if ro.get("list"):                                   # ROTATION of scenes: the next one melts in over 15 s
            seq, every = ro["list"], max(30.0, float(ro.get("every", 240)))
            gone = max(0.0, time.time() - float(ro.get("t0", 0)))
            k = int(gone // every)
            mix = min(1.0, (gone - k * every) / 15.0)
            mix = mix * mix * (3 - 2 * mix)
            old, a = seq[(k - 1) % len(seq)] if k else seq[0], seq[k % len(seq)]
        for f in self.fixtures:
            d, rgb, lvl = look(a, f["id"])
            if mix < 1:
                _, c0, l0 = look(old, f["id"])
                rgb, lvl = tuple(x + (y - x) * mix for x, y in zip(c0, rgb)), l0 + (lvl - l0) * mix
            base.append((rgb, lvl))
            kel.append(d.get("kelvin", 3000) if d.get("type") == "white" else None)
        typ = mo.get("type", "STILL")
        if mo.get("sync"):
            beat = 60 / max(30.0, float(self.state["rave"]["bpm"]))
            t = self.beat_now() * beat                         # locked to the beat clock
            per = max(0.1, beat * float(mo.get("period_beats", 16)))
            step_len = max(0.05, beat * float(mo.get("step_beats", 1)))
        else:
            t = time.perf_counter() - self.t0
            per = max(1.0, float(mo.get("period", 20)))
            step_len = max(0.2, float(mo.get("step_s", 1.0)))
        depth, spread = mo.get("depth", 40) / 100, math.radians(mo.get("spread", 90))
        if dr.get("n") or self.state.get("home_scene"):          # a HOME scene: its movement as strong as HOME says
            try:
                depth = min(1.0, depth * max(0.0, float(self.state.get("move_amount", 100))) / 100)
            except (TypeError, ValueError):
                pass
        out = {}
        for i, f in enumerate(self.fixtures):
            rgb, lvl = base[i]
            ph = spread * i / max(1, n - 1) if n > 1 else 0
            w = 2 * math.pi * t / per
            if typ == "DRIFT":                       # hue sways around the chosen colour (white: warmer/cooler)
                if kel[i]:
                    rgb = kelvin_rgb(max(1800, kel[i] + 1500 * depth * math.sin(w - ph)))
                else:
                    h, s_, v = rgb_hsv(rgb)
                    rgb = hsv_rgb((h + 60 * depth * math.sin(w - ph)) % 360, s_, v)
            elif typ == "BREATHE":                   # brightness swells slowly
                lvl *= 1 - depth * 0.5 * (1 - math.sin(w - ph))
            elif typ == "TWINKLE":                   # string lights: every lamp goes softly up and down in its own time
                own = 0.7 + 0.6 * ((i * 0.618) % 1)
                lvl *= 1 - depth * (0.5 - 0.5 * math.sin(2 * math.pi * t / (per * own) + i * 2.4))
            elif typ == "WANDER":                    # a glow wanders slowly from lamp to lamp
                d = abs((t / per * n - i + n / 2) % n - n / 2)
                lvl *= 1 - depth + depth * max(0.0, 1 - d / 2.0) ** 2
            elif typ == "FOCUS":                     # attention moves: some lamps sink while others rise, slowly
                v = math.sin(2 * math.pi * (t / per + (i * 0.618) % 1))
                v = min(1.0, max(0.0, v * 1.7 + 0.5))
                lvl *= 1 - depth * (1 - v * v * (3 - 2 * v))
            elif typ == "GOLDEN":                    # two waves in the golden ratio: it never repeats
                m = math.sin(2 * math.pi * t / per + i * 2.4) + math.sin(2 * math.pi * t / (per * 1.618) + i * 3.9)
                lvl *= 1 - depth * 0.5 * (1 - m / 2)
            elif typ == "CANDLE":                    # a small restless shimmer, every lamp its own
                m = math.sin(t * 2.3 + i * 5.1) * math.sin(t * 3.7 + i * 1.7) + 0.5 * math.sin(t * 6.1 + i * 2.9)
                lvl *= 1 - depth * 0.5 * (1 - m / 1.5)
            elif typ == "SPARKLE":                   # now and then one lamp flares up warm white and sinks back
                k, x = divmod(t, per)
                if i == int(k * 0.618034 % 1 * n):   # golden steps: never the same lamp twice in a row
                    e = depth * (x / 0.25 if x < 0.25 else math.exp((0.25 - x) / 0.4))
                    rgb = tuple(c + (w_ - c) * e for c, w_ in zip(rgb, (255, 215, 160)))
                    lvl += (1 - lvl) * e
            elif typ == "ROTATE":                    # the lamps' colours travel from lamp to lamp
                pos = (t / per * n + i) % n
                j, k = int(pos), pos - int(pos)
                k = k * k * (3 - 2 * k)
                (c1, l1), (c2, l2) = base[j], base[(j + 1) % n]
                rgb = tuple(x + (y - x) * k for x, y in zip(c1, c2))
                lvl = l1 + (l2 - l1) * k
            elif typ == "FM":                        # a slow wave whose speed is itself wobbling
                ratio, index = float(mo.get("ratio", 1.5)), float(mo.get("index", 2.0))
                m = math.sin(w - ph + index * math.sin(w * ratio))
                if kel[i]:
                    rgb = kelvin_rgb(max(1800, kel[i] + 1200 * depth * m))
                else:
                    h, s_, v = rgb_hsv(rgb)
                    rgb = hsv_rgb((h + 45 * depth * m) % 360, s_, v)
                lvl *= 1 - depth * 0.35 * (1 - m) / 2
            elif typ == "EUCLID":                    # gentle accents on an evenly spread rhythm
                pat = euclid(int(mo.get("hits", 3)), max(1, int(mo.get("steps", 8))))
                step_s = step_len
                pos = t / step_s - i * (mo.get("spread", 90) / 360) * len(pat) / max(1, n)
                st = int(math.floor(pos)) % len(pat)
                since = (pos - math.floor(pos)) * step_s
                env = math.exp(-since / (step_s * 0.6)) if pat[st] else 0
                lvl *= (1 - depth * 0.6) + depth * 0.6 * env
            out[f["id"]] = tuple(int(c * lvl) for c in rgb)
        return out

    def _mood(self, now_clock):
        mo = self.state["mood"]
        lt = now_clock or time.localtime()
        h = (lt.tm_hour + lt.tm_min / 60 - mo["start_hour"]) % 24
        h = min(h, mo["length_h"])
        L = mo["lanes"]
        inten = lane_value(L["intensity"], h) / 100
        warm = kelvin_rgb(lane_value(L["warmth"], h))
        col = lane_value(L["colour"], h) / 100
        tint = hex_rgb(mo["tint"])
        ids = self.groups.get(mo["group"], {}).get("fixtures", [f["id"] for f in self.fixtures])
        t = time.perf_counter() - self.t0
        out = {}
        for i, f in enumerate(self.fixtures):
            if f["id"] not in ids:
                out[f["id"]] = (0, 0, 0)
                continue
            phase = {"SERIAL": i, "PARALLEL": 0, "SCATTER": (i * 2.3) % 5}.get(mo["wave"], i)
            w = 2 * math.pi * t / max(5, mo["period"]) - phase * 1.1
            c = min(1, max(0, col + mo["drift"] / 100 * 0.35 * math.sin(w)))
            lvl = min(1, max(0, inten * (1 + mo["breathe"] / 100 * math.sin(w * 0.7))))
            out[f["id"]] = tuple(int((a * (1 - c) + b * c) * lvl) for a, b in zip(warm, tint))
        return out

    def _pick(self, items, cur, order):
        if not items:
            return None
        if order == "RANDOM" and len(items) > 1:
            return random.choice([x for x in items if x != cur] or items)
        return items[(items.index(cur) + 1) % len(items)] if cur in items else items[0]

    @staticmethod
    def rot_mix(ro):
        """ROTATION triangle: chances (calm, groove, peak) in %, summing to 100. Older settings only had
        `deep` (CALM+GROOVE share): split that half and half."""
        m = ro.get("mix")
        if isinstance(m, (list, tuple)) and len(m) == 3 and sum(float(x) for x in m) > 0:
            return [max(0.0, float(x)) for x in m]
        d = float(ro.get("deep", 50))
        return [d / 2, d / 2, 100 - d]

    @staticmethod
    def look_kind(p):
        """0 = CALM (soft, no beat), 1 = GROOVE (DEEP bank), 2 = PEAK (DRIVE bank)."""
        if p.get("soft"):
            return 0
        return 1 if p.get("bank") == "DEEP" else 2

    def _pick_look(self, looks, cur, order, mix):
        """Next look: first CALM, GROOVE or PEAK by the triangle's chances (banks with no chosen look drop out),
        then the next / a random one of that bank."""
        kind = {p["name"]: self.look_kind(p) for p in FXE.PRESETS}
        banks = [[x for x in looks if kind.get(x, 2) == k] for k in range(3)]
        w = [mix[k] if banks[k] else 0 for k in range(3)]
        if sum(w) > 0:
            r, k = random.random() * sum(w), 0
            while k < 2 and r >= w[k]:
                r -= w[k]
                k += 1
            pool = banks[k] or [x for b in banks for x in b]
        else:
            pool = [x for b in banks for x in b]
        if not pool:
            return None
        if order == "RANDOM" or cur not in pool:
            if order != "RANDOM" and cur in looks:      # NEXT: first look of that bank after the current one
                i = looks.index(cur)
                for k in range(1, len(looks) + 1):
                    if looks[(i + k) % len(looks)] in pool:
                        return looks[(i + k) % len(looks)]
            return random.choice([x for x in pool if x != cur] or pool) if order == "RANDOM" else pool[0]
        return pool[(pool.index(cur) + 1) % len(pool)]

    @staticmethod
    def _what(ro):
        """CHANGE in ROTATION: what moves on at a phrase line. BOTH, LOOK (colours stay), COLOUR (look stays)
        or ONE (each time either the look or the colours, by chance)."""
        ch = ro.get("change", "BOTH")
        if ch == "ONE":
            return random.choice(("LOOK", "COLOUR"))
        return ch if ch in ("LOOK", "COLOUR") else "BOTH"

    def _rotate(self, b):
        """ROTATION: on each phrase line (every N bars, counted from beat one) move on to the cued look and
        colours (green in the page), then cue the following ones. A cue set by hand wins until it has played."""
        rv = self.state["rave"]
        ro = rv.get("rotate") or {}
        span = 4 * max(1, int(ro.get("bars", 16)))
        if not ro.get("on") or not (ro.get("looks") or ro.get("palettes")):
            self.rot_next = None
            # no rotation: a look cued by hand (green) plays on the next phrase line, or now with GO NOW
            cue = ro.get("cue") or {}
            if not cue.get("manual"):
                self.cue_at = None
                return
            if getattr(self, "cue_at", None) is None:
                self.cue_at = (math.floor(b / span + 1e-6) + 1) * span
            if getattr(self, "rot_go", False) or b >= self.cue_at:
                names = [p["name"] for p in FXE.PRESETS]
                if cue.get("look") in names:
                    rv["preset"] = cue["look"]
                    rv["layers"] = [dict(x) for x in FXE.PRESETS[names.index(cue["look"])]["layers"]]
                if isinstance(cue.get("palette"), int) and 0 <= cue["palette"] < len(rv.get("palettes", [])):
                    rv["palette"] = cue["palette"]
                ro["cue"] = None
                rv["rotate"] = ro
                self.cue_at, self.rot_go, self.rot_changed = None, False, True
            return
        self.cue_at = None
        nxt = getattr(self, "rot_next", None)
        names = [p["name"] for p in FXE.PRESETS]
        looks = [x for x in ro.get("looks", []) if x in names]
        pals = [i for i in ro.get("palettes", []) if 0 <= i < len(rv.get("palettes", []))]
        order = ro.get("order", "NEXT")
        go = getattr(self, "rot_go", False)
        if nxt is not None and b < nxt and nxt - b <= span and not go:
            cue = ro.get("cue") or {}
            if not cue.get("manual") and (cue.get("look") not in looks + [None] or cue.get("palette") not in pals + [None]
                                          or ("mix" in cue and cue["mix"] != self.rot_mix(ro))):   # triangle moved
                ro["cue"] = None                       # bucket changed: cue again below
            if ro.get("cue"):
                return
        else:
            self.rot_go = False
            self.rot_next = (math.floor(b / span + 1e-6) + 1) * span
            first = nxt is None
            cue = ro.get("cue") or {}
            if not (first and not go and rv.get("preset") in looks and rv.get("palette") in pals):
                what = cue.get("what") or self._what(ro)
                look = cue.get("look") if cue.get("look") in names else \
                    self._pick_look(looks, rv.get("preset"), order, self.rot_mix(ro)) if what != "COLOUR" else None
                if look:
                    rv["preset"] = look
                    rv["layers"] = [dict(x) for x in FXE.PRESETS[names.index(look)]["layers"]]
                pi = cue.get("palette")
                if (not isinstance(pi, int) or not 0 <= pi < len(rv.get("palettes", []))) and what != "LOOK":
                    pi = self._pick(pals, rv.get("palette"), order)
                if pi is not None:
                    rv["palette"] = pi
        what = self._what(ro)
        ro["cue"] = {"look": self._pick_look(looks, rv.get("preset"), order, self.rot_mix(ro)) if looks and what != "COLOUR" else None,
                     "palette": self._pick(pals, rv.get("palette"), order) if pals and what != "LOOK" else None,
                     "what": what, "manual": False, "mix": self.rot_mix(ro)}
        rv["rotate"] = ro
        self.rot_changed = True

    def _auto(self, now):
        """AUTO DJ. Returns the overall intensity (0..1) and swaps to the ambient look and back.
        Fades are one smooth curve (no steps): out over fade_bars after the sound stops, in over 4 bars."""
        rv = self.state["rave"]
        au = rv.get("auto") or {}
        A = getattr(self, "audio", None) or {}
        g = getattr(self, "auto_g", 1.0)
        if not au.get("on") or not A.get("active") or not A.get("sound_t"):
            self.auto_g, self.auto_state = 1.0, ""
            if getattr(self, "ambient_from", None):
                self._ambient(False)
            return 1.0
        bar = 4 * 60 / max(60.0, float(rv["bpm"]))
        dt = min(0.2, now - getattr(self, "auto_t", now))
        self.auto_t = now
        quiet = now - A["sound_t"]
        beat_t = max(A.get("beat_t") or 0.0, getattr(self, "kick2_t", 0.0) or 0.0)
        nobeat = now - beat_t if beat_t else 1e9
        drop = now - (getattr(self, "kick2_t", 0.0) or 0.0) < 0.3
        # INTERMISSION (KP 2026-12-19): the beat has been gone for a while (or the sound stopped): the show is over
        # but the magic stays, like a cinema's low house lights. It stays until you press GO, whatever the music does.
        im_s = float(au.get("intermission_s", 30))
        if not getattr(self, "intermission", False) and (nobeat > im_s or quiet > max(bar, 8.0)):
            self.intermission = True
            self.im_t = now
        if getattr(self, "intermission", False):
            self.auto_state = "INTERMISSION · PRESS GO"
            self.auto_g = g = 1.0
            return 1.0
        if quiet > bar:                                   # silence: the set is over (or a long pause)
            g = max(0.0, g - dt / (max(1, au.get("fade_bars", 16)) * bar))
            self.auto_state = "FADING OUT" if g > 0 else "ASLEEP · WAITING FOR SOUND"
        else:
            g = min(1.0, g + dt / (4 * bar))
            self.auto_state = ""
        ambient = getattr(self, "ambient_from", None) is not None
        if not ambient and quiet < bar and nobeat > max(1, au.get("ambient_bars", 4)) * bar:
            self.melt()
            self._ambient(True)
        elif ambient and drop:
            self._ambient(False)
            g = 1.0
            # the drop is the one: make this kick beat one of a new phrase, so bars and rotation line up
            kt = getattr(self, "kick2_first", None) or self.kick2_t   # the FIRST kick back, not the one that confirmed it
            bk = self.beat_now(kt)
            target = math.ceil(bk / 64 - 1e-6) * 64
            self.beat += target - bk
            self.realigned += target - bk
            ro = rv.get("rotate") or {}
            if getattr(self, "rot_next", None) is not None:
                self.rot_next = target + 4 * max(1, int(ro.get("bars", 16)))
            self._arr_drop(target)
            soft = next((p for p in FXE.PRESETS if p["name"] == rv.get("preset")), {}).get("soft")
            if au.get("drop_hit", True) and not soft:    # soft looks: no white flash on the drop
                self.hit("WHITE HIT")
        if getattr(self, "ambient_from", None) is not None and not self.auto_state:
            self.auto_state = "AMBIENT · NO BEAT"
        self.auto_g = g
        return g * g * (3 - 2 * g)                        # smoothstep: soft start and soft landing

    def fresh(self):
        """Somebody picked something new: nothing left on from before keeps hold of the lamps (a sync check, FREEZE, a held
        STROBE or BUILD, a lamp test, the pause light). Whatever was picked last wins."""
        self.melting = None
        self.sync_on, self.sync_back = False, None
        self.frozen, self.drop_at, self.test_until = None, None, 0
        self.exec.clear()
        self.go()
        if self.newyear_running():                    # a new pick during the countdown ends it
            self.ny_preview, self.state["newyear"] = None, None
            self.rot_changed = True

    def go(self):
        """GO: leave INTERMISSION; the show fades back in over 4 bars from the next kick on."""
        if getattr(self, "intermission", False):
            self.intermission = False
            self.im_out_t = time.perf_counter()
            self.auto_g = 0.0                              # _auto fades it in over 4 bars
            if getattr(self, "ambient_from", None):
                self._ambient(False)

    def _intermission(self, out):
        """Low house lights: each lamp a slow, barely moving glow (about 12 %) in the deep colours of the palette.
        No pulses, no colour jumps: periods of 40-90 s. Fades in over 8 s from whatever was playing, and back out
        over 4 s after GO."""
        now = time.perf_counter()
        on = getattr(self, "intermission", False)
        if on:
            k = min(1.0, (now - getattr(self, "im_t", now)) / 8.0)
        else:
            k = 1.0 - min(1.0, (now - getattr(self, "im_out_t", 0.0)) / 4.0)
        if k <= 0:
            return out
        k = k * k * (3 - 2 * k)
        pal = [FXE.hex_rgb(c) for c in self.palette()] or [(255, 60, 0)]
        deep = sorted(pal, key=lambda c: 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])
        deep = [c for c in deep if max(c) > 20][:2] or [(255, 70, 10)]
        t = time.time()
        res = {}
        for i, (fid, v) in enumerate(out.items()):
            ph = i * 1.7
            a = 0.5 + 0.5 * math.sin(t * 6.283 / (53 + 11 * (i % 3)) + ph)            # which deep colour
            c1, c2 = deep[0], deep[-1]
            col = tuple(x + (y - x) * a for x, y in zip(c1, c2))
            m = max(col) or 1
            lvl = 0.12 * (1 + 0.25 * math.sin(t * 6.283 / (71 + 13 * (i % 4)) + 2 * ph))
            tgt = tuple(c / m * 255 * lvl for c in col)
            res[fid] = tuple(x + (y - x) * k for x, y in zip(v, tgt))
        return res

    def _ambient(self, on):
        rv = self.state["rave"]
        if on:
            self.ambient_from = (rv.get("preset"), [dict(x) for x in rv["layers"]])
            names = [p["name"] for p in FXE.PRESETS]
            look = (rv.get("auto") or {}).get("ambient_look", "TIDE")
            if look in names:
                rv["preset"] = look
                rv["layers"] = [dict(x) for x in FXE.PRESETS[names.index(look)]["layers"]]
        else:
            name, layers = self.ambient_from
            rv["preset"], rv["layers"] = name, layers
            self.ambient_from = None
            self.live_drop_b = self.beat_now()                # live SHOW: the next 16 bars are a drop
        self.rot_changed = True

    def _arr_apply(self, i):
        rv = self.state["rave"]
        st = rv["arrange"]["steps"][i]
        names = [p["name"] for p in FXE.PRESETS]
        if st.get("look") in names:
            rv["preset"] = st["look"]
            rv["layers"] = [dict(x) for x in FXE.PRESETS[names.index(st["look"])]["layers"]]
        if isinstance(st.get("palette"), int) and 0 <= st["palette"] < len(rv.get("palettes", [])):
            rv["palette"] = st["palette"]
        self.arr_pos = i
        self.rot_changed = True

    def _arrange(self, b):
        """ARRANGE: a sequence of sections (look + colours + length in bars), played in order like a sequencer.
        Starts on the bar it is switched on in; loops at the end."""
        ar = self.state["rave"].get("arrange") or {}
        steps = ar.get("steps") or []
        if not ar.get("on") or not steps:
            self.arr_pos = None
            return False
        if getattr(self, "arr_pos", None) is None or self.arr_pos >= len(steps):
            self.arr_start = math.floor(b / 4 + 1e-6) * 4
            self._arr_apply(0)
        while b >= self.arr_start + 4 * max(1, int(steps[self.arr_pos].get("bars", 16))):
            self.arr_start += 4 * max(1, int(steps[self.arr_pos].get("bars", 16)))
            if self.arr_pos + 1 >= len(steps) and not ar.get("loop", True):
                self.arr_start = b
                break
            self._arr_apply((self.arr_pos + 1) % len(steps))
        return True

    def _arr_drop(self, at):
        """A drop jumps the arrangement to its next section marked DROP (if there is one)."""
        ar = self.state["rave"].get("arrange") or {}
        steps = ar.get("steps") or []
        if not ar.get("on") or getattr(self, "arr_pos", None) is None:
            return
        n = len(steps)
        for k in range(1, n + 1):
            i = (self.arr_pos + k) % n
            if steps[i].get("drop"):
                self.arr_start = at
                self._arr_apply(i)
                return

    def set_playing(self):
        st = getattr(self, "set", None)
        return st is not None and st.get("playing")

    def set_pos(self, now):
        st = self.set
        return st["t"] + (now - st["t_at"]) if st.get("playing") else st["t"]

    def _set_mode(self, now):
        """SET MODE: the recorded set plays in the page; the night's choreography sets the clock, the looks,
        colours, range and cues. Returns (beat to render at, overall level)."""
        st, rv, ch = self.set, self.state["rave"], self.set["choreo"]
        lat = rv.get("latency_set", 120) / 1000
        t = self.set_pos(now)
        bt, bpm, last = ch.beat_at(t)
        self.beat, self.beat_t = bt, now                      # the clock IS the recording's beat grid
        rv["bpm"] = round(bpm, 2)
        tl = t + lat                                          # run ahead of the lamps' lag
        b, _, lastl = ch.beat_at(tl)
        if last is not None:
            self.kick_t = now - (t - last)                    # REACT follows the recorded kicks
        step = ch.step_at(tl)
        if step and step is not st.get("step"):
            st["step"] = step
            names = [p["name"] for p in FXE.PRESETS]
            if step[1] in names:
                rv["preset"] = step[1]
                rv["layers"] = [dict(x) for x in FXE.PRESETS[names.index(step[1])]["layers"]]
            pn = [p.get("name") for p in rv.get("palettes", [])]
            if step[2] in pn:
                rv["palette"] = pn.index(step[2])
            st["range"] = (step[3], step[4])
            self.rot_changed = True
        prev = st.get("cue_t", tl)
        if tl < prev - 1 or tl - prev > 5:                    # jumped (seek): don't fire everything in between
            prev = tl
        st["t_light"], st["b_light"] = tl, b
        if st.get("show"):                                    # the light score draws drops, peaks and clouds itself
            seg = st["show"].seg_at(tl)[1]
            pn = [p.get("name") for p in rv.get("palettes", [])]
            if seg in pn:
                rv["palette"] = pn.index(seg)
            st["cue_t"] = tl
            return b, ch.level_at(tl)
        for ct, kind, ln, sz in ch.hits_between(prev, tl):
            if kind == "DROP":
                self.exec["DROP"] = b
                self.next_colour()
            elif kind == "HIT":
                self.flash_until = now + 0.12
            elif kind == "FILL":
                self.fill_end = ch.beat_at(ct + ln)[0]
                st["fill_style"] = "ROLL" if sz >= 1 else None   # big drops roll in, the rest use the look's own fill
            elif kind == "STROBE":
                self.exec["STROBE"] = b
                st["strobe_until"] = ct + ln
        if "STROBE" in self.exec and tl >= st.get("strobe_until", 0):
            self.exec.pop("STROBE", None)
        st["cue_t"] = tl
        return b, ch.level_at(tl)

    # where a lamp hangs, seen from the listener, when its name doesn't say it right (SETUP): (place, degrees)
    SPOTS = {"front": (0, 0.0), "front left": (-1, -40.0), "front right": (1, 40.0), "behind left": (DIR.BACK, -140.0),
             "behind": (DIR.BACK, 180.0), "behind right": (DIR.BACK, 140.0), "far corner": (1, 75.0)}

    def set_lamps(self, fixtures=None):
        """[(id, fast, place)] for the light score: place -1 left, 0 middle, 1 right, DIR.BACK = behind the listener."""
        fixtures = self.fixtures if fixtures is None else fixtures
        n, rv = len(fixtures), self.state["rave"]
        lamps = []
        for i, f in enumerate(fixtures):
            nm = (f.get("name", "") + " " + f.get("id", "")).lower()
            if f.get("spot") in self.SPOTS:
                lamps.append((f["id"], self.lamp_grid(f, rv["bpm"]) <= 0.25, self.SPOTS[f["spot"]][0]))
                continue
            front = [g for g in fixtures if not DIR.is_back(g.get("name", "") + " " + g.get("id", ""))]
            k = front.index(f) if f in front else 0
            nf = len(front)
            place = DIR.BACK if DIR.is_back(nm) else -1 if "left" in nm else 1 if "right" in nm \
                else 0 if any(w in nm for w in ("middle", "centre", "center", "mid", "main")) else (2 * k / (nf - 1) - 1 if nf > 1 else 0)
            lamps.append((f["id"], self.lamp_grid(f, rv["bpm"]) <= 0.25, place))
        return lamps

    def lamp_angles(self):
        """{id: degrees around the listener}: 0 = front middle, left window -40, right window +40, behind 180
        (behind on the right +140, behind on the left -140). EACH ROOM ITS OWN: every room has its own circle."""
        rooms = {}
        for f in self.fixtures:
            rooms.setdefault((f.get("room") or self.MAIN_ROOM) if getattr(self, "per_room", False) else None, []).append(f)
        out = {}
        for fx in rooms.values():
            names = {f["id"]: (f.get("name", "") + " " + f.get("id", "")).lower() for f in fx}
            for fid, _, place in self.set_lamps(fx):
                nm = names[fid]
                out[fid] = 40.0 * place if place != DIR.BACK else -140.0 if "left" in nm else 140.0 if "right" in nm else 180.0
            for f in fx:
                if f.get("spot") in self.SPOTS:
                    deg = self.SPOTS[f["spot"]][1]
                    out[f["id"]] = -deg if f["spot"] == "far corner" and "left" in names[f["id"]] else deg
        return out

    def to_next_line(self):
        """Seconds until the running show's next 16th note (where its hits sit), None without one: the send loop draws a
        frame right then, so a hit leaves on the beat instead of up to one frame after it."""
        if self.state.get("mode") != "rave" or self.frozen:
            return None
        now, rv = time.perf_counter(), self.state["rave"]
        if self.set_playing():
            b, bpm, _ = self.set["choreo"].beat_at(self.set_pos(now) + rv.get("latency_set", 120) / 1000)
        else:
            bpm = float(rv["bpm"])
            b = self.beat_now(now) + rv.get("latency", 60) / 1000 * bpm / 60
        return (math.floor(b * 4 + 1e-4) + 1 - b * 4) * 15 / max(30.0, bpm)

    def _long_shape(self, now):
        """The music's long shape as it plays: 0.55 in its quiet stretches .. 1 at the top of a crescendo. 1 without live
        sound, and for music that stays at one level (no invented drama)."""
        db, a = getattr(self, "live_db", None), getattr(self, "audio", None) or {}
        dt = min(0.5, max(0.0, now - getattr(self, "ls_t", now)))
        self.ls_t = now
        if db is None or not a.get("active") or not a.get("sound_t"):
            return 1.0
        slow = getattr(self, "ls", db)
        if db > slow - 24:
            self.heard_t = now
        elif now - getattr(self, "heard_t", now) < 8:      # it broke off at once: so does the light, until it is back
            return 0.12 if now - self.heard_t > 0.6 else getattr(self, "ls_out", 1.0)
        if now - a["sound_t"] > 2:
            return 1.0
        slow += (db - slow) * min(1.0, dt / 4.0)                   # 4 s: a crescendo, not a drum hit
        hi = max(slow, getattr(self, "ls_hi", slow) - dt / 20)     # the range of the last minutes, forgotten slowly
        lo = min(slow, getattr(self, "ls_lo", slow) + dt / 20)
        self.ls, self.ls_hi, self.ls_lo = slow, hi, lo
        self.ls_out = 1.0 if hi - lo < 6 else 0.55 + 0.45 * (slow - lo) / (hi - lo)
        return self.ls_out

    def _live_show(self, b, now, pal, best):
        """Live RAVE with one of the five SET MODE directors: sections from AUTO DJ (no beat = break,
        16 bars after the kicks return = drop), motif changes every 8 bars, fader ride from the input level,
        colours from the current palette (so rotation / colour changes still work)."""
        rv = self.state["rave"]
        story = rv["show"]
        lab = "break" if getattr(self, "ambient_from", None) is not None else \
              "drop" if b - getattr(self, "live_drop_b", -1e9) < 64 else "groove"
        if lab != getattr(self, "live_lab", None):
            self.live_lab = lab
            self.live_sec = getattr(self, "live_sec", 0) + 1
            self.live_s0 = now
            self.live_b0 = b
        # fader ride: the input level against its own recent range (slow envelopes), stretched
        lv = float(getattr(self, "live_level", 0.0) or 0.0)
        dt = min(0.2, max(0.0, now - getattr(self, "live_t", now)))
        self.live_t = now
        hi = getattr(self, "live_hi", lv)
        lo = getattr(self, "live_lo", lv)
        hi = lv if lv > hi else hi - (hi - lv) * dt / 20
        lo = lv if lv < lo else lo + (lv - lo) * dt / 20
        self.live_hi, self.live_lo = hi, lo
        r = max(0.0, min(1.0, (lv - lo) / max(0.05, hi - lo)))
        y = getattr(self, "live_ride", r)
        y = r if r > y else y + (r - y) * (1 - math.exp(-dt / 2.5))
        self.live_ride = y
        ride = 0.25 + 0.75 * y * y if (getattr(self, "audio", None) or {}).get("active") else 0.8
        punch = float((rv.get("show_punch") or {}).get(story, 0.5))
        cols = sorted([FXE.hex_rgb(c) for c in pal if max(FXE.hex_rgb(c)) > 8] or [FXE.hex_rgb(pal[0])],
                      key=lambda c: 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])
        spb = 60 / max(60.0, float(rv["bpm"]) * float(rv.get("speed", 1) or 1))
        lamps = self.set_lamps()
        bb = b * float(rv.get("speed", 1) or 1)
        c = {"t": now, "b": bb, "spb": spb, "ride": y, "u": 0.0, "s0": self.live_s0, "n": len(lamps), "onset": 0.0,
             "allfast": all(x[1] for x in lamps)}
        block = int(max(0.0, b - self.live_b0) // 32)
        motif = DIR.motif_for(story, lab, block, self.live_sec)
        pol = DIR.DIRECTORS[story].get("fast_kick")
        kt = getattr(self, "kick_t", None)
        kick = math.exp(-max(0.0, now - kt) / 0.16) if kt and now >= kt else 0.0
        front = sorted([x for x in lamps if x[2] != DIR.BACK], key=lambda x: x[2])
        c["n"] = len(front) or 1
        for rank, (fid, fast, place) in enumerate(front + [x for x in lamps if x[2] == DIR.BACK]):
            if place == DIR.BACK:
                m, cp = DIR.back_light(story, motif, c, len(front), fast)
            else:
                m, cp = motif(c, (rank, place, (place + 1) / 2, fast))
            m = max(0.0, m) ** (0.55 + 1.6 * punch)
            if isinstance(cp, tuple):
                col = cp
            else:
                p = max(0.0, min(1.0, cp)) * (len(cols) - 1)
                q = min(len(cols) - 2, int(p)) if len(cols) > 1 else 0
                col = tuple(cols[q][k] + (cols[q + 1][k] - cols[q][k]) * (p - q) for k in range(3)) if len(cols) > 1 else cols[0]
            lvl = m * (0.6 + 0.4 * ride if lab == "break" else ride)
            if fast and ((pol and pol == lab) or (punch > 0.7 and lab in ("groove", "drop"))):
                lvl *= 0.55 + 0.45 * kick
            best[fid] = (max(0.0, min(1.0, lvl)), tuple(int(max(0, min(255, x))) for x in col))

    def set_punch(self):
        """PUNCH <-> FLOW of the current story (SET page), 0 = flow, 1 = punch."""
        se = self.state.get("set", {})
        ch = (getattr(self, "set", None) or {}).get("choreo")
        return float((se.get("punch") or {}).get(ch.story_name if ch else "", 0.5))

    def _set_show(self, b, ag):
        """SET MODE with the light score (setshow.Score): looks and rotation are bypassed."""
        st, rv = self.set, self.state["rave"]
        lamps = self.set_lamps()
        if hasattr(st["show"], "angles"):                   # ALBUM SHOW: movements go by where each lamp hangs
            st["show"].angles = self.lamp_angles()
        punch = self.set_punch()
        # FLOW: every lamp glides (one-pole smoothing, up to ~0.35 s); full PUNCH: no smoothing at all.
        # A one-pole glide arrives about tau late, so the score is drawn tau ahead: the glide lands on the beat.
        tau = 0.35 * (1 - punch) ** 1.5
        if hasattr(st["show"], "kick_t"):          # an album's show glides by itself: a glide here would blunt its kicks
            tau = 0.0
        lead = tau if tau > 0.01 else 0.0
        # a lamp off in a far corner only adds the room, not the show: it stays out and joins at the big moments
        far = {f["id"] for f in self.fixtures if f.get("spot") == "far corner"}
        near = [x for x in lamps if x[0] not in far] or lamps
        res = st["show"].render(st["t_light"] + lead, b + lead * rv["bpm"] / 60, rv["bpm"], near,
                                flicker=bool(self.state.get("set", {}).get("flicker")), punch=punch)
        if len(near) < len(lamps):
            shape = getattr(st["show"], "shape", None)
            rise = st["show"]._lerp(shape, st["t_light"]) if shape else 0.0
            k = max(0.0, min(1.0, (rise - 0.65) / 0.3))
            lvl, col = res[min(near, key=lambda x: abs(x[2]))[0]]                 # what the front lamp shows
            for fid, _, _ in lamps:
                if fid in far:
                    res[fid] = (lvl * 0.7 * k * k * (3 - 2 * k), col)
        hit = st["show"].render(st["t_light"], b, rv["bpm"], lamps, flicker=bool(self.state.get("set", {}).get("flicker")),
                                punch=punch) if lead else res       # hits are not smoothed, so they use the real time
        now = time.perf_counter()
        fl = st.setdefault("flow", {})
        dt = now - st.get("flow_t", now)
        st["flow_t"] = now
        if tau > 0.01 and 0 < dt < 0.5:
            a = 1 - math.exp(-dt / tau)
            for fid, (lvl, col) in list(res.items()):
                pl, pc = fl.get(fid, (lvl, col))
                hl, hc = hit.get(fid, (0.0, col))
                if hl >= 0.95 and pl < 0.5:                    # hits from the dark still land at once, on time
                    nl, nc = hl, hc
                else:
                    nl = pl + (lvl - pl) * a
                    nc = tuple(x + (y - x) * a for x, y in zip(pc, col))
                fl[fid] = (nl, nc)
                res[fid] = (nl, tuple(int(x) for x in nc))
        else:
            fl.update(res)
        # PAUSED: the show sinks slowly (4 s) into a soft, deep, gently breathing light in the colours of the moment;
        # PLAY brings it back quickly
        pt = getattr(self, "pause_t", now)
        pdt = max(0.0, min(0.5, now - pt))
        self.pause_t = now
        pw = getattr(self, "pause_w", 0.0)
        pw = min(1.0, pw + pdt / 4.0) if not st.get("playing") else max(0.0, pw - pdt / 0.6)
        self.pause_w = pw
        if pw > 0:
            k = pw * pw * (3 - 2 * pw)
            cols = st["show"]._pal_cols(st["t_light"])
            cols = cols[:max(1, (2 * len(cols) + 2) // 3)]          # the deeper colours of the palette
            for fid, fast, place in lamps:
                u = (place + 1) / 2 * (len(cols) - 1)
                q = min(len(cols) - 2, int(u)) if len(cols) > 1 else 0
                col = tuple(cols[q][j] + (cols[q + 1][j] - cols[q][j]) * (u - q) for j in range(3)) if len(cols) > 1 else cols[0]
                lvl = 0.13 + 0.03 * math.sin(2 * math.pi * (now / 11.0 + 0.27 * place))   # KP: half or less of 0.30
                l0, c0 = res.get(fid, (0.0, col))
                res[fid] = (l0 + (lvl - l0) * k, tuple(int(a + (c - a) * k) for a, c in zip(c0, col)))
        if getattr(self, "sync_on", False) and st.get("playing"):   # SYNC CHECK: quick lamps flash white on the recorded beats
            dv = float(getattr(self, "sync_div", 1.0))
            fr = b / dv - math.floor(b / dv)
            on_len = 0.4 / dv if dv > 1 else 0.4
            res = {fid: ((1.0 if fast and fr < on_len else 0.0), (255, 255, 255)) for fid, fast, _ in lamps}
            ag = 1.0                                           # the check always flashes at full: dips don't apply
        self.step = int(math.floor(b * 4)) % 16
        out = {}
        for fid, (lvl, rgb) in res.items():
            lvl *= ag
            out[fid] = tuple(c * lvl for c in rgb) if lvl >= 0.015 else (0.0, 0.0, 0.0)
        return out

    def _rave(self):
        rv = self.state["rave"]
        now = time.perf_counter()
        if self.set_playing() or (getattr(self, "set", None) and self.set.get("show") and not self.set.get("parked")):
            # a loaded set keeps the lamps even while paused (it sinks into its pause light): before, a pause
            # handed the lamps back to the normal RAVE looks, which kept going wild
            b, ag = self._set_mode(now)
            self.psy_b = b
            if self.set.get("show"):
                return self._set_show(b, ag)
        else:
            b = self.beat_now(now) + rv.get("latency", 60) / 1000 * rv["bpm"] / 60   # run ahead of the lamps' lag
            ag = self._auto(now) * self._long_shape(now)
            self.psy_b = b
        if self.set_playing():
            pass                                              # the choreography picks looks and colours
        elif getattr(self, "ambient_from", None) is None:
            # ARRANGE (sequencer) wins over ROTATION; both wait while AUTO DJ holds the ambient look
            if not self._arrange(b):
                self._rotate(b)
        self.step = int(math.floor(b * 4)) % 16
        # Each lamp gets changes only as often as it can really follow (its measured speed, see LAMPS):
        # the look is sampled on that lamp's note grid, so every change is complete and lamps stay together
        pal = self.palette()
        grid = {f["id"]: self.lamp_grid(f, rv["bpm"]) for f in self.fixtures}
        cgrid = {f["id"]: self.lamp_grid(f, rv["bpm"], colour=True) for f in self.fixtures}
        bq = {fid: math.floor(b / g + 1e-6) * g for fid, g in grid.items()}
        best = {f["id"]: (0.0, (0, 0, 0)) for f in self.fixtures}
        spb = 60 / rv["bpm"]
        kt = getattr(self, "kick_t", None)
        angles = self.lamp_angles()
        for g in set(grid.values()):
            bg = math.floor(b / g + 1e-6) * g
            if g <= 0.25:
                # a quick lamp (E14) shows every change at once, with no crossfade of its own, so a grid makes
                # fades into visible stairs: it follows the look continuously instead (hits still land on time)
                bg = b
            # live kick envelope, sampled at this grid point (so REACT changes land on the lamp's grid too)
            tg = now - (b - bg) * spb
            kick = math.exp(-max(0.0, tg - kt) / max(0.12, spb * 0.5)) if kt and tg >= kt else 0.0
            spd = float(rv.get("speed", 1) or 1)
            for ly in rv["layers"]:
                if spd != 1:                                  # SPEED on PLAY: half time / double time of every look
                    ly = dict(ly, rate=float(ly.get("rate", 1)) / spd)
                # curves (sine, swing, faded hits) run continuously: the bulb's own crossfade then smooths
                # between updates instead of showing steps. Hits stay on the lamp's grid so they land together.
                smooth = ly.get("form") in ("SINE", "SWING", "HOLD") or ly.get("soft", 0) >= 40
                ids = self.group_ids(ly.get("group"))
                if not smooth:
                    # a slow lamp can't show a pattern faster than two of its steps: it plays it in half time
                    # (or quarter time...), so it keeps the look's character instead of freezing on one state
                    cyc = float(ly.get("rate", 1))
                    m = 1
                    while cyc * m < 2 * g - 1e-6 and m < 16:
                        m *= 2
                    if m > 1:
                        ly = dict(ly, rate=cyc * m)
                for part, ang in self._by_room(ids, angles, ly.get("space")):
                    vals = FXE.layer_values(ly, part, b if smooth else bg, pal, kick, ang)
                    for fid, (lvl, rgb) in vals.items():
                        if fid in best and grid[fid] == g and lvl >= best[fid][0]:   # HTP: highest level wins
                            if not smooth and ly.get("colour_mode") != "FADE":
                                # colour only switches on the lamp's (slow) colour grid; hits keep the colour they have
                                cg = cgrid[fid]
                                rgb = FXE.layer_values(ly, part, math.floor(b / cg + 1e-6) * cg, pal, 0, ang)[fid][1]
                            best[fid] = (lvl, rgb)
        all_ids = [f["id"] for f in self.fixtures]
        # executors on top
        if getattr(self, "drop_at", None) is not None and b >= self.drop_at:
            self._fire_drop(self.drop_at)
            b = self.beat_now(now) + rv.get("latency", 60) / 1000 * rv["bpm"] / 60
            bq = {fid: math.floor(b / g + 1e-6) * g for fid, g in grid.items()}
        if "BUILD" in self.exec and b >= self.exec["BUILD"]:   # riser: strobe doubles in speed every 2 bars, 8 bars
            u = b - self.exec["BUILD"]
            if u >= 32:
                self._fire_drop(self.exec["BUILD"] + 32)
                b = self.beat_now(now) + rv.get("latency", 60) / 1000 * rv["bpm"] / 60
                bq = {fid: math.floor(b / g + 1e-6) * g for fid, g in grid.items()}
            else:
                rate = [2, 1, 0.5, 0.25][min(3, int(u // 8))]       # one on/off cycle: half bar ... 1/16
                lvl = 0.35 + 0.65 * u / 32
                c = FXE.hex_rgb(pal[0])
                for fid in all_ids:
                    half = max(grid[fid], rate / 2)             # never faster than the lamp can follow
                    on = int(math.floor(bq[fid] / half + 1e-6)) % 2 == 0 and u <= 31   # last beat: blackout
                    best[fid] = (lvl if on else 0.0, c)
        if rv.get("show") in DIR.DIRECTORS and not self.set_playing():
            self._live_show(b, now, pal, best)               # a SHOW (director) instead of the look's layers
        if "STROBE" in self.exec:                    # as fast as each lamp can really flash
            sp = self.set_playing()
            c = (255, 255, 255) if sp else FXE.hex_rgb(pal[-1])   # SET peaks: pure white strobe
            for fid in all_ids:
                if sp and grid.get(fid, 0.25) >= 0.5:
                    best[fid] = (1.0, FXE.hex_rgb(pal[-1]))   # slow lamps can't strobe: they burn the peak colour
                    continue
                on = int(math.floor(bq[fid] / grid[fid] + 1e-6)) % 2 == 0
                best[fid] = (1.0 if on else 0.0, c)
        for name, length in (("STAB", 1.0), ("DROP", 4.0)):
            if name in self.exec:
                u = (max(bq.values()) - self.exec[name]) / length
                if u < 0:
                    continue
                if u >= 1:
                    self.exec.pop(name)
                    continue
                lvl = (1 - u) ** 2
                c = FXE.hex_rgb(pal[(1 if name == "STAB" else 0) % len(pal)])
                for fid in all_ids:
                    if lvl >= best[fid][0]:
                        best[fid] = (lvl, c)
        self._fill(b, bq, best, pal, all_ids)
        if getattr(self, "sync_on", False):
            # SYNC TOOL: quick lamps flash white exactly on every beat, slow lamps stay dark,
            # so you can judge by eye whether the flash lands on the kick
            dv = float(getattr(self, "sync_div", 1.0))         # flash every 1/8, beat, 2 beats or bar (on the 1)
            fr = b / dv - math.floor(b / dv)
            on_len = 0.4 / dv if dv > 1 else 0.4                 # the same short flash, just longer gaps
            for fid in all_ids:
                quick = grid[fid] <= 0.5
                # a hard on/off flash (not a short fade): a lamp that only takes ~8 changes a second
                # would otherwise catch the fade at random points and look uneven
                best[fid] = (1.0 if quick and fr < on_len else 0.0, (255, 255, 255))
        rg = (rv.get("ranges") or {}).get(rv.get("preset"))    # this look's own RANGE (PLAY), else the general one
        if self.set_playing() and self.set.get("range"):
            rg = self.set["range"]                             # SET MODE: the choreography's range for this part
        lo, hi = (rg[0] / 100, rg[1] / 100) if rg else (rv.get("floor", 0) / 100, rv.get("ceiling", 100) / 100)
        out = {}
        for fid, (lvl, rgb) in best.items():
            lvl = (lo + (hi - lo) * lvl) * ag
            if lvl < 0.02 and lo == 0:
                lvl = 0.0                            # dark: the driver holds the dimmest step (or switches off)
            out[fid] = tuple(c * lvl for c in rgb)
        return out
