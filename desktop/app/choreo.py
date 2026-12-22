"""SET MODE: a light choreography for one analysed night (Track-ID's strobocop.json).

The night's own structure drives the show:
- the storyline over the whole set: warm and deep at the start, colder and harder towards the peak,
  warm again at the end (palette family follows where in the set we are and how hot the music is)
- every track gets its own palette; it changes on the owner's bass swap at the mix, not at a guessed start
- every 8-bar section picks a look from its label and energy:
  intro/outro -> SOFT, break -> DEEP drift, build -> rising, drop -> DROP hit + strongest DRIVE, groove -> by energy
- long grooves change look every 16 bars so nothing sits still for minutes
- the owner's mixer moves become cues: bass swap -> white hit, low cut -> lights dip, level dip -> short dark,
  filter sweep -> the light closes or opens with it
- a fill in the last bar before every drop
Everything is computed once into a timeline (list of steps and cues), then played back by time.
"""

import bisect
import json
import math
import random


SOFT = ["CLOUD", "COCOON", "AURORA", "SLOW MOTION", "LAVA", "CANDLELIGHT"]
DEEP = ["TIDE", "UNDERTOW", "HALO", "POLY DRIFT", "HAZE WOBBLE", "SUBMERGED", "MIST 3:5:8", "DUB ECHO", "SOFT KICK"]
MID = ["OFFBEAT", "HALF TIME", "ODD / EVEN", "SPIN", "WINGS", "KICK BUMP", "LIGHTHOUSE"]
HOT = ["POLY HITS", "RUNNER", "GALLOP", "PRESSURE", "SCATTER", "PEAK TIME"]
BUILD = ["NIGHT BUS"]
DROP = ["PEAK TIME", "PRESSURE", "POLY HITS", "KICK BUMP"]

