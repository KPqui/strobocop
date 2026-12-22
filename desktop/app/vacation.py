"""VACATION: make the flat look lived in.

A new, different plan every day (seeded by the date, so a restart keeps today's plan). One person moves through
the rooms; the lamps follow them:
- five kinds of evening take turns (STYLES): cooking, film, home late, out for a while, quiet
- the lights come on a little after sunset, or later on a HOME LATE day
- the main room uses some of its lamps, and every now and then one is switched on or off
- dinner in the kitchen, short trips to the kitchen or corridor; the main room is dark sometimes meanwhile
- TV on some evenings, from 20:15 or 22:00: one lamp of the main room changes like a film, one may stay dimmed, the rest is off
- bedtime varies; some nights a short light; on dark winter mornings kitchen, then corridor
Only warm, ordinary light, and no lamp switches twice within 2 minutes: never a light show from the street.
"""

import datetime
import random
import time

WARM = (255, 160, 80)       # ~2700 K household light
TV_SHOTS = ((150, 175, 255), (150, 175, 255), (120, 150, 255), (190, 205, 255), (255, 190, 130), (255, 120, 80), (140, 220, 170))
STYLES = ("COOK", "FILM", "LATE", "OUT", "QUIET")
MIN_H = 2 / 60              # shortest light or gap


def _h(dt):
    return dt.hour + dt.minute / 60 + dt.second / 3600


def style(day):
    """The kind of evening: every run of five days has each kind once, in a shuffled order."""
    block, i = divmod(day.toordinal(), len(STYLES))
    order = list(STYLES)
    random.Random(block * 104729 + 5).shuffle(order)
    return order[i]


def rooms_of(fixtures):
    """(main room, kitchen, corridor, all other rooms) as lists of lamp ids; the main room is never empty."""
    by = {}
    for f in fixtures:
        by.setdefault(str(f.get("room") or "music").lower(), []).append(f["id"])
    pick = lambda *words: next((r for r in by if any(w in r for w in words)), None)
    kit, cor = pick("kitchen", "k\u00fcche", "kueche"), pick("corridor", "hall", "flur")
    rest = [r for r in by if r not in (kit, cor)]
    main = "music" if "music" in rest else max(rest or by, key=lambda r: len(by[r]))
    return (by[main], by[kit] if kit and kit != main else [], by[cor] if cor and cor != main else [],
            [i for r in rest if r != main for i in by[r]])


