"""SET MODE: a light choreography for one analysed night (Track-ID's strobocop.json).

The night's own structure drives the show:
- the storyline over the whole set: warm and deep at the start, colder and harder towards the peak,
  warm again at the end (palette family follows where in the set we are and how hot the music is)
- every track gets its own palette; it changes on KP's bass swap at the mix, not at a guessed start
- every 8-bar section picks a look from its label and energy:
  intro/outro -> SOFT, break -> DEEP drift, build -> rising, drop -> DROP hit + strongest DRIVE, groove -> by energy
- long grooves change look every 16 bars so nothing sits still for minutes
- KP's mixer moves become cues: bass swap -> white hit, low cut -> lights dip, level dip -> short dark,
  filter sweep -> the light closes or opens with it
- a fill in the last bar before every drop
Everything is computed once into a timeline (list of steps and cues), then played back by time.
"""

import bisect
import json
import math
import random

import effects as FXE

SOFT = ["CLOUD", "COCOON", "AURORA", "SLOW MOTION", "LAVA", "WARM BATH"]
DEEP = ["TIDE", "UNDERTOW", "MIRROR BREATH", "POLY DRIFT", "HAZE WOBBLE", "SUBMERGED", "MIST 3:5:8", "DUB ECHO", "SOFT KICK"]
MID = ["OFFBEAT", "HALF TIME", "ODD / EVEN", "CHASE", "WINGS", "KICK BUMP", "LIGHTHOUSE"]
HOT = ["POLY HITS", "RUNNER", "GALLOP", "PRESSURE", "SCATTER", "PEAK TIME"]
BUILD = ["NIGHT BUS"]
DROP = ["PEAK TIME", "PRESSURE", "POLY HITS", "KICK BUMP"]

# palette families along the night (names from effects.PALETTES)
WARM = ["TUNGSTEN", "BLOOD MOON", "SODIUM", "FIRE ESCAPE", "BUNKER", "MONO RED"]
DUSK = ["VIOLET HOUR", "MAGENTA", "SMOKE", "DEEP SEA", "TEAL / AMBER", "BLOOD MOON"]
COLD = ["NIGHT SHIFT", "RED / COLD", "LASER", "UV", "DEEP SEA", "COLD"]


