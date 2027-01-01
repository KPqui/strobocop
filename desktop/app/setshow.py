"""SET MODE light score: the show for one analysed night, drawn straight from the recording.

Design (see the "Light design theory for SET MODE" doc): three layers under a strict change budget.
- FIELD: the story's colour on all lamps. The palette changes only with the story's acts (at KP's bass swap);
  inside an act the colour slides between the palette's darker and lighter colours with the sound's brightness.
- FADER RIDE: master intensity follows the recording's energy compared with the current track's own range,
  stretched so quiet parts go really dark. The ceiling rises with the night (the peak comes late).
- PULSE + SPARKLE: fast lamps (E14) pump on the recorded beats and catch the hats/claps between kicks from the
  20 Hz onset trace. Slow lamps (E27) carry the field and only breathe.
Section grammar: break = cloud (one deep colour, dark, breathing, no pulse), build = rises and drains to white,
one beat of black before the drop, drop = flip to the opposite colour + white hit, peak drops = strobe
(or opt-in red/black flicker near 8 Hz on fast lamps).
Everything is a function of the playback time, so seeking just works.
"""

import base64
import bisect
import colorsys
import math

import directors as DIR
import effects as FXE
import groove as GR


def _pct(xs, q):
    if not xs:
        return 0.0
    s = sorted(xs)
    return s[min(len(s) - 1, max(0, int(q * (len(s) - 1))))]


def _smooth(xs, n):
    """Moving average over +-n samples (prefix sums)."""
    if not xs:
        return []
    ps = [0.0]
    for x in xs:
        ps.append(ps[-1] + x)
    out = []
    for i in range(len(xs)):
        lo, hi = max(0, i - n), min(len(xs), i + n + 1)
        out.append((ps[hi] - ps[lo]) / (hi - lo))
    return out


def _lum(c):
    r, g, b = c
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _mix(a, b, u):
    return tuple(a[i] + (b[i] - a[i]) * u for i in range(3))


def _hue(c):
    return colorsys.rgb_to_hsv(*(x / 255 for x in c))[0]


def _accent(cols):
    """A colour that stands against the palette: its brightest colour turned to the opposite hue, full saturation
    (blue field -> amber hits, violet -> green-yellow), or white if the palette has no hue."""
    c = max(cols, key=_lum) if cols else (255, 255, 255)
    h, s, v = colorsys.rgb_to_hsv(*(x / 255 for x in c))
    if s < 0.15:
        return (255, 255, 255)
    r, g, b = colorsys.hsv_to_rgb((h + 0.5) % 1.0, 0.85, 1.0)
    return (r * 255, g * 255, b * 255)


def contour(level, low, tracks):
    """The long shape of the music, per second 0..1 within each track: crescendos rise, decrescendos fall."""
    mix = [0.7 * a + 0.3 * b for a, b in zip(level, low)]
    out = [0.0] * len(mix)
    for tr in tracks:
        a, b = int(tr["start"]), min(len(mix), int(math.ceil(tr["end"])))
        seg = _smooth(mix[a:b], 4)
        lo, hi = _pct(seg, 0.03), _pct(seg, 0.97)
        lo -= max(0.0, 0.12 - (hi - lo)) * (lo + hi) / 2         # a level track sits as high as it is loud: no invented drama
        for i, v in enumerate(seg):
            out[a + i] = max(0.0, min(1.0, (v - lo) / max(0.12, hi - lo)))
    return out


