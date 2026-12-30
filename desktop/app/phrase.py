"""Automatic "1": finds where the track's sections change and moves the phrase grid onto them.

Dance tracks change every 8 / 16 / 32 bars: hats come in, the bass drops out, a breakdown starts.
Each beat gets a fingerprint (how loud bass, mids and highs are). Where the next bar sounds clearly
different from the 4 bars before, a section starts. Sections start on an 8-bar line, so if those
changes keep landing somewhere else in our grid, our 1 is wrong and moves there.
"""

import math

SECTION = 32            # beats: sections start on 8-bar lines
W = (1.0, 0.8, 0.8)     # weight of bass, mids, highs in the change measure


class PhraseFinder:
    def __init__(self):
        self.reset()
        self.bpm = None
        self.threshold = 5.0      # dB of total change between "before" and "after" that counts as a new section
        self.moves = []           # (time, beats moved) for the page
        self.log = []             # (time, beat, dB) of every section start heard

    def tempo(self, bpm):
        """A new tempo (more than 2 %) is a new track: start listening again. Small corrections keep what was heard."""
        if self.bpm is None or abs(bpm - self.bpm) > self.bpm * 0.02:
            self.reset()
            self.bpm = bpm

    def reset(self):
        self.beats = {}           # beat index -> [sum bass, sum mid, sum high, n]
        self.done = -10 ** 9      # last beat index whose fingerprint is final
        self.checked = -10 ** 9   # last beat checked as a section start
        self.votes = []           # (beat index, offset in beats) of section starts off our grid
        self.t_last = 0.0

    def shift(self, d):
        """Our clock moved by d beats (a "1", a drop): keep the history lined up with it."""
        d = int(round(d))
        if d:
            self.beats = {k + d: v for k, v in self.beats.items()}
            self.done += d
            self.checked += d
            self.votes = []

    def update(self, feat, beat_at, now):
        """feat: (time, log bass, log mid, log high) per audio block. beat_at(t): our beat number at time t.
        Returns the number of beats to move the clock by (0 = keep), so that a section start lands on a line."""
        for t, b, m, h in [f for f in feat if f[0] > self.t_last]:
            self.t_last = t
            k = math.floor(beat_at(t))
            if k <= self.done:
                continue
            acc = self.beats.setdefault(k, [0.0, 0.0, 0.0, 0])
            acc[0] += b
            acc[1] += m
            acc[2] += h
            acc[3] += 1
        cur = math.floor(beat_at(now))
        self.done = max(self.done, cur - 1)
        for k in [k for k in self.beats if k < cur - 64]:
            del self.beats[k]
        move = 0
        # a beat can be judged once 4 beats after it (and 2 more for its neighbours) are known
        for c in range(max(self.checked + 1, cur - 40), cur - 7):
            self.checked = c
            nov = self.novelty(c)
            if nov is None or nov < self.threshold:
                continue
            # where exactly: the beat with the sharpest step (bar before vs bar after), so it's not a beat off
            step = self.novelty(c, 4) or 0
            if step < self.threshold or any((self.novelty(c + d, 4) or 0) > step for d in (-2, -1, 1, 2)):
                continue                    # not the peak of this change
            self.log.append((round(now, 1), c, round(nov, 1)))
            off = c % SECTION
            off = off - SECTION if off > SECTION // 2 else off
            if off == 0:
                self.votes = []             # lands on our line: the grid is right
                continue
            self.votes = [v for v in self.votes if c - v[0] <= 4 * 64] + [(c, off)]
            same = [v for v in self.votes if v[1] == off]
            if abs(off) <= 2:
                ok = len(same) >= 3         # a beat or two: could be a smeared change, wait until it repeats
            else:
                ok = len(same) >= 2 or nov >= 2.5 * self.threshold   # a big change (breakdown, drop) is enough alone
            if ok:
                move = -off
                self.moves.append((now, move))
                self.shift(move)
                break
        return move

    def fp(self, k):
        v = self.beats.get(k)
        if not v or v[3] < 3:
            return None
        return (v[0] / v[3], v[1] / v[3], v[2] / v[3])

    def novelty(self, c, before=16):
        """dB of change between the bars before beat c (4 bars, or `before` beats) and the bar starting on it."""
        pre = [self.fp(k) for k in range(c - before, c)]
        post = [self.fp(k) for k in range(c, c + 4)]
        pre = [x for x in pre if x]
        post = [x for x in post if x]
        if len(pre) < before - 1 or len(post) < 4:
            return None
        d = 0.0
        for i in range(3):
            a = sum(x[i] for x in pre) / len(pre)
            b = sum(x[i] for x in post) / len(post)
            d += W[i] * 10 * abs(b - a)
        return d
