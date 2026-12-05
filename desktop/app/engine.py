"""
STROBOCOP engine: turns the show state (MOOD curves or RAVE layers) into one colour per fixture,
many times a second. Pure Python, no hardware here: drivers take the colours and send them out.
"""
import math
import random
import time

COLOURS = ["#35E0FF", "#FF2E88", "#FFB000", "#9DFF3A", "#7A5CFF", "#F2F6FA"]
FX = ["STAB", "FLAG RUN", "CHASE", "PULSE", "STROBE", "DRIFT"]
TRIGGERS = ["KICK", "SNARE", "HAT", "BAR"]
RATES = [16, 8, 4, 2, 1]            # 1/1, 1/2, 1/4, 1/8, 1/16 of a bar, in 16th steps
SYNC = ["SERIAL", "PARALLEL", "BOUNCE", "RANDOM"]
EASE = ["SMOOTH", "LINEAR", "STEP", "EASE IN"]


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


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


def default_state():
    return {
        "mode": "direct",
        "direct": {"group": "C", "assign": {},
                   # gentle movement on top of the chosen colours
                   "motion": {"type": "STILL", "period": 20, "depth": 40, "spread": 90,
                              "ratio": 1.5, "index": 2.0, "hits": 3, "steps": 8, "step_s": 1.0,
                              # sync: lengths follow the tempo in musical steps instead of seconds
                              "sync": False, "period_beats": 16, "step_beats": 1}},   # assign: fixture_id -> {"type": "colour"|"white", "colour", "kelvin", "intensity"}
        "master": 85,
        "snappy": False,          # True = one packet per change (faster, slightly less exact colours when dim)
        "blackout": False,
        "sleep": {
            "bedtime": "00:00",                     # lights are off from here
            "lat": 52.52, "lon": 13.40,             # for the sunset time; change in the page
            "curve": "SMOOTH",                      # how stops blend: SMOOTH | LINEAR | EASE IN | EASE OUT
            "stops": [                              # at: 0 = sunset, 1 = bedtime
                {"at": 0.0, "colour": "#FFE4C4", "intensity": 85},
                {"at": 0.35, "colour": "#FFB060", "intensity": 65},
                {"at": 0.7, "colour": "#FF6A1E", "intensity": 35},
                {"at": 1.0, "colour": "#FF2200", "intensity": 4},
            ],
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
            "layers": [
                {"on": True, "group": "A", "fx": 1, "trig": 0, "rate": 2, "sync": 0, "spread": 90, "decay": 180, "col": 0},
                {"on": True, "group": "B", "fx": 0, "trig": 1, "rate": 1, "sync": 1, "spread": 0, "decay": 60, "col": 1},
                {"on": False, "group": "C", "fx": 4, "trig": 2, "rate": 4, "sync": 3, "spread": 0, "decay": 30, "col": 5},
            ],
        },
    }


def sunset_hour(lat, lon, lt=None):
    """Local sunset as decimal hours (sunrise equation, good to a few minutes). No internet needed."""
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
    cos_h = (math.cos(rad(90.833)) - sin_dec * math.sin(rad(lat))) / (cos_dec * math.cos(rad(lat)))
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


def sleep_colour(sl, u):
    """Colour and intensity at position u (0 = sunset, 1 = bedtime) along the stops."""
    st = sorted(sl["stops"], key=lambda x: x["at"])
    if u <= st[0]["at"]:
        a = b = st[0]; k = 0
    elif u >= st[-1]["at"]:
        a = b = st[-1]; k = 0
    else:
        for a, b in zip(st, st[1:]):
            if u <= b["at"]:
                break
        k = ease((u - a["at"]) / max(1e-6, b["at"] - a["at"]), sl.get("curve", "SMOOTH"))
    ca, cb = hex_rgb(a["colour"]), hex_rgb(b["colour"])
    rgb = tuple(x + (y - x) * k for x, y in zip(ca, cb))
    inten = a["intensity"] + (b["intensity"] - a["intensity"]) * k
    return rgb, inten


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

MOTIONS = ["STILL", "DRIFT", "BREATHE", "ROTATE", "FM", "EUCLID"]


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


def layer_pattern(layer, group_ids):
    """Which fixture fires on which 16th step for one layer. Returns {step: [(fixture_id, level)]}."""
    n = len(group_ids)
    if n == 0:
        return {}
    every = RATES[layer["rate"]]
    off = every // 2 if layer["trig"] == 1 and every > 1 else 0
    out = {s: [] for s in range(16)}
    k = 0
    rnd = random.Random(7)
    for st in range(16):
        if (st - off) % every:
            continue
        if layer["sync"] == 1:  # PARALLEL, optionally fanned out by phase spread
            for j, f in enumerate(group_ids):
                d = round(layer["spread"] / 360 * every * j / n)
                out[(st + d) % 16].append((f, 1.0))
        else:
            if layer["sync"] == 0:
                idx = k % n
            elif layer["sync"] == 2:
                p = max(1, 2 * (n - 1))
                m = k % p
                idx = m if m < n else p - m
            else:
                idx = rnd.randrange(n)
            out[st].append((group_ids[idx], 1.0))
            if layer["fx"] == 1 and n > 1:  # FLAG RUN keeps a tail on the previous fixture
                out[st].append((group_ids[(idx - 1) % n], 0.45))
        k += 1
    return out


