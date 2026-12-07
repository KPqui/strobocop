"""SET MODE sync: where in a recorded set is the music we hear right now?

Track-ID's strobocop.json carries a fingerprint of the whole recording: two curves at 20 values a
second (onset strength and 20-150 Hz level). We compute the same two curves from the live sound and
slide them along the print (normalised cross-correlation). The best match is our position in the set.
Once found, the position runs on with the clock and is re-checked near the expected spot every few seconds.
"""

import base64
import math
import time

import numpy as np

RATE = 20                     # print values per second
FIND_S = 12.0                 # seconds of live sound used to find the position
CHECK_S = 8.0                 # seconds used for the regular re-check
CHECK_EVERY = 3.0


def _z(x):
    x = np.asarray(x, dtype=np.float64)
    s = x.std()
    return (x - x.mean()) / s if s > 1e-9 else x * 0.0


def _ncc(seq, win):
    """Normalised cross-correlation of win (length m) at every position of seq: array of len(seq)-m+1."""
    n, m = len(seq), len(win)
    if n < m or m < 4:
        return np.zeros(0)
    w = _z(win)
    nfft = 1 << int(math.ceil(math.log2(n + m)))
    c = np.fft.irfft(np.fft.rfft(seq, nfft) * np.conj(np.fft.rfft(w, nfft)), nfft)[:n - m + 1]
    cs = np.concatenate([[0.0], np.cumsum(seq)])
    cs2 = np.concatenate([[0.0], np.cumsum(seq * seq)])
    s1 = cs[m:] - cs[:-m]
    s2 = cs2[m:] - cs2[:-m]
    var = np.maximum(s2 / m - (s1 / m) ** 2, 1e-12)
    return c / (m * np.sqrt(var))          # w is z-scored, so the mean of seq drops out


class LiveCurves:
    """Builds the two fingerprint curves from live audio blocks (any sample rate)."""

    def __init__(self, sr, block, seconds=30):
        self.sr, self.block = sr, block
        f = np.fft.rfftfreq(block, 1 / sr)
        self.low_mask = (f >= 20) & (f < 150)
        edges = np.geomspace(60, 8000, 49)            # 48 bands like the print's 48 mel bands
        self.bands = [(f >= a) & (f < b) for a, b in zip(edges[:-1], edges[1:])]
        self.bands = [m if m.any() else (np.abs(f - a) == np.abs(f - a).min()) for m, a in zip(self.bands, edges[:-1])]
        self.win = np.hanning(block)
        self.prev = None
        self.t0 = None
        self.acc = {}                                   # frame index -> [max onset, sum low, n]
        self.n = int(seconds * RATE)
        self.onset = np.zeros(self.n)
        self.low = np.zeros(self.n)
        self.have = np.zeros(self.n, dtype=bool)
        self.last_frame = -1

    def feed(self, mono, now):
        if self.t0 is None:
            self.t0 = now
        spec = np.abs(np.fft.rfft(mono[:self.block] * self.win)) ** 2
        lb = np.log10(np.array([spec[m].sum() for m in self.bands]) + 1e-10)
        on = 0.0 if self.prev is None else float(np.maximum(0.0, lb - self.prev).mean())
        self.prev = lb
        low = 10 * math.log10(float(spec[self.low_mask].sum()) + 1e-10)
        k = int((now - self.t0) * RATE)
        if k != self.last_frame:
            if k - self.last_frame > 1 and self.last_frame >= 0:   # gap (dropped audio): mark missing
                for j in range(self.last_frame + 1, k):
                    self._put(j, None)
            self.last_frame = k
            self._put(k, [on, low, 1])
        else:
            a = self.cur
            a[0] = max(a[0], on)
            a[1] += low
            a[2] += 1

    def _put(self, k, a):
        pk = getattr(self, "_k", -1)
        if pk >= 0:                                      # finish the frame before: into the ring
            j = pk % self.n
            self.onset[j], self.low[j] = self.cur[0], self.cur[1] / self.cur[2]
        self.cur = a if a is not None else [0.0, 0.0, 1]
        i = k % self.n
        self.have[i] = a is not None
        self._k = k

    def frames(self, seconds):
        """Last `seconds` of finished frames: (onset, low, ok-mask, time of the last frame's start)."""
        # finish the current frame lazily: store running values into the ring
        k = getattr(self, "_k", -1)
        if k < 0:
            return None
        m = min(int(seconds * RATE), k, self.n)
        if m < 4:
            return None
        idx = [(k - m + j) % self.n for j in range(m)]          # frames k-m .. k-1 (k is still filling)
        return self.onset[idx].copy(), self.low[idx].copy(), self.have[idx].copy(), self.t0 + (k - 1) / RATE


