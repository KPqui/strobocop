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
        "direct": {"group": "C", "assign": {}},   # assign: fixture_id -> {"type": "colour"|"white", "colour", "kelvin", "intensity"}
        "master": 85,
        "blackout": False,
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
            "layers": [
                {"on": True, "group": "A", "fx": 1, "trig": 0, "rate": 2, "sync": 0, "spread": 90, "decay": 180, "col": 0},
                {"on": True, "group": "B", "fx": 0, "trig": 1, "rate": 1, "sync": 1, "spread": 0, "decay": 60, "col": 1},
                {"on": False, "group": "C", "fx": 4, "trig": 2, "rate": 4, "sync": 3, "spread": 0, "decay": 30, "col": 5},
            ],
        },
    }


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

    # ---- inputs -------------------------------------------------------------
    def on_beat(self, bpm=None, downbeat=False):
        """Audio analysis calls this on each detected kick, to lock the step clock to the music."""
        now = time.monotonic()
        if bpm:
            self.state["rave"]["bpm"] = float(bpm)
        if downbeat:
            self.beat_phase_t = now
            return
        # snap the clock so this kick lands exactly on a quarter note, keeping the bar position
        q = 60 / self.state["rave"]["bpm"]
        n = round((now - self.beat_phase_t) / q)
        self.beat_phase_t = now - n * q

    def hit(self, name):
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
        if s["mode"] == "rave":
            out = self._rave()
        elif s["mode"] == "mood":
            out = self._mood(now_clock)
        else:
            out = self._direct()
        m = s["master"] / 100
        return {k: tuple(int(c * m) for c in v) for k, v in out.items()}

    def _direct(self):
        a = self.state.get("direct", {}).get("assign", {})
        out = {}
        for f in self.fixtures:
            d = a.get(f["id"]) or {"type": "white", "kelvin": 3000, "intensity": 70}
            base = kelvin_rgb(d.get("kelvin", 3000)) if d.get("type") == "white" else hex_rgb(d.get("colour", "#FFFFFF"))
            lvl = d.get("intensity", 70) / 100
            out[f["id"]] = tuple(int(c * lvl) for c in base)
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
                        self.env[fid] = [lvl, hex_rgb(COLOURS[layer["col"]])]
                        self.decay[fid] = layer["decay"] / 1000
        out = {}
        dt = 1 / 40
        for fid, (lvl, rgb) in self.env.items():
            out[fid] = tuple(int(c * lvl) for c in rgb)
            # exponential fall-off: short decay = stab, long decay = smooth
            self.env[fid][0] = lvl * math.exp(-dt / max(0.02, self.decay[fid]) * 2.3)
        return out
