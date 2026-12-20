"""VACATION: make the flat look lived in while KP is away.

A new, different plan every day (seeded by the date, so a restart keeps today's plan):
- the lights come on a little after it gets dark (not at the same minute every day)
- someone leaves the room now and then: one lamp or all go off for 5-25 minutes
- some evenings the TV runs: one lamp flickers bluish-white, the others dimmed
- bedtime varies by up to about an hour; some nights a short light after bedtime (bathroom, water)
- on dark winter mornings, one lamp for a while before leaving
Only warm, ordinary light: nothing that looks like a light show from the street.
"""

import datetime
import math
import random
import time

WARM = (255, 160, 80)       # ~2700 K household light
TV = (150, 175, 255)


def _h(dt):
    return dt.hour + dt.minute / 60 + dt.second / 3600


def plan(day, lamp_ids, cfg, sunset_h):
    """Events for the evening of `day` (a date) and the next morning: list of dicts
    {lamp, a, b (decimal hours from that day's midnight, may pass 24), kind, level}."""
    rnd = random.Random(day.toordinal() * 7919 + 13)
    ev = []
    n = len(lamp_ids)
    if not n:
        return ev
    on = sunset_h + rnd.uniform(-0.15, 0.6)                       # a bit after dark, varies
    bed = float(cfg.get("bed_h", 23.5)) + rnd.uniform(-0.6, 0.9)
    # main room light: all lamps, then gaps
    main = {lid: [(on + rnd.uniform(0, 0.25) * (i > 0), bed + rnd.uniform(-0.3, 0.1))] for i, lid in enumerate(lamp_ids)}
    lively = int(cfg.get("lively", 2))                              # HOME: 1 QUIET, 2 NORMAL, 3 BUSY
    for _ in range(rnd.randint(*{1: (0, 1), 3: (3, 6)}.get(lively, (1, 3)))):   # leaving the room
        g0 = rnd.uniform(on + 0.6, bed - 0.6)
        ln = rnd.uniform(5, 25) / 60
        who = lamp_ids if rnd.random() < 0.4 else [rnd.choice(lamp_ids)]
        for lid in who:
            segs = []
            for a, b in main[lid]:
                if a < g0 < b:
                    segs += [(a, g0), (min(b, g0 + ln), b)]
                else:
                    segs.append((a, b))
            main[lid] = [(a, b) for a, b in segs if b - a > 0.02]
    for lid, segs in main.items():
        for a, b in segs:
            ev.append({"lamp": lid, "a": a, "b": b, "kind": "ROOM", "level": rnd.uniform(0.55, 0.8)})
    if cfg.get("tv", True) and rnd.random() < {1: 0.4, 3: 0.85}.get(lively, 0.6):                 # TV evening
        a = rnd.uniform(on + 0.8, max(on + 0.9, bed - 1.5))
        b = min(bed - 0.1, a + rnd.uniform(0.75, 2.0))
        tv = lamp_ids[len(lamp_ids) // 2]
        ev.append({"lamp": tv, "a": a, "b": b, "kind": "TV", "level": 0.5})
        for lid in lamp_ids:
            if lid != tv:
                ev.append({"lamp": lid, "a": a, "b": b, "kind": "DIM", "level": 0.3})
    if rnd.random() < 0.4:                                          # a short light at night
        a = rnd.uniform(bed + 0.5, 26.5)
        ev.append({"lamp": rnd.choice(lamp_ids), "a": a, "b": a + rnd.uniform(3, 10) / 60, "kind": "NIGHT", "level": 0.35})
    if cfg.get("morning", True) and day.month in (10, 11, 12, 1, 2, 3):   # dark mornings
        a = 24 + rnd.uniform(6.4, 7.3)
        ev.append({"lamp": rnd.choice(lamp_ids), "a": a, "b": a + rnd.uniform(0.3, 0.8), "kind": "MORNING", "level": 0.6})
    return ev


class Vacation:
    def __init__(self):
        self.cache = {}

    def _plan(self, day, lamp_ids, cfg, sunset_fn):
        key = (day, tuple(lamp_ids), cfg.get("bed_h"), cfg.get("tv", True), cfg.get("morning", True), cfg.get("lively", 2))
        if key not in self.cache:
            if len(self.cache) > 6:
                self.cache.clear()
            lt = time.localtime(time.mktime(day.timetuple()) + 12 * 3600)
            self.cache[key] = plan(day, lamp_ids, cfg, sunset_fn(lt))
        return self.cache[key]

    def events_now(self, lamp_ids, cfg, sunset_fn, now=None):
        """Plans of yesterday (its night/morning part) and today, with hours relative to today's midnight."""
        now = now or datetime.datetime.now()
        today = now.date()
        out = []
        for d, off in ((today - datetime.timedelta(days=1), -24), (today, 0)):
            for e in self._plan(d, lamp_ids, cfg, sunset_fn):
                out.append(dict(e, a=e["a"] + off, b=e["b"] + off))
        return out, _h(now)

    def frame(self, lamp_ids, cfg, sunset_fn):
        evs, h = self.events_now(lamp_ids, cfg, sunset_fn)
        out = {lid: (0.0, 0.0, 0.0) for lid in lamp_ids}
        for lid in lamp_ids:
            mine = [e for e in evs if e["lamp"] == lid and e["a"] <= h < e["b"]]
            if not mine:
                continue
            tv = next((e for e in mine if e["kind"] == "TV"), None)
            if tv:                                                   # TV: bluish light changing every 0.5-3 s
                k = int(time.time() * 1.3)
                r = random.Random(k * 31 + 7)
                lvl = r.uniform(0.15, 0.55)
                col = tuple(c * r.uniform(0.85, 1.0) for c in TV)
            else:
                dim = next((e for e in mine if e["kind"] == "DIM"), None)
                e = dim or mine[0]
                lvl, col = e["level"], WARM
            out[lid] = tuple(c * lvl for c in col)
        return out

    def summary(self, lamp_ids, cfg, sunset_fn):
        evs, h = self.events_now(lamp_ids, cfg, sunset_fn)
        return {"now": h, "events": [e for e in evs if e["b"] > h - 2]}


def keep_awake(on):
    """Windows: keep the PC from going to sleep while VACATION is on (the screen may still turn off)."""
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
        return True
    except Exception:
        return False
