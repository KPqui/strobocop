"""ALBUM SHOW, part 2: the light of a whole album, written track by track, timed by what this PC measured (album.py).

lightshow.json in the album folder says, per track: "match" (words of the title), "colours" (dark to bright), "to" (the
colours it has turned into by the end of the track), "quiet" and "loud" (a movement each), "floor" and "ceil" (0..1),
"period" (seconds), "spark" (new sounds flicker), "pulse" (breathes with the beat), "keeper" ({"colour", "level"}: the front
lamp holds this one steady), "swell" (0..1: how far the lit part of the room grows and shrinks with the music's
crescendos), "contrast" (1 = light follows the loudness evenly, more = quiet parts go darker), "coda" ({"colours", "seconds"}: near the track's end the light slowly winds inward
in a spiral of those colours, down to the front lamp), "segue" (seconds this track melts in over the one before, 4). No strobes and no white hits: this is for sitting and listening. Without the file: slow embers
in red."""

import bisect
import math
import re

import directors as DIR
import ears
import effects as FXE
import setshow

PLAIN = {"colours": ["#240000", "#901000", "#ff5a10"], "quiet": "ember", "loud": "tide", "floor": 0.02, "ceil": 0.7,
         "period": 12, "spark": 0.2, "pulse": 0.2}


def noise(x, seed):
    """Smooth random 0..1: a new value every 1.0 of x, melting into the next."""
    k = math.floor(x)
    u = x - k
    a, b = FXE._hash(int(k), seed), FXE._hash(int(k) + 1, seed)
    return a + (b - a) * u * u * (3 - 2 * u)


def clamp(x):
    return max(0.0, min(1.0, x))


# Every movement: (level 0..1, colour position 0..1) for one lamp. c = dict(t, b, u (how far into the track), per, i
# (place in the circle 0..n-1), n, p (0..1 round the circle), ang (degrees, 0 = front), beat (True: b is a real beat))
def ember(c):
    return 0.25 + 0.75 * noise(c["t"] / 1.6 + c["i"] * 7.3, c["i"]) ** 1.5, noise(c["t"] / 5 + c["i"] * 3.1, c["i"] + 40)


def flames(c):
    v = noise(c["t"] * 2.2 + c["i"] * 3.1, c["i"]) * (0.4 + 0.6 * noise(c["t"] * 0.6 + c["i"], c["i"] + 9))
    return 0.12 + 0.88 * v, v


def tide(c):
    w = 0.5 + 0.5 * math.sin(2 * math.pi * (c["t"] / c["per"] - c["p"]))
    return 0.12 + 0.88 * w, 0.15 + 0.75 * w


def orbit(c):
    head = (c["t"] / c["per"]) % 1
    d = abs(c["p"] - head)
    d = min(d, 1 - d) * c["n"]
    return max(0.1, 1 - d / 1.8) ** 1.4, 0.35 + 0.65 * max(0.0, 1 - d / 2)


def heartbeat(c):
    ph = (c["b"] / 2) % 1 if c["beat"] else (c["t"] / 1.5) % 1
    v = math.exp(-ph * 11) + (0.6 * math.exp(-(ph - 0.2) * 13) if ph >= 0.2 else 0.0)
    return 0.06 + 0.94 * min(1.0, v) * (1 - 0.35 * abs(c["ang"]) / 180), 0.25 + 0.5 * min(1.0, v)


def answer(c):
    side = math.sin(math.radians(c["ang"]))
    left = 0.5 + 0.5 * math.cos(2 * math.pi * c["t"] / c["per"])
    v = left if side < -0.1 else 1 - left if side > 0.1 else 0.45
    return 0.1 + 0.9 * v, 0.25 if side < -0.1 else 0.85 if side > 0.1 else 0.55


def bloom(c):
    d = abs(c["ang"]) / 180
    swell = 0.5 + 0.5 * math.sin(2 * math.pi * c["t"] / c["per"])
    return clamp(1.3 * swell - 0.8 * d + 0.2), clamp(1 - d * 0.8)


def beacon(c):
    ph = (c["t"] / c["per"]) % 1
    d = abs(c["ang"]) / 180
    v = max(math.exp(-((d - (ph * 1.6 - 0.3)) * 3.5) ** 2), 0.08)
    return v, 0.3 + 0.6 * v