# Five storylines. Each is a colour journey through five acts of the night (open, rise, peak, release, close),
# its own look taste, what a break turns into (a soft cloud), and how often the peak gets a white strobe.
STORIES = {
    "NIGHT DRIVE": {
        "note": "A drive through the city at night: sodium streetlights, blue tunnels, red tail lights at full speed, and a pink dawn on the empty road home.",
        "acts": {"open": ["STREETLIGHT", "SODIUM"], "rise": ["TUNNEL", "STREETLIGHT", "NIGHT SHIFT"],
                 "peak": ["TAIL LIGHTS", "RED / COLD", "LASER"], "release": ["TUNNEL", "DEEP SEA"], "close": ["DAWN ROAD"]},
        "cloud": ["TUNNEL", "DEEP SEA"], "cloud_looks": ["SLOW MOTION", "AURORA", "CLOUD"],
        "mid": ["SPIN", "RUNNER", "OFFBEAT", "WINGS", "HALF TIME"], "hot": ["RUNNER", "SPIN", "SCATTER", "PEAK TIME"],
        "deep": ["TIDE", "NIGHT BUS", "UNDERTOW", "HALO"], "strobes": 5},
    "EMBERS": {
        "note": "From one candle to a wildfire and back to ash: warm and close at the start, blazing red and white heat at the top, grey-blue ash with a last glow at the end.",
        "acts": {"open": ["CANDLE", "TUNGSTEN"], "rise": ["FIRE ESCAPE", "SODIUM", "BLAZE"],
                 "peak": ["BLAZE", "WHITE HEAT", "BUNKER"], "release": ["BLOOD MOON", "CANDLE"], "close": ["ASH"]},
        "cloud": ["CANDLE", "BLOOD MOON"], "cloud_looks": ["LAVA", "CLOUD", "CANDLELIGHT"],
        "mid": ["KICK BUMP", "EMBERS", "HALF TIME", "ODD / EVEN"], "hot": ["PRESSURE", "KICK BUMP", "POLY HITS", "PEAK TIME"],
        "deep": ["EMBERS", "SOFT KICK", "DUB ECHO", "TIDE"], "strobes": 6},
    "DEEP SEA": {
        "note": "A dive: turquoise shallows, the blue gets darker and heavier, at the deepest point strange creatures glow green and violet, then slowly back up to the light.",
        "acts": {"open": ["SHALLOWS"], "rise": ["DEEP SEA", "SHALLOWS", "ABYSS"],
                 "peak": ["BIOLUME", "ABYSS", "UV"], "release": ["ABYSS", "DEEP SEA"], "close": ["SURFACING"]},
        "cloud": ["ABYSS", "DEEP SEA"], "cloud_looks": ["SLOW MOTION", "CLOUD", "COCOON"],
        "mid": ["ODD / EVEN", "HALF TIME", "WINGS", "LIGHTHOUSE"], "hot": ["SCATTER", "POLY HITS", "GALLOP", "RUNNER"],
        "deep": ["TIDE", "UNDERTOW", "POLY DRIFT", "SUBMERGED", "MIST 3:5:8"], "strobes": 4},
    "CATHEDRAL": {
        "note": "A ritual: candles and gold, then blood red and violet incense, and at the highest moments the room is struck white like a revelation. Ends in quiet candlelight.",
        "acts": {"open": ["VIGIL", "CANDLE"], "rise": ["SACRAMENT", "INCENSE", "VIGIL"],
                 "peak": ["REVELATION", "SACRAMENT", "MONO RED"], "release": ["INCENSE", "BLOOD MOON"], "close": ["VIGIL"]},
        "cloud": ["INCENSE", "VIGIL"], "cloud_looks": ["COCOON", "CANDLELIGHT", "SLOW MOTION"],
        "mid": ["LIGHTHOUSE", "WINGS", "HALO", "HALF TIME"], "hot": ["PRESSURE", "PEAK TIME", "WINGS", "GALLOP"],
        "deep": ["HALO", "LIGHTHOUSE", "SOFT KICK", "SUBMERGED"], "strobes": 4},
    "POLAR NIGHT": {
        "note": "Arctic night: still ice blue, the aurora starts to move in green, at the peak it bursts into magenta and violet storms, and the night ends in a soft rose first light.",
        "acts": {"open": ["POLAR NIGHT", "ICE"], "rise": ["AURORA", "POLAR NIGHT", "COLD"],
                 "peak": ["MAGNETIC", "AURORA", "UV"], "release": ["POLAR NIGHT", "AURORA"], "close": ["FIRST LIGHT"]},
        "cloud": ["POLAR NIGHT", "AURORA"], "cloud_looks": ["AURORA", "SLOW MOTION", "CLOUD"],
        "mid": ["ODD / EVEN", "WINGS", "OFFBEAT", "SPIN"], "hot": ["SCATTER", "POLY HITS", "RUNNER", "PEAK TIME"],
        "deep": ["MIST 3:5:8", "POLY DRIFT", "HAZE WOBBLE", "TIDE"], "strobes": 5},
    "DEEP SPACE": {
        "note": "Drifting through space around you: dust and violet nebulae, a planet light orbiting the room, pulsars sweeping past at the peak and the gravity of the bass pressing from front to back; ends with the earth rising.",
        "acts": {"open": ["COSMIC DUST", "NEBULA"], "rise": ["NEBULA", "PULSAR", "ABYSS"],
                 "peak": ["EVENT HORIZON", "PULSAR", "RED SHIFT", "UV"], "release": ["NEBULA", "COSMIC DUST"], "close": ["EARTHRISE"]},
        "cloud": ["NEBULA", "COSMIC DUST"], "cloud_looks": ["SLOW MOTION", "CLOUD", "COCOON"],
        "mid": ["ORBIT", "SPIN", "HALO", "LIGHTHOUSE"], "hot": ["SURROUND", "VORTEX", "PING PONG", "PRESSURE"],
        "deep": ["TIDE", "UNDERTOW", "SUBMERGED", "MIST 3:5:8"], "strobes": 3},
}
STORY_NAMES = list(STORIES)