class Engine:
    def __init__(self, fixtures, groups, state=None):
        self.fixtures = fixtures                       # list of dicts with "id"
        self.groups = groups                           # {"A": {"fixtures": [...]}, ...}
        self.state = state or default_state()
        self.t0 = time.monotonic()
        self.step = -1
        self.flash_until = 0.0
        self.env = {f["id"]: [0.0, (0, 0, 0)] for f in fixtures}   # level, colour per fixture (rave)
        self.decay = {f["id"]: 0.18 for f in fixtures}
        self.beat_phase_t = self.t0                    # time of the last bar start (audio can re-sync)
        self.fade = None                               # (start, seconds, from_frame) for "going to bed now"
        self.last = {f["id"]: (0, 0, 0) for f in fixtures}

    # ---- inputs -------------------------------------------------------------
    def on_beat(self, bpm=None, downbeat=False):
        """Audio analysis calls this on each detected kick, to lock the step clock to the music."""
        now = time.monotonic()
        if bpm and not self.state["rave"].get("bpm_lock"):
            self.state["rave"]["bpm"] = float(bpm)
        if downbeat:
            self.beat_phase_t = now
            return
        # snap the clock so this kick lands exactly on a quarter note, keeping the bar position
        q = 60 / self.state["rave"]["bpm"]
        n = round((now - self.beat_phase_t) / q)
        self.beat_phase_t = now - n * q

    def bed_now(self, minutes=None):
        mins = minutes or self.state["sleep"].get("fade_min", 25)
        self.fade = (time.monotonic(), mins * 60, dict(self.last))

    def cancel_fade(self):
        self.fade = None
        self.state["sleep"]["asleep"] = False

    def testing(self):
        return time.monotonic() < getattr(self, "test_until", 0)

    def hit(self, name):
        if name == "SPEED TEST":
            self.test_until = time.monotonic() + 4
        if name == "WHITE HIT":
            self.flash_until = time.monotonic() + 0.12
        elif name == "BLACKOUT":
            self.state["blackout"] = not self.state["blackout"]

    # ---- output -------------------------------------------------------------
    def frame(self, now_clock=None):
        """Return {fixture_id: (r, g, b)} for this instant, master and blackout applied."""
        s = self.state
        if s["blackout"]:
            return {f["id"]: (0, 0, 0) for f in self.fixtures}
        if time.monotonic() < self.flash_until:
            return {f["id"]: (255, 255, 255) for f in self.fixtures}
        if self.testing():                     # red/blue at 4 flips a second: shows how fast the lamps follow
            c = (255, 0, 0) if int(time.monotonic() * 4) % 2 else (0, 0, 255)
            return {f["id"]: c for f in self.fixtures}
        if self.fade:
            t0, dur, start = self.fade
            u = (time.monotonic() - t0) / dur
            if u >= 1:
                self.fade = None
                s["sleep"]["asleep"] = True       # stays off until the next day, then the program resumes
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
        if s["mode"] == "rave":
            out = self._rave()
        elif s["mode"] == "mood":
            out = self._sleep(now_clock)
        else:
            out = self._direct()
        m = s["master"] / 100
        out = {k: tuple(int(c * m) for c in v) for k, v in out.items()}
        self.last = out
        return out

    def _sleep(self, now_clock):
        sl = self.state["sleep"]
        u, _, _ = sleep_position(sl, now_clock)
        if sl.get("asleep") and u < 0:
            sl["asleep"] = False                  # a new day: program runs again
        if u > 1 or sl.get("asleep"):
            return {f["id"]: (0, 0, 0) for f in self.fixtures}
        rgb, inten = sleep_colour(sl, max(0.0, u))
        return {f["id"]: tuple(int(c * inten / 100) for c in rgb) for f in self.fixtures}

    def _direct(self):
        dr = self.state.get("direct", {})
        a = dr.get("assign", {})
        mo = dr.get("motion") or {"type": "STILL"}
        n = len(self.fixtures)
        base, kel = [], []
        for f in self.fixtures:
            d = a.get(f["id"]) or {"type": "white", "kelvin": 3000, "intensity": 70}
            rgb = kelvin_rgb(d.get("kelvin", 3000)) if d.get("type") == "white" else hex_rgb(d.get("colour", "#FFFFFF"))
            base.append((rgb, d.get("intensity", 70) / 100))
            kel.append(d.get("kelvin", 3000) if d.get("type") == "white" else None)
        typ = mo.get("type", "STILL")
        if mo.get("sync"):
            beat = 60 / max(30.0, float(self.state["rave"]["bpm"]))
            t = time.monotonic() - self.beat_phase_t          # locked to the beat clock
            per = max(0.1, beat * float(mo.get("period_beats", 16)))
            step_len = max(0.05, beat * float(mo.get("step_beats", 1)))
        else:
            t = time.monotonic() - self.t0
            per = max(1.0, float(mo.get("period", 20)))
            step_len = max(0.2, float(mo.get("step_s", 1.0)))
        depth, spread = mo.get("depth", 40) / 100, math.radians(mo.get("spread", 90))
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
        t = time.monotonic() - self.t0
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

    def _rave(self):
        rv = self.state["rave"]
        now = time.monotonic()
        step_len = 60 / rv["bpm"] / 4
        step = int((now - self.beat_phase_t) / step_len) % 16
        if step != self.step:
            self.step = step
            for layer in rv["layers"]:
                if not layer["on"]:
                    continue
                ids = self.groups.get(layer["group"], {}).get("fixtures", [])
                for fid, lvl in layer_pattern(layer, ids).get(step, []):
                    if fid in self.env and lvl >= self.env[fid][0]:
                        self.env[fid] = [lvl, hex_rgb(layer.get("hex") or COLOURS[layer["col"]])]
                        self.decay[fid] = layer["decay"] / 1000
        out = {}
        dt = 1 / 40
        for fid, (lvl, rgb) in self.env.items():
            out[fid] = tuple(int(c * lvl) for c in rgb)
            # exponential fall-off: short decay = stab, long decay = smooth
            self.env[fid][0] = lvl * math.exp(-dt / max(0.02, self.decay[fid]) * 2.3)
        return out
