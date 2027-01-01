"""ALBUM SHOW, part 2: the light of a whole album, written track by track, timed by what this PC measured (album.py).

lightshow.json in the album folder says, per track: "match" (words of the title), "colours" (dark to bright), "to" (the
colours it has turned into by the end of the track), "quiet" and "loud" (a movement each), "floor" and "ceil" (0..1),
"period" (seconds), "spark" (new sounds flicker), "pulse" (breathes with the beat), "keeper" ({"colour", "level"}: the front
lamp holds this one steady), "segue" (seconds this track melts in over the one before, 4), "coda" ({"colours", "seconds"}: near the
track's end a spiral of those colours turns faster and folds in, lamp by lamp, to the front one). No strobes and no white hits: this is for sitting and listening. Without the file: slow embers
in red."""

import math
import re

import directors as DIR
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


def prism(c):
    """Every lamp its own colour of the palette, the whole set slowly turning: all colours at once."""
    return 0.5 + 0.5 * noise(c["t"] / 2.5 + c["i"] * 5.7, c["i"]), (c["p"] + c["t"] / c["per"]) % 1


def genesis(c):
    """Out of the one front lamp everything unfolds: the lamps join in the first third, each in its own colour."""
    v, pos = prism(c)
    return v * clamp((c["n"] + 0.5) * min(1.0, c["u"] * 3) - c["far"]), pos


def life(c):
    """Water, then life in it: lamp after lamp leaves the tide for a pulse of its own (the bright end of the colours)."""
    water, pos = tide(c)
    awake = clamp(c["u"] * (c["n"] + 1.5) - c["i"])
    pulse = 0.3 + 0.7 * heartbeat(c)[0]
    return water + (pulse - water) * awake, pos * 0.6 + (1.0 - pos * 0.6) * awake


def scarce(c):
    """Only so much light to go round: what one lamp takes, the others lose."""
    want = [noise(c["t"] / c["per"] + k * 13.7, k + 5) ** 4 + 0.02 for k in range(c["n"])]
    share = clamp(2.2 * want[c["i"]] / sum(want))
    return 0.05 + 0.95 * share, share


def calm(c):
    """Every lamp the same slow breath: nothing left to win."""
    w = 0.5 + 0.5 * math.sin(2 * math.pi * c["t"] / c["per"])
    return 0.45 + 0.55 * w, 0.5 + 0.3 * math.sin(2 * math.pi * c["t"] / (c["per"] * 1.618))


MOVES = {f.__name__: f for f in (ember, flames, tide, orbit, heartbeat, answer, bloom, beacon, steps, collapse, rise, prism,
                                 genesis, life, scarce, calm)}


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
            coda = ([FXE.hex_rgb(x) for x in coda["colours"]], max(4.0, float(coda.get("seconds", 20))))
        out.append(dict(d, rgb=cols, to=to, keep=keep, flash=coda, quiet=MOVES.get(d.get("quiet"), ember), loud=MOVES.get(d.get("loud"), tide)))
    return out


class AlbumScore(setshow.Score):
    def __init__(self, ch, palettes, design):
        self.design = match(design, ch.tracks)                    # first: Score already asks for colours
        self.starts = [t["start"] for t in ch.tracks]
        super().__init__(ch, palettes)
        self.slow = setshow._smooth(self.ride, 5)                 # which of the two movements: not a second-by-second matter
        self.angles = {}                                          # lamp id -> degrees, set by the engine

    def _ti(self, t):
        return max(0, sum(1 for s in self.starts if s <= t) - 1)

    def seg_at(self, t):
        i = self._ti(t)
        return (self.starts[i], self.ch.tracks[i].get("title", ""), "album")

    def _pal_cols(self, t):
        return sorted(self.design[self._ti(t)]["rgb"], key=setshow._lum)

    def curve(self, n=600):
        D = max(1.0, self.ch.dur)
        return [round(self._lerp(self.ride, D * i / n) * self.design[self._ti(D * i / n)]["ceil"], 3) for i in range(n)]

    def strip(self):
        return [{"t": tr["start"], "e": tr["end"], "p": tr.get("title", ""), "act": "album",
                 "c": "#%02x%02x%02x" % self.design[i]["rgb"][len(self.design[i]["rgb"]) // 2]} for i, tr in enumerate(self.ch.tracks)]

    def _track(self, i, t, b, lamps):
        d, tr = self.design[i], self.ch.tracks[i]
        e = self._lerp(self.ride, t)
        w = clamp((self._lerp(self.slow, t) - 0.3) / 0.4)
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
        who = int(FXE._hash(int(t * 4), 7) * n)
        turn, out = u * u * (3 - 2 * u), {}                       # how far the colours have travelled to "to"
        for fid, _, _ in lamps:
            c = {"t": t, "b": b, "u": u, "per": float(d["period"]), "n": n, "i": circle.index(fid), "far": front.index(fid),
                 "ang": angle[fid], "beat": beat, "p": circle.index(fid) / n}
            (v1, p1), (v2, p2) = d["quiet"](c), d["loud"](c)
            v, pos = v1 + (v2 - v1) * w, p1 + (p2 - p1) * w
            lvl = d["floor"] + (d["ceil"] - d["floor"]) * e * v
            if beat and d["pulse"]:
                k = d["pulse"] * sure
                lvl *= 1 - k + k * math.exp(-(b % 1.0) * spb / 0.3)
            if d["spark"] and on > 0:
                lvl += d["spark"] * on * d["ceil"] * (0.8 if c["i"] == who else 0.15)
            x = pos + 0.3 * (e - 0.5) + 0.2 * (self._lerp(self.pos, t) - 0.5)
            col = setshow._mix(shade(d["rgb"], x), shade(d["to"], x), turn)
            if d["flash"]:                                        # the coda ends where the album's last fade begins
                x = (t - (tr["end"] - 8 - d["flash"][1])) / d["flash"][1]
                if 0 < x < 1:                                     # the spiral: faster, tighter, into the front lamp
                    turns = x * x * d["flash"][1] / 10            # never faster than one round in 5 s
                    ahead = abs(c["p"] - turns % 1)
                    arm = max(0.0, 1 - min(ahead, 1 - ahead) * n / 1.6)
                    still_in = clamp(n * (1 - x) + 1 - c["far"])
                    k = clamp(5 * x) * clamp(8 * (1 - x))
                    col = setshow._mix(col, shade(d["flash"][0], (c["p"] + turns) % 1), k)
                    lvl += (d["ceil"] * (0.15 + 0.85 * arm) * still_in - lvl) * k
            if d["keep"] and c["far"] == 0:                       # the keeper: one lamp, its own colour, barely breathing
                col, lvl = d["keep"][0], d["keep"][1] * (0.85 + 0.15 * noise(t / 3, 99))
            out[fid] = (clamp(lvl), col)
        return out

    def render(self, t, b, bpm, lamps, flicker=False, punch=0.5):
        i = self._ti(t)
        res = self._track(i, t, b, lamps)
        u = (t - self.starts[i]) / max(0.5, float(self.design[i].get("segue", 4)))
        if i and u < 1:                                           # a segue: the track before melts into this one
            k = clamp(u)
            old = self._track(i - 1, t, b, lamps)
            res = {f: (old[f][0] + (lvl - old[f][0]) * k, setshow._mix(old[f][1], col, k)) for f, (lvl, col) in res.items()}
        ends = clamp(min(t / 3.0, (self.ch.dur - t) / 8.0))       # out of the dark, back into it
        return {f: (lvl * ends, tuple(int(x) for x in col)) for f, (lvl, col) in res.items()}