def steps(c):
    k = int(math.floor(c["b"] if c["beat"] else c["t"] / 1.2)) % c["n"]
    fr = (c["b"] if c["beat"] else c["t"] / 1.2) % 1
    v = math.exp(-fr * 2.2) if c["i"] == k else math.exp(-(fr + 1) * 2.2) if c["i"] == (k - 1) % c["n"] else 0.0
    return 0.1 + 0.9 * v, 0.2 + 0.7 * c["p"]


def collapse(c):
    """The lamps leave one by one as the track runs out; the one in front stays longest."""
    rank = c["far"]
    alive = clamp(1 + (c["n"] - 1) * (1 - c["u"]) - rank)
    return alive * (0.65 + 0.35 * noise(c["t"] / 2 + c["i"] * 5, c["i"])), 0.6 * (1 - c["u"])


def rise(c):
    """Out of the dark one lamp after the other catches, front first."""
    alive = clamp((c["n"] + 0.5) * min(1.0, c["u"] * 1.25) - c["far"])
    return alive * (0.75 + 0.25 * noise(c["t"] * 1.4 + c["i"], c["i"])), clamp(c["u"] * 1.1)


def drift(c):
    """Every lamp slowly on its own way, in light and colour: weightless, nothing marks time."""
    return 0.45 + 0.55 * noise(c["t"] / c["per"] + c["i"] * 7.3, c["i"]), noise(c["t"] / (c["per"] * 1.7) + c["i"] * 3.1, c["i"] + 40)


def turbulence(c):
    """Restless and hot: a fast flicker of wills riding on a slower one, never settling."""
    v = clamp(1.7 * noise(c["t"] / c["per"] + c["i"] * 3.1, c["i"]) * noise(c["t"] / (c["per"] * 0.45) + c["i"] * 7.7, c["i"] + 9))
    return 0.1 + 0.9 * v, clamp(0.6 * v + 0.4 * noise(c["t"] / (c["per"] * 3) + c["i"], c["i"] + 21))


def calm(c):
    """Every lamp the same slow breath: nothing left to win."""
    w = 0.5 + 0.5 * math.sin(2 * math.pi * c["t"] / c["per"])
    return 0.45 + 0.55 * w, 0.5 + 0.3 * math.sin(2 * math.pi * c["t"] / (c["per"] * 1.618))


MOVES = {f.__name__: f for f in (ember, flames, tide, orbit, heartbeat, answer, bloom, beacon, steps, collapse, rise,
                                 drift, turbulence, calm)}


def fold(x):
    """0..1 however far it was pushed: up, then back down (a colour moved on never sticks at the end of the palette)."""
    x %= 2
    return x if x <= 1 else 2 - x


def shade(cols, x):
    """The colour at x (0 dark end .. 1 bright end) of a palette."""
    if len(cols) == 1:
        return cols[0]
    x = clamp(x) * (len(cols) - 1)
    k = min(len(cols) - 2, int(x))
    return setshow._mix(cols[k], cols[k + 1], x - k)


def match(design, tracks):
    """One design entry per track: by the words of its title, else by its place in the list, else plain."""
    norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s).lower())
    rows = [dict(PLAIN, **d) for d in (design or {}).get("tracks", [])]
    out = []
    for k, tr in enumerate(tracks):
        title = norm(tr.get("title"))
        d = next((r for r in rows if norm(r.get("match")) and norm(r.get("match")) in title), None)
        d = d or (rows[k] if k < len(rows) else dict(PLAIN))
        cols = [FXE.hex_rgb(x) for x in d.get("colours", [])] or [FXE.hex_rgb(x) for x in PLAIN["colours"]]
        to = [FXE.hex_rgb(x) for x in d.get("to", [])] or cols
        keep = d.get("keeper")
        if keep:
            keep = (FXE.hex_rgb(keep["colour"]), clamp(float(keep.get("level", 0.3))))
        coda = d.get("coda")
        if coda:
            coda = ([FXE.hex_rgb(x) for x in coda["colours"]], max(20.0, float(coda.get("seconds", 90))))
        out.append(dict(d, rgb=cols, to=to, keep=keep, fold=coda, quiet=MOVES.get(d.get("quiet"), ember), loud=MOVES.get(d.get("loud"), tide)))
    return out