class SetSync:
    """Finds and follows the position in one night's recording."""

    def __init__(self, night):
        s = night["sync"]
        self.rate = float(s.get("rate_hz", RATE))
        self.onset = np.frombuffer(base64.b64decode(s["onset"]), dtype=np.uint8).astype(np.float64)
        self.low = np.frombuffer(base64.b64decode(s["low"]), dtype=np.uint8).astype(np.float64)
        self.pos = None             # set position (s) at time self.pos_t
        self.pos_t = 0.0
        self.locked = False
        self.score = 0.0
        self.misses = 0
        self.last_check = 0.0
        self.last_find = 0.0

    def position(self, now=None):
        if self.pos is None:
            return None
        return self.pos + ((now or time.monotonic()) - self.pos_t)

    def _match(self, on, lo, ok, lo_i=0, hi_i=None):
        hi_i = len(self.onset) if hi_i is None else min(len(self.onset), hi_i)
        lo_i = max(0, lo_i)
        seq_on, seq_lo = self.onset[lo_i:hi_i], self.low[lo_i:hi_i]
        if len(seq_on) < len(on) + 1 or ok.mean() < 0.8:
            return None
        on = np.where(ok, on, np.median(on))
        lo = np.where(ok, lo, np.median(lo))
        sc = _ncc(seq_on, on) + _ncc(seq_lo, lo)
        if not len(sc):
            return None
        best = int(np.argmax(sc))
        # second best away from the best (techno loops repeat): how unique is the match?
        guard = int(2 * self.rate)
        rest = np.concatenate([sc[:max(0, best - guard)], sc[best + guard + 1:]])
        second = float(rest.max()) if len(rest) else -2.0
        return lo_i + best, float(sc[best]) / 2, (float(sc[best]) - second) / 2

    def update(self, curves, now):
        """Call a few times a second. Returns the set position in seconds (or None while searching)."""
        if self.locked and now - self.last_check >= CHECK_EVERY:
            self.last_check = now
            fr = curves.frames(CHECK_S)
            exp = self.position(now)
            if fr and exp is not None:
                on, lo, ok, t_end = fr
                m = len(on)
                start_exp = exp - (now - t_end) - m / self.rate      # where the window should start in the set
                c = int(round(start_exp * self.rate))
                r = self._match(on, lo, ok, c - int(2 * self.rate), c + m + int(2 * self.rate))
                if r and r[1] > 0.45:
                    i, sc, _ = r
                    t_win = i / self.rate + m / self.rate             # set time at the window's end
                    self.pos, self.pos_t = t_win, t_end
                    self.pos = self.pos + (now - t_end)
                    self.pos_t = now
                    self.score, self.misses = sc, 0
                else:
                    self.misses += 1
                    if self.misses >= 3:                               # lost (seek, pause, other music)
                        self.locked, self.pos = False, None
        if not self.locked and now - self.last_find >= 1.0:
            self.last_find = now
            fr = curves.frames(FIND_S)
            if fr:
                on, lo, ok, t_end = fr
                if len(on) >= FIND_S * self.rate * 0.95:
                    r = self._match(on, lo, ok)
                    if r and r[1] > 0.55 and r[2] > 0.08:
                        i, sc, gap = r
                        self.pos = i / self.rate + len(on) / self.rate + (now - t_end)
                        self.pos_t = now
                        self.locked, self.score, self.misses, self.last_check = True, sc, 0, now
        return self.position(now) if self.locked else None