def load(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if d.get("format") != "strobocop-night":
        raise ValueError("not a strobocop.json night map")
    return d


def _smooth(xs, n):
    out = []
    for i, x in enumerate(xs):
        lo, hi = max(0, i - n), min(len(xs), i + n + 1)
        out.append(sum(xs[lo:hi]) / (hi - lo))
    return out


class Choreo:
    def __init__(self, night, story="NIGHT DRIVE", seed=7):
        self.n = night
        self.story_name = story if story in STORIES else STORY_NAMES[0]
        self.story = STORIES[self.story_name]
        self.dur = float(night.get("duration_s", 0))
        self.tracks = sorted(night["tracks"], key=lambda t: t["start"])
        self.beats = {b["track"]: b for b in night["beats"]}
        self.secs = sorted(night["sections"], key=lambda s: s["start"])
        en = night.get("energy") or {}
        self.e_t0 = float(en.get("t0", 0))
        lv, low = en.get("level") or [0.5], en.get("low") or [0.5]
        mix = [0.5 * a + 0.5 * b for a, b in zip(lv, low)]
        self.arc = _smooth(mix, 180) if mix else [0.5]      # 6-minute mood of the night
        self.rng = random.Random(seed + STORY_NAMES.index(self.story_name))
        self.steps = []                                      # (t, look, palette name, range lo, hi, label)
        self.cues = []                                       # (t, kind, length s, size)
        self.acts = []
        self._build()
        self.step_t = [s[0] for s in self.steps]
        self.cue_t = [c[0] for c in self.cues]

    # ---------- storyline ----------
    def arc_at(self, t):
        i = int(max(0, min(len(self.arc) - 1, t - self.e_t0)))
        return self.arc[i]

    def _acts(self):
        """Which act of the story each track belongs to: open, rise, peak, release, close."""
        heats = [self.arc_at((t["start"] + t["end"]) / 2) for t in self.tracks]
        srt = sorted(heats)
        q75 = srt[int(0.72 * (len(srt) - 1))] if srt else 1
        q50 = srt[len(srt) // 2] if srt else 0
        top_t = max(range(len(self.arc)), key=lambda i: self.arc[i]) + self.e_t0 if self.arc else self.dur / 2
        acts = []
        for tr, h in zip(self.tracks, heats):
            u = tr["start"] / max(1.0, self.dur)
            if u < 0.1:
                a = "open"
            elif u > 0.88:
                a = "close"
            elif h >= q75:
                a = "peak"
            elif tr["start"] > top_t and h < q50:
                a = "release"
            else:
                a = "rise"
            acts.append(a)
        return acts

    def _pick(self, pool, avoid):
        c = [p for p in pool if p not in avoid] or pool
        return self.rng.choice(c)

    def _build(self):
        S = self.story
        # each track: a palette from its act; it changes on the owner's bass swap in the mix into it
        swaps = {}
        for m in self.n.get("mixes", []):
            ev = [e for e in m.get("events", []) if e["kind"].startswith("bass handover")]
            at = float(m["at"])
            if ev:
                at = min(ev, key=lambda e: abs(e["t"] - at))["t"]
            swaps[round(float(m["at"]), 1)] = at
        self.acts = self._acts()
        pal_at, used = [], {}
        for i, (tr, act) in enumerate(zip(self.tracks, self.acts)):
            t = swaps.get(round(float(tr["start"]), 1), float(tr["start"])) if i else 0.0
            fam = S["acts"][act]
            k = used.get(act, 0)
            used[act] = k + 1
            pal_at.append((t, fam[k % len(fam)], act))
        pal_at.sort()
        pal_times = [p[0] for p in pal_at]

        def pal(t):
            k = bisect.bisect_right(pal_times, t) - 1
            return pal_at[max(0, k)]

        # peak moments: the strongest drops of the night (spaced out) get a white strobe and a rolling fill
        drops = [s for s in self.secs if s["label"] == "drop"]
        drops.sort(key=lambda s: -(float(s.get("energy", 0)) + self.arc_at(float(s["start"]))))
        peaks = []
        for s in drops:
            if len(peaks) >= S.get("strobes", 4):
                break
            if all(abs(float(s["start"]) - float(p["start"])) > 420 for p in peaks):
                peaks.append(s)
        peak_t = {round(float(p["start"]), 2) for p in peaks}

        recent, prev_label, cloud_i = [], None, 0
        for s in self.secs:
            t0, t1 = float(s["start"]), float(s["end"])
            lab, e = s["label"], float(s.get("energy", 0.5))
            heat = 0.5 * e + 0.5 * self.arc_at(t0)
            _, tp, act = pal(t0)
            cloud = None
            if lab in ("intro", "outro") or act in ("open", "close") and lab == "break":
                pool, rng = SOFT, (0, 55)
            elif lab == "break":
                # a soft cloud: slow drifting light in the story's cloud colours
                pool, rng = S["cloud_looks"], (0, 50)
                cloud = S["cloud"][cloud_i % len(S["cloud"])]
                cloud_i += 1
            elif lab == "build":
                pool, rng = BUILD, (5, 85)
            elif lab == "drop":
                pool, rng = (S["hot"] if act == "peak" else DROP), (0, 100)
            else:
                if act == "open":
                    pool = S["deep"] if heat < 0.55 else S["mid"]
                elif act == "close":
                    pool = SOFT if heat < 0.4 else S["deep"]
                elif act == "peak":
                    pool = S["hot"] if heat >= 0.5 else S["mid"]
                else:
                    pool = S["deep"] if heat < 0.4 else S["mid"] if heat < 0.72 else S["hot"]
                rng = (0, int(60 + 40 * min(1.0, heat)))
            bar = (t1 - t0) / max(1, s.get("bars", 8))
            seg = 16 * bar                                     # a new look every 16 bars in long sections
            t = t0
            while t < t1 - 1e-3:
                look = self._pick(pool, recent[-3:])
                recent.append(look)
                self.steps.append((t, look, cloud or pal(t)[1], rng[0], rng[1], lab))
                t += seg if t1 - (t + seg) > 4 * bar else t1 - t
            if lab == "drop":
                big = round(t0, 2) in peak_t
                self.cues.append((t0, "DROP", 0, 0))
                if prev_label in ("break", "build") or big:
                    self.cues.append((max(0.0, t0 - 4 * bar), "FILL", 4 * bar, 1 if big else 0))
                if big:
                    self.cues.append((t0, "STROBE", 2 * bar, 1))        # two bars of white strobe on the peak
            prev_label = lab
        # palette changes on bass swaps inside a section also become steps (clouds keep their colour)
        for t, p, _ in pal_at[1:]:
            k = bisect.bisect_right([s[0] for s in self.steps], t) - 1
            if k >= 0:
                s = self.steps[k]
                if s[5] != "break":
                    self.steps.append((t, s[1], p, s[3], s[4], s[5]))
        self.steps.sort(key=lambda s: s[0])
        # the owner's mixer moves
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
        """Master shape from the owner's mixer moves: 1 = untouched, lower while a cue dims the light."""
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
        return {"duration": self.dur, "recording": self.n.get("recording"), "story": self.story_name,
                "stories": [{"name": k, "note": __import__("directors").DIRECTORS.get(k, {}).get("idea", "") + " " + v["note"], "pals": list(dict.fromkeys([p for k2 in ("open", "rise", "peak", "release", "close") for p in v["acts"].get(k2, [])]
                                                     + list(v.get("cloud", []))))} for k, v in STORIES.items()],
                "acts": [{"start": t["start"], "act": a} for t, a in zip(self.tracks, self.acts)],
                "tracks": [{"n": t["n"], "start": t["start"], "name": f'{t.get("artist", "")} - {t.get("title", "")}'.strip(" -")}
                           for t in self.tracks],
                "sections": [{"start": s["start"], "end": s["end"], "label": s["label"], "c": lab_col.get(s["label"], "#2A3540"),
                              "e": s.get("energy", 0.5)} for s in self.secs],
                "cues": [{"t": c[0], "k": c[1]} for c in self.cues if c[1] in ("HIT", "DROP", "GAP", "STROBE")],
                "pal_strip": [{"t": a[0], "e": (self.steps[i + 1][0] if i + 1 < len(self.steps) else self.dur), "p": a[2]}
                              for i, a in enumerate(self.steps)],
                "steps": len(self.steps)}