class Score:
    ACT_ORDER = ("open", "rise", "peak", "release", "close")

    def __init__(self, ch, palettes):
        """ch: choreo.Choreo (night, story, acts, sections, cues). palettes: list of {name, colours}."""
        self.ch = ch
        n = ch.n
        self.pals = {p.get("name"): [FXE.hex_rgb(c) for c in p.get("colours", [])] for p in palettes}
        en = n.get("energy") or {}
        self.t0 = float(en.get("t0", 0))
        lv, lo = en.get("level") or [0.5], en.get("low") or [0.5]
        br = en.get("bright") or [0.5] * len(lv)
        N = len(lv)
        raw = [0.6 * a + 0.4 * b for a, b in zip(lv, lo)]
        # --- fader ride: each track against its own range, stretched (quiet = dark) ---
        rel, pos = [0.0] * N, [0.5] * N
        for tr in ch.tracks:
            a, b = int(max(0, tr["start"] - self.t0)), int(min(N, tr["end"] - self.t0))
            if b - a < 5:
                continue
            seg, bs = raw[a:b], br[a:b]
            p10, p95 = _pct(seg, 0.10), _pct(seg, 0.95)
            q10, q90 = _pct(bs, 0.10), _pct(bs, 0.90)
            for i in range(a, b):
                rel[i] = max(0.0, min(1.0, (raw[i] - p10) / max(0.04, p95 - p10)))
                pos[i] = max(0.0, min(1.0, (br[i] - q10) / max(0.03, q90 - q10)))
        rel = _smooth(rel, 1)
        # slow release (a hand on the fader): rises at once, lets go over ~3 s
        ride, y = [], 0.0
        for x in rel:
            y = x if x > y else y + (x - y) * (1 - math.exp(-1 / 3.0))
            ride.append(y)
        # the night's ceiling: ~60 % while the night is young/cool, full at its hottest stretch
        arc = [ch.arc_at(self.t0 + i) for i in range(N)]
        amin, amax = min(arc), max(arc)
        self.ceil = [0.72 + 0.28 * (a - amin) / max(1e-6, amax - amin) for a in arc]
        self.ride = [0.06 + 0.94 * (r ** 1.4) for r in ride]   # (was r**2: grooves sat too dark, little contrast left)
        self.pos = _smooth(pos, 6)
        self.shape = contour(lv, lo, ch.tracks)                   # the long shape: crescendos rise, decrescendos fall
        # --- 20 Hz onset trace for sparkle; per-track threshold ---
        sy = n.get("sync") or {}
        self.on_rate = float(sy.get("rate_hz", 20))
        try:
            self.onset = base64.b64decode(sy.get("onset", "")) if sy.get("onset") else b""
        except Exception:
            self.onset = b""
        self.align_grid()
        # what kind of music plays, 8 bars at a time (four to the floor, broken, pads, ambient) + the real hits
        self.groove = GR.Groove(n, [bg.get("beats") or [] for bg in ch.beats.values()])
        self.on_thr = []
        for tr in ch.tracks:
            a, b = int(tr["start"] * self.on_rate), int(tr["end"] * self.on_rate)
            seg = list(self.onset[a:b:3])
            self.on_thr.append((tr["start"], max(40, _pct(seg, 0.85))))
        self.on_thr_t = [x[0] for x in self.on_thr]
        # --- palettes: one per act segment, switching at the bass swap into its first track ---
        swaps = {}
        for m in n.get("mixes", []):
            ev = [e for e in m.get("events", []) if e["kind"].startswith("bass handover")]
            at = float(m["at"])
            if ev:
                at = min(ev, key=lambda e: abs(e["t"] - at))["t"]
            swaps[round(float(m["at"]), 1)] = at
        # acts as runs of tracks; a run shorter than 6 minutes joins the one before (change budget: few palettes)
        runs = []
        for i, (tr, act) in enumerate(zip(ch.tracks, ch.acts)):
            t = swaps.get(round(float(tr["start"]), 1), float(tr["start"])) if i else 0.0
            if runs and runs[-1][1] == act:
                continue
            runs.append([t, act])
        ends = [r[0] for r in runs[1:]] + [ch.dur]
        merged = []
        for (t, act), e in zip(runs, ends):
            if merged and (e - t < 240 and act not in ("close",) or merged[-1][1] == act):
                continue
            merged.append([t, act])
        # a long act moves on to its next colour about every 15 minutes, at a bass swap
        sw = sorted(swaps.values())
        split = []
        for (t, act), e in zip(merged, [m[0] for m in merged[1:]] + [ch.dur]):
            split.append([t, act])
            k = 1
            while e - t > 1500 * k:
                want = t + (e - t) * k / (int((e - t) // 900) or 1)
                c = min(sw, key=lambda x: abs(x - want)) if sw else want
                if split[-1][0] + 400 < c < e - 400:
                    split.append([c, act])
                k += 1
        S, used, segs = ch.story, {}, []
        for t, act in split:
            fam = S["acts"][act]
            k = used.get(act, 0)
            used[act] = k + 1
            segs.append((t, fam[k % len(fam)], act))
        self.segs = sorted(segs) or [(0.0, "DEEP SEA", "rise")]
        self.seg_t = [s[0] for s in self.segs]
        # --- sections and peaks ---
        self.secs = ch.secs
        self.sec_t = [float(s["start"]) for s in self.secs]
        self.peaks = [c for c in ch.cues if c[1] == "STROBE"]
        self.peak_t = [c[0] for c in self.peaks]
        # break colour per break (held: the eye adapts), the drop after it flips to its opposite
        self.hold = {}
        for i, s in enumerate(self.secs):
            if s["label"] == "break":
                pal = self._pal_cols(float(s["start"]))
                self.hold[i] = min(pal, key=_lum) if pal else (0, 0, 80)

    # ---------- lookups ----------
    def _i(self, t):
        return int(max(0, min(len(self.ride) - 1, t - self.t0)))

    def _lerp(self, arr, t):
        x = max(0.0, min(len(arr) - 1.001, t - self.t0))
        i = int(x)
        return arr[i] + (arr[i + 1] - arr[i]) * (x - i) if len(arr) > 1 else arr[0]

    def seg_at(self, t):
        k = bisect.bisect_right(self.seg_t, t) - 1
        return self.segs[max(0, k)]

    def _pal_cols(self, t):
        cols = self.pals.get(self.seg_at(t)[1]) or [(0, 60, 255), (255, 0, 80)]
        cols = [c for c in cols if _lum(c) > 8] or cols          # no black in a field
        return sorted(cols, key=_lum)

    def sec_at(self, t):
        k = bisect.bisect_right(self.sec_t, t) - 1
        return (k, self.secs[k]) if 0 <= k < len(self.secs) else (-1, None)

    def field(self, t, shift=0.0):
        cols = self._pal_cols(t)
        if len(cols) == 1:
            return cols[0]
        p = max(0.0, min(1.0, self._lerp(self.pos, t) * 0.8 + 0.1 + shift)) * (len(cols) - 1)
        i = min(len(cols) - 2, int(p))
        return _mix(cols[i], cols[i + 1], p - i)

    def onset_at(self, t):
        k = int(t * self.on_rate)
        if not self.onset or not 0 <= k < len(self.onset):
            return 0.0
        j = bisect.bisect_right(self.on_thr_t, t) - 1
        thr = self.on_thr[max(0, j)][1] if self.on_thr else 128
        v = max(self.onset[k], self.onset[k - 1] if k else 0)
        return max(0.0, min(1.0, (v - thr) / max(1, 255 - thr)))

    def _fold(self, groups):
        """Recorded onsets folded by beat phase over the given beat lists.
        Returns (offset_s, clarity 0..1, beat period) or None. offset > 0 = kicks come after the grid line."""
        if not self.onset:
            return None
        nb, hist, cnt = 40, [0.0] * 40, [0] * 40
        per_sum, per_n = 0.0, 0
        for bs in groups:
            for k in range(0, len(bs) - 1, 2):                # every other beat is plenty
                a, b = bs[k], bs[k + 1]
                per = b - a
                if not 0.25 < per < 0.75:
                    continue
                per_sum, per_n = per_sum + per, per_n + 1
                j0, j1 = int(a * self.on_rate), int(b * self.on_rate)
                for j in range(j0, min(j1 + 1, len(self.onset))):
                    ph = (((j + 0.5) / self.on_rate) - a) / per     # a sample is the max over its 50 ms: centre it
                    if 0 <= ph < 1:
                        i = int(ph * nb)
                        hist[i] += self.onset[j]
                        cnt[i] += 1
        if not per_n:
            return None
        h = [hist[i] / cnt[i] if cnt[i] else 0 for i in range(nb)]
        pk = max(range(nb), key=lambda i: h[i])
        # finer peak: weighted mean of the peak and its neighbours (circular)
        w = [(d, h[(pk + d) % nb]) for d in (-1, 0, 1)]
        ph = (pk + sum(d * v for d, v in w) / max(1e-6, sum(v for _, v in w)) + 0.5) / nb
        ph = ph - 1 if ph > 0.5 else ph
        per = per_sum / per_n
        half = h[(pk + nb // 2) % nb]
        return ph * per, max(0.0, 1 - half / max(1e-6, h[pk])), per

    def align_grid(self):
        """Each track's analysed beat grid is moved onto its own recorded kicks. The analysis lands a little
        early or late, differently per track and per night; without this the right delay changed from set to set."""
        self.shifts = {}
        for key, bg in list(self.ch.beats.items()):
            bs = bg.get("beats") or []
            if len(bs) < 32:
                continue
            f = self._fold([bs])
            if not f:
                continue
            off, clar, per = f
            if clar < 0.25 or abs(off) > min(0.12, 0.3 * per):  # unclear, or the grid sits on the offbeat: leave it
                continue
            self.ch.beats[key] = {**bg, "beats": [x + off for x in bs]}   # a copy: a story change rebuilds from the file
            self.shifts[key] = round(off * 1000)

    def grid_check(self):
        """Where the recorded kicks land against the (aligned) beat grid over the night.
        Returns {offset_ms, on_beat (bool), clarity 0..1, aligned, shift_min, shift_max}."""
        f = self._fold([bg.get("beats") or [] for bg in self.ch.beats.values()])
        if not f:
            return None
        off, clar, per = f
        sh = list(self.shifts.values()) or [0]
        return {"offset_ms": round(off * 1000), "on_beat": abs(off / per) < 0.25, "clarity": round(clar, 2),
                "aligned": len(self.shifts), "shift_min": min(sh), "shift_max": max(sh)}

    def plan(self, t0, t1, n, lamps, flicker=False, punch=0.5):
        """What every lamp will show from t0 to t1 (n samples): for the zoomed SET timeline."""
        n = max(2, min(2000, int(n)))
        rows = []
        for i in range(n):
            t = t0 + (t1 - t0) * i / (n - 1)
            b, bpm, _ = self.ch.beat_at(t)
            r = self.render(t, b, bpm, lamps, flicker, punch)
            lv = self.ch.level_at(t)
            rows.append(["#%02x%02x%02x" % tuple(int(c * lvl * lv) for c in col) for _, (lvl, col) in
                         ((fid, r[fid]) for fid, _, _ in lamps)])
        beats = []
        for bg in self.ch.beats.values():
            bs = bg.get("beats") or []
            d0 = int(bg.get("downbeat_first_index", 0))
            a = bisect.bisect_left(bs, t0)
            z = bisect.bisect_right(bs, t1)
            if z - a > 4000:
                continue
            beats += [[round(bs[k], 3), (k - d0) % 4 == 0] for k in range(a, z)]
        beats.sort()
        return {"t0": t0, "t1": t1, "rows": rows, "beats": beats}

    def curve(self, n=600):
        """Intensity over the night (for the SET timeline)."""
        D = max(1.0, self.ch.dur)
        return [round(self._lerp(self.ride, D * i / n) * self._lerp(self.ceil, D * i / n), 3) for i in range(n)]

    def strip(self):
        return [{"t": s[0], "e": (self.segs[i + 1][0] if i + 1 < len(self.segs) else self.ch.dur), "p": s[1], "act": s[2]}
                for i, s in enumerate(self.segs)]

    # ---------- the show ----------
    def render(self, t, b, bpm, lamps, flicker=False, punch=0.5):
        """t: playback time (already ahead by the light delay); b: beat number at t (0 = a downbeat);
        lamps: [(id, fast, place)] with place -1 left, 0 middle, 1 right.
        The story's director (directors.py) picks a motif per section and per 8-bar block; shared drama on top:
        build -> drains to white + one beat of black, drop -> white hit + colour flip, peaks -> strobe.
        Returns {id: (level 0..1, (r, g, b))} before the mixer-cue level."""
        spb = 60 / max(60.0, bpm)
        ceil = self._lerp(self.ceil, t)
        ride = self._lerp(self.ride, t)
        k, sec = self.sec_at(t)
        lab = sec["label"] if sec else "groove"
        s0, s1 = (float(sec["start"]), float(sec["end"])) if sec else (t, t + 1)
        u = (t - s0) / max(0.1, s1 - s0)
        fr = b - math.floor(b)
        kick = math.exp(-fr * spb / 0.16)
        cols = self._pal_cols(t)
        b0 = self.ch.beat_at(s0 + 1e-3)[0] if sec else b
        block = int(max(0.0, b - b0) // 32)                   # 8-bar blocks inside the section
        story = self.ch.story_name
        kind, gf = self.groove.at(t)
        grammar = lab in ("groove", "intro", "outro") or (lab == "drop" and block > 0)
        if grammar:
            # the music decides how the lamps move (groove.py / directors.GRAMMAR); the story keeps the colours.
            # The first 8 bars of a drop stay the director's own signature move.
            motif = DIR.grammar_for(kind, block + max(0, k), lab)
        else:
            motif = DIR.motif_for(story, lab, block, max(0, k))
        pol = (DIR.DIRECTORS.get(story) or {}).get("fast_kick")
        # front lamps (left .. right) play the motif; a lamp behind the listener follows the director's back idea
        order = sorted([i for i in range(len(lamps)) if lamps[i][2] != DIR.BACK], key=lambda i: lamps[i][2])
        n = len(order) or 1
        order += [i for i in range(len(lamps)) if lamps[i][2] == DIR.BACK]
        hk, hs, hl = self.groove.hits(t)
        accent = _accent(cols)
        c = {"t": t, "b": b, "spb": spb, "ride": ride, "u": u, "s0": s0, "n": n, "onset": self.onset_at(t),
             "allfast": all(x[1] for x in lamps), "kick": hk, "snare": hs, "low": hl, "half": bool(gf.get("half")),
             "kind": kind}
        # peaks, drop flip (opposite of the held break colour), shared by all directors
        j = bisect.bisect_right(self.peak_t, t) - 1
        strobe = j >= 0 and t < self.peaks[j][0] + self.peaks[j][2]
        flip = None
        if lab == "drop" and k > 0 and t - s0 < 32 * spb:
            pk = next((i for i in range(k - 1, max(-1, k - 4), -1) if self.secs[i]["label"] == "break"), None)
            if pk is not None:
                h = _hue(self.hold[pk])
                flip = max(cols, key=lambda cc: min(abs(_hue(cc) - h), 1 - abs(_hue(cc) - h)) + _lum(cc) / 2000)
        # darkness before every drop: the room falls away over the last bar, black for the last 2 beats
        # (slow lamps need ~0.7 s to really go dark, so they start a beat earlier); a peak drop gets 2 bars
        nxt = self.secs[k + 1] if 0 <= k < len(self.secs) - 1 else None
        to_drop = (float(nxt["start"]) - t) / spb if nxt and nxt["label"] == "drop" else None
        big_next = to_drop is not None and any(abs(pt - float(nxt["start"])) < 1 for pt in self.peak_t)
        quiet = lab in ("break", "intro", "outro")
        master = ceil * ((0.6 + 0.4 * ride) if quiet else (0.32 + 0.68 * ride))
        master *= 0.55 + 0.45 * self._lerp(self.shape, t)        # the whole crescendo, not only this second
        out = {}
        for rank, i in enumerate(order):
            fid, fast, place = lamps[i]
            pos = (place + 1) / 2
            if place == DIR.BACK:
                m, cp = DIR.back_light(story, motif, c, n, fast)
            else:
                m, cp = motif(c, (rank, place, pos, fast))
            m = max(0.0, m) ** (0.55 + 1.6 * punch)            # PUNCH: deeper gaps, harder shapes; FLOW: softer, fuller
            if isinstance(cp, tuple):
                col = cp
            else:
                if grammar:
                    # colour moves on: every 8 bars the field steps on through the palette (not one colour for an act)
                    cp = (cp + 0.37 * (block + max(0, k))) % 1.0
                p = max(0.0, min(1.0, cp)) * (len(cols) - 1)
                q = min(len(cols) - 2, int(p)) if len(cols) > 1 else 0
                col = _mix(cols[q], cols[q + 1], p - q) if len(cols) > 1 else cols[0]
            if grammar and fast:
                # contrast (club practice: hits in a colour against the field): the drums light in the accent
                hit = max(c["kick"], c["snare"]) if kind in ("BROKEN", "PULSE") else 0.0
                if hit > 0.05:
                    col = _mix(col, accent, min(1.0, 1.3 * hit))
            if lab == "break" and self.hold.get(k):
                col = _mix(col, self.hold[k], 0.6)               # the cloud's held colour (for the drop's flip)
            lvl = m * master
            if lab == "build":
                col = _mix(col, (255, 255, 255), 0.7 * u ** 1.6)
                lvl = max(lvl, (0.25 + 0.75 * u) * ceil * (0.4 + 0.6 * m))
                if (s1 - t) / spb <= 1.0:
                    lvl = 0.0                                  # one beat of black before the drop
            if to_drop is not None:
                fall = (8.0 if big_next else 4.0) + (1.0 if not fast else 0.0)
                black = 2.0 + (1.0 if not fast else 0.0)
                if to_drop <= black:
                    lvl = 0.0
                elif to_drop <= fall:
                    lvl *= ((to_drop - black) / (fall - black)) ** 1.5
            if lab == "drop":
                if flip and place != 0:
                    col = _mix(col, flip, 0.6)
                if t - s0 < spb:                               # the 1 of the drop: white hit
                    col = _mix(col, (255, 255, 255), 1 - (t - s0) / spb)
                    lvl = 1.0
            if fast and ((pol and pol == lab) or (punch > 0.7 and lab in ("groove", "drop"))):
                lvl *= 0.55 + 0.45 * kick
            if strobe:
                if fast:
                    back = place == DIR.BACK                   # behind: strobes on the other 1/16, front-back ping-pong
                    if flicker:
                        on = (int(t * 16) + back) % 2 == 0
                        col, lvl = (255, 0, 0), (1.0 if on else 0.0)
                    else:
                        on = (int(math.floor(b * 4)) + back) % 2 == 0
                        col, lvl = (255, 255, 255), (1.0 if on else 0.0)
                else:
                    # slow lamps: half-time strobe (on one beat, off the next), left and right in turn
                    side = 0 if place <= 0 else 1
                    on = (int(math.floor(b)) + side) % 2 == 0
                    col, lvl = ((255, 255, 255) if not flicker else cols[-1]), (1.0 if on else 0.0)
            out[fid] = (max(0.0, min(1.0, lvl)), tuple(int(max(0, min(255, x))) for x in col))
        return out