class AlbumScore(setshow.Score):
    def __init__(self, ch, palettes, design):
        self.design = match(design, ch.tracks)                    # first: Score already asks for colours
        self.starts = [t["start"] for t in ch.tracks]
        super().__init__(ch, palettes)
        self.stops = ch.n.get("stops") or []                      # where the music breaks off at once (album.py)
        self.kick_t = [k[0] for k in ch.n.get("kicks") or []]     # the low thumps it heard in the files
        self.kick_s = [k[1] for k in ch.n.get("kicks") or []]
        heard = ch.n.get("ears") or {}                            # the other elements (ears.py)
        self.hits = {k: ([x[0] for x in heard.get(k) or []], [x[1] for x in heard.get(k) or []]) for k in ("snare", "hat")}
        self.curves = {k: ears.unpack(heard.get(k)) for k in ("pitch", "weight", "melody", "tone")}
        # bigger changes land on a bar line, where the beat is clear: a new part, a new chord colour
        bars = sorted(x for row in ch.n.get("beats") or [] if row.get("sure", 0) > 0.25 for x in row["beats"][::4])

        def on_bar(t):
            i = bisect.bisect_left(bars, t)
            near = min(bars[max(0, i - 1):i + 1], key=lambda x: abs(x - t), default=t)
            return near if abs(near - t) <= 2 else t
        self.wide, self.change = heard.get("width") or [], [on_bar(t) for t in heard.get("change") or []]
        self.parts = [[a if not a else on_bar(a), z, k, lead] for a, z, k, lead in heard.get("parts") or []]
        self.part_t = [p[0] for p in self.parts]
        self.drops, self.builds = heard.get("drops") or [], heard.get("builds") or []
        self.angles = {}                                          # lamp id -> degrees, set by the engine

    def _hit(self, kind, t, decay):
        """(the snare or hat sounding now 0..1, which one it is)."""
        when, how = self.hits[kind]
        i = bisect.bisect_right(when, t + 0.01)
        return (how[i - 1] * math.exp(-max(0.0, t - when[i - 1]) / decay), i) if i else (0.0, 0)

    def _at(self, kind, t):
        v = self.curves[kind]
        x = max(0.0, min(len(v) - 1.0, t * ears.SLOW))
        i = int(x)
        return float(v[i] + (v[min(len(v) - 1, i + 1)] - v[i]) * (x - i))

    def _part(self, t):
        """(when this part began, which part it is (a returning one has its old number), what leads it,
        chord changes since it began)."""
        i = max(0, bisect.bisect_right(self.part_t, t) - 1)
        a, _, kind, lead = self.parts[i]
        return a, kind, lead, bisect.bisect_right(self.change, t) - bisect.bisect_right(self.change, a + 1)

    def _thump(self, t):
        """(the thump sounding now 0..1, how steadily the music is thumping 0..1)."""
        i = bisect.bisect_right(self.kick_t, t + 0.01)
        if not i:
            return 0.0, 0.0
        hit = self.kick_s[i - 1] * math.exp(-max(0.0, t - self.kick_t[i - 1]) / 0.18)
        return hit, clamp((i - bisect.bisect_left(self.kick_t, t - 4.0) - 1) / 3)

    def _cut(self, t):
        """The music broke off at once: so does the light, and it comes back with the sound."""
        for s, e in self.stops:
            if s <= t < e + 1.5:
                return max(0.0, 1 - (t - s) / 0.12) if t < e else (t - e) / 1.5
        return 1.0

    def _ti(self, t):
        return max(0, sum(1 for s in self.starts if s <= t) - 1)

    def seg_at(self, t):
        i = self._ti(t)
        return (self.starts[i], self.ch.tracks[i].get("title", ""), "album")

    def _pal_cols(self, t):
        return sorted(self.design[self._ti(t)]["rgb"], key=setshow._lum)

    def curve(self, n=600):
        D = max(1.0, self.ch.dur)
        return [round(self._lerp(self.shape, D * i / n) * self.design[self._ti(D * i / n)]["ceil"], 3) for i in range(n)]

    def strip(self):
        return [{"t": tr["start"], "e": tr["end"], "p": tr.get("title", ""), "act": "album",
                 "c": "#%02x%02x%02x" % self.design[i]["rgb"][len(self.design[i]["rgb"]) // 2]} for i, tr in enumerate(self.ch.tracks)]

    def _track(self, i, t, b, lamps, punch=0.5):
        d, tr = self.design[i], self.ch.tracks[i]
        rise = self._lerp(self.shape, t)                          # where the music is in its crescendo
        e = 0.05 + 0.95 * rise ** max(0.3, float(d.get("contrast", 1.4)))
        w = clamp((rise - 0.35) / 0.35)
        w = w * w * (3 - 2 * w)
        u = clamp((t - tr["start"]) / max(1.0, tr["end"] - tr["start"]))
        bg = self.ch.beats.get(tr["n"]) or {}
        sure = float(bg.get("sure", 0))
        beat = sure > 0.25 and len(bg.get("beats") or []) > 8
        angle = {fid: self.angles.get(fid, 180.0 if place == DIR.BACK else 40.0 * place) for fid, _, place in lamps}
        circle = sorted(angle, key=angle.get)                     # left behind .. left .. front .. right .. right behind
        front = sorted(angle, key=lambda f: abs(angle[f]))
        n = len(circle)
        spb = 60 / max(30.0, 100.0 if not beat else 60 / max(0.2, bg["beats"][1] - bg["beats"][0]))
        on = self.onset_at(t)
        hit, steady = self._thump(t)
        thud = clamp(float(d.get("kick", 0.8)) * (0.5 + punch))          # PUNCH on the SET page: how hard the kick lands
        who = int(FXE._hash(int(t * 4), 7) * n)
        turn, out = u * u * (3 - 2 * u), {}                       # how far the colours have travelled to "to"
        spread, here = float(d.get("swell", 0.6)), (t / 97.0 % 1) * n      # the lit part: a place drifting round the room
        # WHAT IS HEARD: at most two elements lead each part and drive their lamps; the energy sets how much
        clock, kind, lead, moved, room = t, 0, [], 0, 0.4 + 0.6 * rise
        if self.parts:
            began, kind, lead, moved = self._part(t)
            clock = t - began + 31.7 * kind                       # a part that comes back moves the way it did
        snare, _ = self._hit("snare", t, 0.14)
        snare *= room * (1.0 if "snare" in lead else 0.35 if rise > 0.5 else 0.0)
        hat, nth = self._hit("hat", t, 0.09)
        hat *= room * (1.0 if "hat" in lead else 0.35 if rise > 0.6 else 0.0)
        bass, tune = "bass" in lead, "melody" in lead
        head, behind = front[0], {f for f in angle if abs(angle[f]) > 90} or set(front[1:])
        wide = sum(self.wide[max(0, int(t) - 2):int(t) + 3]) / max(1, len(self.wide[max(0, int(t) - 2):int(t) + 3])) if self.wide else 0.5
        build = next(((t - a) / (z - a) for a, z in self.builds if a <= t < z), 0.0)
        drop = next((1 - (t - x) / 1.2 for x in self.drops if 0 <= t - x < 1.2), 0.0)
        bright = setshow._mix(shade(d["rgb"], 1.0), shade(d["to"], 1.0), turn)
        for fid, _, _ in lamps:
            c = {"t": clock, "b": b, "u": u, "per": float(d["period"]), "n": n, "i": circle.index(fid), "far": front.index(fid),
                 "ang": angle[fid], "beat": beat, "p": circle.index(fid) / n}
            (v1, p1), (v2, p2) = d["quiet"](c), d["loud"](c)
            v, pos = v1 + (v2 - v1) * w, p1 + (p2 - p1) * w
            away = abs(c["i"] - here)
            inside = clamp(1.0 + rise * n / 2 - min(away, n - away))    # the light grows from one spot to all of them
            lvl = d["floor"] + (d["ceil"] - d["floor"]) * e * v * (1 - spread + spread * inside)
            if self.kick_t:                  # a kick that is there shows, whatever else the track does
                lvl = lvl * (1 - 0.6 * thud * steady) + (0.15 + 0.6 * d["ceil"]) * thud * hit
            elif beat and d["pulse"]:
                k = d["pulse"] * sure
                lvl *= 1 - k + k * math.exp(-(b % 1.0) * spb / 0.3)
            if d["spark"] and on > 0:
                lvl += d["spark"] * on * d["ceil"] * (0.8 if c["i"] == who else 0.15) * (0.4 if self.hits["hat"][0] else 1)
            x = 0.65 * pos + 0.35 * rise + 0.2 * (self._lerp(self.pos, t) - 0.5)      # a crest brings the bright colours
            if self.parts:                    # colour moves when the harmony does, and a part keeps its own corner of it
                x = fold(x + 0.19 * moved + 0.13 * (kind % 3))
            if tune and fid == head:          # the tune is carried by the lamp in front, as bright as it sounds
                lvl = 0.4 * lvl + (0.1 + 0.8 * d["ceil"]) * self._at("melody", t) * room
                x = 0.25 + 0.75 * self._at("tone", t)
            if fid in behind:
                if bass:                      # the bass line is behind you: its note is the colour, its weight the light
                    x = 0.15 + 0.7 * self._at("pitch", t)
                    lvl += 0.3 * d["ceil"] * self._at("weight", t) * room
                if self.wide:                 # a wide sound spreads round you, a narrow one gathers in front
                    lvl *= 0.55 + 0.45 * wide
                    if tune:                  # ... and a wide tune comes from back there too
                        lvl = max(lvl, clamp((wide - 0.35) / 0.65) * 0.6 * (0.1 + 0.8 * d["ceil"]) * self._at("melody", t) * room)
                lvl *= 1 - 0.7 * build        # a build-up draws the light together ...
            else:
                lvl += 0.3 * d["ceil"] * build
            col = setshow._mix(shade(d["rgb"], x), shade(d["to"], x), turn)
            if snare and fid in behind:       # the backbeat answers from behind
                lvl += (0.2 + 0.6 * d["ceil"]) * snare
                col = setshow._mix(col, bright, min(1.0, 0.8 * snare))
            if hat and c["i"] == nth % n:     # a hat: a small glint, from one lamp after the other
                lvl += (0.08 + 0.22 * d["ceil"]) * hat
                col = setshow._mix(col, bright, min(1.0, 0.5 * hat))
            if drop:                          # ... and the drop lets it go, on the 1
                lvl = max(lvl, d["ceil"] * drop)
            if hit > 0.05:                   # the thump in the track's fuller colour: a dark palette must not swallow it
                col = setshow._mix(col, setshow._mix(shade(d["rgb"], 0.8), shade(d["to"], 0.8), turn), 0.7 * thud * hit)
            if d["fold"]:                                         # the spiral: winding slowly in to the front lamp
                x = (t - (tr["end"] - 8 - d["fold"][1])) / d["fold"][1]
                if 0 < x < 1:
                    turns = x * x * d["fold"][1] / 24             # at its fastest one round in 12 s
                    ahead = abs(c["p"] - turns % 1)
                    glow = max(0.0, 1 - min(ahead, 1 - ahead) * n / 2.2)
                    inward = clamp((n * (1 - x) + 1 - c["far"]) / 1.5)  # the outer lamps let go first, softly
                    k = clamp(3 * x) * clamp(6 * (1 - x))
                    col = setshow._mix(col, shade(d["fold"][0], (c["p"] + turns) % 1), k)
                    lvl += (d["ceil"] * (0.35 + 0.65 * glow) * inward - lvl) * k
            if d["keep"] and c["far"] == 0:                       # the keeper: one lamp, its own colour, barely breathing
                col, lvl = d["keep"][0], d["keep"][1] * (0.85 + 0.15 * noise(t / 3, 99))
            out[fid] = (clamp(lvl), col)
        return out

    def render(self, t, b, bpm, lamps, flicker=False, punch=0.5):
        i = self._ti(t)
        res = self._track(i, t, b, lamps, punch)
        u = (t - self.starts[i]) / max(0.5, float(self.design[i].get("segue", 4)))
        if i and u < 1:                                           # a segue: the track before melts into this one
            k = clamp(u)
            old = self._track(i - 1, t, b, lamps, punch)
            res = {f: (old[f][0] + (lvl - old[f][0]) * k, setshow._mix(old[f][1], col, k)) for f, (lvl, col) in res.items()}
        gone = bool(self.stops) and self.stops[-1][1] > self.ch.dur      # it ends on a stop: no slow fade ahead of that
        ends = clamp(min(t / 3.0, 1.0 if gone else (self.ch.dur - t) / 8.0)) * self._cut(t)    # out of the dark, back into it
        return {f: (lvl * ends, tuple(int(x) for x in col)) for f, (lvl, col) in res.items()}