def load(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if d.get("format") != "strobocop-night":
        raise ValueError("not a strobocop.json night map")
    return d


def _smooth(xs, n):
    out, acc = [], 0.0
    for i, x in enumerate(xs):
        lo, hi = max(0, i - n), min(len(xs), i + n + 1)
        out.append(sum(xs[lo:hi]) / (hi - lo))
    return out


class Choreo:
    def __init__(self, night, seed=7):
        self.n = night
        self.dur = float(night.get("duration_s", 0))
        self.tracks = sorted(night["tracks"], key=lambda t: t["start"])
        self.beats = {b["track"]: b for b in night["beats"]}
        self.secs = sorted(night["sections"], key=lambda s: s["start"])
        en = night.get("energy") or {}
        self.e_t0 = float(en.get("t0", 0))
        lv, low = en.get("level") or [0.5], en.get("low") or [0.5]
        mix = [0.5 * a + 0.5 * b for a, b in zip(lv, low)]
        self.arc = _smooth(mix, 180) if mix else [0.5]      # 6-minute mood of the night
        self.rng = random.Random(seed)
        self.steps = []                                      # (t, look, palette name, range lo, hi, label)
        self.cues = []                                       # (t, kind, length s, size)
        self._build()
        self.step_t = [s[0] for s in self.steps]
        self.cue_t = [c[0] for c in self.cues]

    # ---------- storyline ----------
    def arc_at(self, t):
        i = int(max(0, min(len(self.arc) - 1, t - self.e_t0)))
        return self.arc[i]

    def _palette_for(self, i, t):
        """Warm at the edges of the night, colder and harder where the night is hottest."""
        u = t / max(1.0, self.dur)
        heat = self.arc_at(t)
        story = math.sin(math.pi * min(1.0, max(0.0, u)))        # 0 at the start and end, 1 in the middle
        x = 0.55 * story + 0.45 * heat
        fam = WARM if x < 0.5 else DUSK if x < 0.72 else COLD
        return fam[(i * 3 + self.rng.randrange(len(fam))) % len(fam)]

    def _pick(self, pool, avoid):
        c = [p for p in pool if p not in avoid] or pool
        return self.rng.choice(c)

    def _build(self):
        # palette per track, switched on the bass swap of the mix into it (KP's real move)
        swaps = {}
        for m in self.n.get("mixes", []):
            ev = [e for e in m.get("events", []) if e["kind"].startswith("bass handover")]
            at = float(m["at"])
            if ev:
                at = min(ev, key=lambda e: abs(e["t"] - at))["t"]
            swaps[round(float(m["at"]), 1)] = at
        pal_at = []
        for i, tr in enumerate(self.tracks):
            t = swaps.get(round(float(tr["start"]), 1), float(tr["start"])) if i else 0.0
            pal_at.append((t, self._palette_for(i, float(tr["start"]))))
        pal_at.sort()

        def pal(t):
            k = bisect.bisect_right([p[0] for p in pal_at], t) - 1
            return pal_at[max(0, k)][1]

        recent = []
        prev_label = None
        for s in self.secs:
            t0, t1 = float(s["start"]), float(s["end"])
            lab, e = s["label"], float(s.get("energy", 0.5))
            heat = 0.5 * e + 0.5 * self.arc_at(t0)
            if lab in ("intro", "outro"):
                pool, rng = SOFT, (0, 55)
            elif lab == "break":
                pool, rng = (SOFT if e < 0.25 else DEEP), (0, 60)
            elif lab == "build":
                pool, rng = BUILD, (5, 85)
            elif lab == "drop":
                pool, rng = DROP, (0, 100)
            else:
                pool = DEEP if heat < 0.4 else MID if heat < 0.7 else HOT
                rng = (0, int(70 + 30 * min(1.0, heat)))
            # long sections: a new look every 16 bars (same pool), so nothing stands still
            bar = (t1 - t0) / max(1, s.get("bars", 8))
            seg = 16 * bar
            t = t0
            while t < t1 - 1e-3:
                look = self._pick(pool, recent[-3:])
                recent.append(look)
                self.steps.append((t, look, pal(t), rng[0], rng[1], lab))
                t += seg if t1 - (t + seg) > 4 * bar else t1 - t
            if lab == "drop":
                self.cues.append((t0, "DROP", 0, 0))
                if prev_label in ("break", "build"):
                    self.cues.append((max(0.0, t0 - 4 * bar), "FILL", 4 * bar, 0))
            prev_label = lab
        # palette changes inside a section (bass swap) also become steps
        for t, p in pal_at[1:]:
            k = bisect.bisect_right([s[0] for s in self.steps], t) - 1
            if k >= 0:
                s = self.steps[k]
                self.steps.append((t, s[1], p, s[3], s[4], s[5]))
        self.steps.sort(key=lambda s: s[0])
        # KP's mixer moves
        for m in self.n.get("mixes", []):
            for ev in m.get("events", []):
                k, t, ln, sz = ev["kind"], float(ev["t"]), float(ev.get("len_s", 1)), float(ev.get("size", 0))
                if k.startswith("bass handover (swap"):
                    self.cues.append((t, "HIT", 0.0, sz))
                elif k == "low cut":
                    self.cues.append((t, "DIP", ln, min(1.0, sz / 20)))
                elif k == "level dip":
                    self.cues.append((t, "GAP", min(2.0, ln), 0))
                elif k.startswith("filter sweep down"):
                    self.cues.append((t, "CLOSE", ln, min(1.0, sz / 20)))
                elif k.startswith("filter sweep up"):
                    self.cues.append((t, "OPEN", ln, min(1.0, sz / 20)))
        self.cues.sort(key=lambda c: c[0])

    # ---------- playback ----------
    def step_at(self, t):
        k = bisect.bisect_right(self.step_t, t) - 1
        return self.steps[max(0, k)] if self.steps else None

    def track_at(self, t):
        k = bisect.bisect_right([x["start"] for x in self.tracks], t) - 1
        return self.tracks[max(0, k)]

    def beat_at(self, t):
        """(beat number in the track's bar grid, bpm, time of the last beat). Beat 0 = a downbeat."""
        tr = self.track_at(t)
        bg = self.beats.get(tr["n"]) or {}
        bs = bg.get("beats") or []
        if len(bs) < 2:
            return t * 2.0, 120.0, None
        d0 = int(bg.get("downbeat_first_index", 0))
        k = bisect.bisect_right(bs, t) - 1
        if k < 0:
            per = bs[1] - bs[0]
            return (t - bs[0]) / per - d0, 60 / per, None
        if k >= len(bs) - 1:
            per = bs[-1] - bs[-2]
            return (len(bs) - 1) + (t - bs[-1]) / per - d0, 60 / per, bs[-1]
        per = bs[k + 1] - bs[k]
        return k + (t - bs[k]) / per - d0, 60 / per, bs[k]

    def level_at(self, t):
        """Master shape from KP's mixer moves: 1 = untouched, lower while a cue dims the light."""
        g = 1.0
        k = bisect.bisect_right(self.cue_t, t)
        for c in self.cues[max(0, k - 12):k]:
            ct, kind, ln, sz = c
            u = (t - ct) / ln if ln > 0 else 9
            if kind == "DIP" and u < 1:
                g *= 1 - 0.6 * sz * math.sin(math.pi * u)       # soft dip and back
            elif kind == "GAP" and u < 1:
                g *= 0.0 if u < 0.8 else (u - 0.8) / 0.2
            elif kind == "CLOSE" and u < 1.2:
                g *= 1 - 0.5 * sz * min(1.0, u)                  # closes with the filter, then lets go
            elif kind == "OPEN" and u < 1:
                g *= 1 - 0.5 * sz * (1 - u)                      # opens up with the filter
        return max(0.0, min(1.0, g))

    def hits_between(self, t0, t1):
        """Cues that fire in (t0, t1]: names of executors to trigger."""
        a = bisect.bisect_right(self.cue_t, t0)
        b = bisect.bisect_right(self.cue_t, t1)
        return [c for c in self.cues[a:b]]

    def summary(self):
        lab_col = {"intro": "#6B5CFF", "groove": "#2A3540", "break": "#7A5CFF", "build": "#FFB000", "drop": "#FF2E88", "outro": "#6B5CFF"}
        return {"duration": self.dur, "recording": self.n.get("recording"),
                "tracks": [{"n": t["n"], "start": t["start"], "name": f'{t.get("artist", "")} - {t.get("title", "")}'.strip(" -")}
                           for t in self.tracks],
                "sections": [{"start": s["start"], "end": s["end"], "label": s["label"], "c": lab_col.get(s["label"], "#2A3540"),
                              "e": s.get("energy", 0.5)} for s in self.secs],
                "cues": [{"t": c[0], "k": c[1]} for c in self.cues if c[1] in ("HIT", "DROP", "GAP")],
                "steps": len(self.steps)}
