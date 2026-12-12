"""What kind of music is playing, 8 bars at a time, from the night's analysis (strobocop.json).

Professional DJ lighting (rekordbox Lighting mode, SoundSwitch autoscripting) splits a track into phrases and
picks scenes by the phrase's role and "mood". Club designers add: match the movement to the groove, use contrast,
keep it dark. Here the groove itself is read from the recording's 20 Hz traces (onset strength and the
20-150 Hz bass level) on the analysed beat grid:

- PULSE   four to the floor: every beat sounds like the one before
- BROKEN  breakbeat, 2-step, half-time: the pattern repeats every 2 beats (kick / snare, "half") or every bar
- WASH    no repeating beat, loud: pads, held chords, drones
- FLOAT   no repeating beat, quiet: meditative, ambient, intros

The show (setshow) uses the kind to choose HOW the lamps move; the director (story) still decides the colours.
It also gives the real recorded hits (kick and snare/clap envelopes) so broken beats are lit where the drums
really are, not on a grid.
"""
import base64
import bisect
import math

KINDS = ("PULSE", "BROKEN", "WASH", "FLOAT")


def _pct(xs, q):
    if not xs:
        return 0.0
    s = sorted(xs)
    return s[min(len(s) - 1, max(0, int(q * (len(s) - 1))))]


def _dec(s):
    try:
        return base64.b64decode(s) if s else b""
    except Exception:
        return b""


class Groove:
    def __init__(self, night, beat_lists):
        sy = night.get("sync") or {}
        self.R = float(sy.get("rate_hz", 20))
        on, lo = _dec(sy.get("onset", "")), _dec(sy.get("low", ""))
        n = min(len(on), len(lo))
        self.ok = n > 100
        self.blocks, self.bt = [], []
        self.kick, self.snare = b"", b""
        if not self.ok:
            return
        on, lo = list(on[:n]), list(lo[:n])
        rise = [0] + [max(0, lo[j] - lo[j - 1]) for j in range(1, n)]
        # real hits, 0..255: bass rises above the local (60 s) norm = kicks; strong onsets without a bass rise = snare/clap/hat
        W = int(60 * self.R)
        kick, snare = bytearray(n), bytearray(n)
        for a in range(0, n, W):
            seg_r, seg_o = rise[a:a + W], on[a:a + W]
            kr = max(4, _pct(seg_r, 0.93))
            ko = max(30, _pct(seg_o, 0.85))
            for j in range(a, min(n, a + W)):
                k = min(1.0, max(0.0, (rise[j] - 0.35 * kr) / (0.65 * kr)))
                kick[j] = int(255 * k)
                s = min(1.0, max(0.0, (on[j] - ko) / max(1, 255 - ko)))
                snare[j] = int(255 * s * (1 - k))
        self.kick, self.snare = bytes(kick), bytes(snare)
        self.low = bytes(lo)
        # --- 8-bar blocks on each track's grid ---
        # Each beat becomes a small rhythm profile (onset strength + bass rises at 8 points). How alike the beats are
        # tells the groove: four to the floor repeats every beat; a kick/snare groove (half-time, 2-step, many
        # breaks) every 2 beats; a breakbeat pattern only every bar; no repetition at all = no beat (pads, ambient).
        import numpy as np
        ona, lra = np.array(on, float), 2 * np.array(rise, float)
        en = night.get("energy") or {}
        lev, t0e = en.get("level") or [], float(en.get("t0", 0))
        raw = []
        for bs in beat_lists:
            bs = np.array(bs, float)
            for i in range(0, len(bs) - 32, 32):
                b = bs[i:i + 33]
                ts = (b[:-1, None] + (b[1:] - b[:-1])[:, None] * np.arange(8)[None, :] / 8)
                jj = np.clip((ts * self.R).astype(int), 0, n - 1)
                P = np.concatenate([ona[jj], lra[jj]], axis=1)
                P = P - P.mean(1, keepdims=True)

                def sim(l):
                    a, c = P[:-l], P[l:]
                    return float(np.median((a * c).sum(1) / (np.sqrt((a * a).sum(1) * (c * c).sum(1)) + 1e-6)))
                s1, s2, s4 = sim(1), sim(2), sim(4)
                ja, jb = int(b[0] * self.R), int(b[-1] * self.R)
                flux = float(ona[ja:jb].mean() / 255) if jb > ja else 0.0
                lv = lev[int(b[0] - t0e):int(b[-1] - t0e)] if lev else []
                level = sum(lv) / len(lv) if lv else 0.5
                raw.append([float(b[0]), float(b[-1]), s1, s2, s4, flux, level])
        raw.sort()
        if not raw:
            return
        lev_med = _pct([r[6] for r in raw], 0.5)
        flux_lo = _pct([r[5] for r in raw], 0.2)
        kinds = []
        for t0, t1, s1, s2, s4, flux, level in raw:
            reg = max(s1, s2, s4)
            if reg < 0.35 or flux < 0.5 * flux_lo:
                k = "WASH" if level >= lev_med else "FLOAT"
            elif s1 >= 0.5 and s2 < s1 + 0.15:
                k = "PULSE"
            else:
                k = "BROKEN"
            kinds.append(k)
        # a kind has to hold: each block takes the majority of itself and its two neighbours on each side
        sm = []
        for i in range(len(kinds)):
            win = kinds[max(0, i - 2):i + 3]
            sm.append(max(set(win), key=lambda k: (win.count(k), k == kinds[i])))
        self.blocks = [(r[0], r[1], k, {"s1": round(r[2], 2), "s2": round(r[3], 2), "s4": round(r[4], 2),
                                        "half": r[3] >= r[2] + 0.15, "flux": round(r[5], 2)})
                       for r, k in zip(raw, sm)]
        self.bt = [b[0] for b in self.blocks]

    def at(self, t):
        """(kind, features) of the 8 bars playing at t."""
        if not self.blocks:
            return "PULSE", {}
        k = bisect.bisect_right(self.bt, t) - 1
        if k < 0:
            return self.blocks[0][2], self.blocks[0][3]
        b = self.blocks[k]
        if t > b[1] + 8:                                   # a gap in the grid (mix without beats)
            return "FLOAT", {}
        return b[2], b[3]

    def hits(self, t, tau_k=0.12, tau_s=0.09):
        """Envelopes 0..1 of the recorded kick and snare/clap hits just before t (exponential decay), and the
        bass level 0..1 (for lamps that swell with the bassline)."""
        if not self.ok:
            return 0.0, 0.0, 0.5
        j = int(t * self.R)
        k = s = 0.0
        for d in range(0, 7):
            i = j - d
            if 0 <= i < len(self.kick):
                age = t - i / self.R
                if self.kick[i]:
                    k = max(k, self.kick[i] / 255 * math.exp(-age / tau_k))
                if self.snare[i]:
                    s = max(s, self.snare[i] / 255 * math.exp(-age / tau_s))
        lo = self.low[j] / 255 if 0 <= j < len(self.low) else 0.5
        return k, s, lo

    def summary(self):
        tot = {}
        for t0, t1, k, _ in self.blocks:
            tot[k] = tot.get(k, 0) + (t1 - t0)
        return {k: round(v / 60, 1) for k, v in tot.items()}