def tv_lamp(fixtures, main):
    """The lamp that plays TV: "window left" (or "mixing") of the main room, else one in its middle."""
    name = lambda f: str(f.get("name") or f["id"]).lower()
    return next((f["id"] for f in fixtures if f["id"] in main and ("window left" in name(f) or "mixing" in name(f))), main[len(main) // 2])


class _Lamps:
    """One timeline per lamp. put() replaces whatever was planned in that stretch (kind None = off)."""
    def __init__(self, ids):
        self.t = {i: [] for i in ids}

    def put(self, ids, a, b, kind=None, level=0.0):
        for lid in ids:
            out = []
            for e in self.t[lid]:
                if e["b"] <= a or e["a"] >= b:
                    out.append(e)
                    continue
                if e["a"] < a:
                    out.append(dict(e, b=a))
                if e["b"] > b:
                    out.append(dict(e, a=b))
            if kind and b > a:
                out.append({"lamp": lid, "a": a, "b": b, "kind": kind, "level": level})
            self.t[lid] = sorted(out, key=lambda e: e["a"])

    def events(self):
        """Everything planned, without lights or gaps too short to look like a person."""
        res = []
        for evs in self.t.values():
            keep = []
            for e in evs:
                if keep and e["a"] - keep[-1]["b"] < MIN_H:
                    keep[-1]["b"] = e["a"]
                if e["b"] - e["a"] >= MIN_H:
                    keep.append(dict(e))
                elif keep and keep[-1]["b"] == e["a"]:
                    keep[-1]["b"] = e["b"]
            res += keep
        return res


def plan(day, fixtures, cfg, sunset_h):
    """Events for the evening of `day` (a date) and the next morning: list of dicts
    {lamp, a, b (decimal hours from that day's midnight, may pass 24), kind, level}."""
    if not fixtures:
        return []
    rnd = random.Random(day.toordinal() * 7919 + 13)
    u = rnd.uniform
    main, kit, cor, other = rooms_of(fixtures)
    lamps = _Lamps([f["id"] for f in fixtures])
    kind_of_day = style(day)
    lively = max(1, min(3, int(cfg.get("lively", 2))))                  # HOME: 1 QUIET, 2 NORMAL, 3 BUSY
    bed = float(cfg.get("bed_h", 23.5)) + u(-0.6, 0.7)
    on = sunset_h + u(0.1, 0.7)                                         # a bit after sunset, varies
    if kind_of_day == "LATE":
        on = max(on, min(bed - 3, u(17.6, 19.3)))
    on = min(on, bed - 0.75)                                            # midsummer: a short evening is left
    glow = {i: u(0.5, 0.8) for i in lamps.t}                            # each lamp's own level this evening

    # main room: some of its lamps, one switched on or off now and then, fewer and dimmer towards bedtime
    most = max(1, len(main) - (1 if len(main) > 2 else 0))
    lit = set(rnd.sample(main, min(most, max(1, round(len(main) * u(0.4, 0.8))))))
    lo, hi = {1: (60, 100), 2: (30, 65), 3: (18, 40)}[lively]
    t = on
    while t < bed:
        late = t > bed - 1.3
        end = min(bed, t + u(lo, hi) / 60)
        if bed - end < 0.2:
            end = bed
        for i in lit:
            lamps.put([i], t, end, "ROOM", glow[i] * (0.65 if late else 1))
        off = [i for i in main if i not in lit]
        if off and (len(lit) < 2 or (len(lit) < most and not late and rnd.random() < 0.55)):
            lit.add(rnd.choice(off))
            if len(lit) > most or (len(lit) == 2 and rnd.random() < 0.5):
                lit.discard(rnd.choice([i for i in main if i in lit]))
        elif len(lit) > 1:
            lit.discard(rnd.choice([i for i in main if i in lit]))
        t = end

    busy = []                                                           # stretches already taken by something

    def find(a, b, ln, gap=0.12):
        """A free start for something ln hours long between a and b, or None if it doesn't fit."""
        for _ in range(30):
            if b - ln <= a:
                return None
            s = u(a, b - ln)
            if all(s + ln + gap <= x or s >= y + gap for x, y in busy):
                busy.append((s, s + ln))
                return s
        return None

    if cfg.get("tv", True) and kind_of_day != "OUT" and (kind_of_day == "FILM" or rnd.random() < {1: 0.15, 2: 0.3, 3: 0.45}[lively]):
        tv = tv_lamp(fixtures, main)                                    # films start at 20:15 or 22:00
        ln = u(1.3, 1.7)
        for s in sorted((20.25, 22.0), key=lambda _: rnd.random()):
            s += u(-0.03, 0.08)
            if s > on + 0.2 and s + ln < bed - 0.1:
                busy.append((s, s + ln))
                lamps.put(lamps.t, s, s + ln)
                lamps.put([tv], s, s + ln, "TV", 0.35)
                rest = [i for i in main if i != tv]
                if rest and rnd.random() < 0.6:                         # often one lamp stays dimmed
                    lamps.put([rnd.choice(rest)], s, s + ln, "DIM", 0.25)
                break
    if kind_of_day == "OUT":                                            # gone for a while: only the corridor on leaving / coming back
        ln = u(0.8, 1.6)
        s = find(max(on + 0.7, 17.5), min(bed - 1.2, 22.3), ln)
        if s is not None:
            lamps.put(lamps.t, s, s + ln)
            lamps.put(cor, s - 0.05, s + 0.04, "ROOM", 0.6)
            lamps.put(cor, s + ln - 0.05, s + ln + 0.05, "ROOM", 0.6)
    ln = u(0.8, 1.2) if kind_of_day == "COOK" else u(0.35, 0.75)        # dinner
    s = find(max(on + 0.15, 17.8), min(bed - 1, 20.8), ln)
    if s is not None:
        lamps.put(kit or other, s, s + ln, "ROOM", 0.75)
        if rnd.random() < 0.6:                                          # everyone is in the kitchen
            lamps.put(main, s + 0.03, s + ln)
        if kit and rnd.random() < 0.45:                                 # one kitchen lamp forgotten for a while
            lamps.put([rnd.choice(kit)], s + ln, min(bed, s + ln + u(0.4, 1.1)), "DIM", 0.35)
    for _ in range(rnd.randint(*{1: (1, 2), 2: (4, 6), 3: (7, 10)}[lively])):    # short trips out of the room
        ln = u(4, 13) / 60
        s = find(on + 0.3, bed - 0.3, ln)
        if s is None:
            continue
        to = rnd.choice([r for r in (kit, cor, other) if r] or [[]])
        lamps.put(to, s, s + ln, "ROOM", 0.65)
        if not to or rnd.random() < 0.4:                                # the light in the room goes off meanwhile
            lamps.put(main, s + 0.02 * bool(to), s + ln)
    if cor and kind_of_day in ("LATE", "OUT"):                          # coming home
        lamps.put(cor, on - 0.05, on + u(0.04, 0.1), "ROOM", 0.65)

    # bedtime: the room goes dark, corridor for a moment, then one small light (reading) on some nights
    if cor:
        lamps.put(cor, bed - 0.03, bed + u(0.06, 0.14), "ROOM", 0.5)
    if rnd.random() < (0.75 if other else 0.5):                         # other rooms = mostly the bedroom: reading in bed
        lamps.put([rnd.choice(other or main)], bed + 0.03, bed + u(0.2, 0.6), "DIM", 0.25)
    if rnd.random() < 0.4:                                              # a short light at night
        a = u(bed + 1, 28)
        lamps.put([rnd.choice(cor or kit or main)], a, a + u(3, 9) / 60, "NIGHT", 0.35)
    if cfg.get("morning", True) and day.month in (10, 11, 12, 1, 2, 3):     # dark mornings
        a = 24 + u(6.4, 7.3)
        b = a + u(0.35, 0.8)
        lamps.put(rnd.sample(kit or main, 1), a, b, "MORNING", 0.6)
        lamps.put(cor, b - 0.08, b + 0.04, "MORNING", 0.5)
    return lamps.events()


def tv_light(t):
    """TV glow at time t (s): a new picture every 1-6 s, mostly bluish, sometimes warm, green or bright; each change
    softened over 0.6 s, so it is never a hard flash."""
    def shot(n):
        r = random.Random(n * 31 + 7)
        c = r.choice(TV_SHOTS)
        return r.uniform(0.12, 0.55), c
    block, x = divmod(t, 20)                                            # cuts at uneven times, the same for everyone who asks
    w = [random.Random(int(block) * 7 + i).random() + 0.05 for i in range(6)]
    cuts = [i * 1.2 + sum(w[:i]) / sum(w) * 12.8 for i in range(6)]     # every picture stays at least 1.2 s
    k = max(i for i, c in enumerate(cuts) if c <= x)
    n, p = int(block) * 6 + k, min(1.0, (x - cuts[k]) / 0.6)
    (a, ca), (b, cb) = shot(n - 1), shot(n)
    return tuple(u * a * (1 - p) + v * b * p for u, v in zip(ca, cb))


class Vacation:
    def __init__(self):
        self.cache = {}

    def _plan(self, day, fixtures, cfg, sunset_fn):
        key = (day, tuple((f["id"], f.get("room")) for f in fixtures), cfg.get("bed_h"), cfg.get("tv", True),
               cfg.get("morning", True), cfg.get("lively", 2))
        if key not in self.cache:
            if len(self.cache) > 6:
                self.cache.clear()
            lt = time.localtime(time.mktime(day.timetuple()) + 12 * 3600)
            self.cache[key] = plan(day, fixtures, cfg, sunset_fn(lt))
        return self.cache[key]

    def events_now(self, fixtures, cfg, sunset_fn, now=None):
        """Plans of yesterday (its night/morning part) and today, with hours relative to today's midnight."""
        now = now or datetime.datetime.now()
        today = now.date()
        out = []
        for d, off in ((today - datetime.timedelta(days=1), -24), (today, 0)):
            for e in self._plan(d, fixtures, cfg, sunset_fn):
                out.append(dict(e, a=e["a"] + off, b=e["b"] + off))
        return out, _h(now)

    def frame(self, fixtures, cfg, sunset_fn, now=None):
        evs, h = self.events_now(fixtures, cfg, sunset_fn, now)
        out = {f["id"]: (0.0, 0.0, 0.0) for f in fixtures}
        for e in evs:
            if e["a"] <= h < e["b"]:
                out[e["lamp"]] = tv_light(time.time()) if e["kind"] == "TV" else tuple(c * e["level"] for c in WARM)
        return out

    def evening(self, day, fixtures, cfg, sunset_fn):
        """(first light, last light of the evening) of that day in decimal hours, for the page and the preview."""
        ev = [e for e in self._plan(day, fixtures, cfg, sunset_fn) if e["kind"] not in ("NIGHT", "MORNING")]
        return (min(e["a"] for e in ev), max(e["b"] for e in ev)) if ev else (18.0, 23.0)

    def summary(self, fixtures, cfg, sunset_fn):
        evs, h = self.events_now(fixtures, cfg, sunset_fn)
        a, b = self.evening(datetime.date.today(), fixtures, cfg, sunset_fn)
        return {"now": h, "events": [e for e in evs if e["b"] > h - 2], "first": a, "last": b}


def keep_awake(on):
    """Windows: keep the PC from going to sleep while VACATION is on (the screen may still turn off)."""
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
        return True
    except Exception:
        return False
