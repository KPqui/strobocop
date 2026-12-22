"""
Listens to sound and finds the kicks, so RAVE follows the music.

Sources: "PC SOUND" (whatever the PC is playing, captured directly), "INPUT" (any recording
device, e.g. a Focusrite Scarlett with a mic on input 1; pick the channel) or "PHONE MIC"
(the phone page sends its level readings).

Detection: bass energy (40-150 Hz) on a log scale, so it works the same for a quiet mic and a
loud line signal. A kick is a sudden rise well above the recent rises (mean + k x spread).
"""
import collections
import math
import threading
import time

import numpy as np

QWIN = 2.0                                 # seconds the quick tempo-change check listens to
SR = 48000
BLOCK = 512           # ~11 ms per block: kicks are timed to about 10 ms


class BeatDetector:
    def __init__(self, on_kick):
        self.on_kick = on_kick                 # called with (bpm or None, time of the kick)
        self.prev = None
        self.flux = collections.deque(maxlen=90)       # about 1 s of rises
        self.peak = 1e-9
        self.last = 0.0
        self.intervals = collections.deque(maxlen=24)
        self.sensitivity = 50                  # 0..100 in the page: higher = more kicks
        self.level = 0.0
        self.bpm = None
        self.gain_db = 0.0                     # page GAIN slider: moves the signal up/down against the meter and gate
        self.ref = math.log10((BLOCK / 4) ** 2)   # a full-scale bass tone lands near 0 dB
        # automatic tempo: how strongly the bass rises, block by block, over the last ~8 s.
        # The repeat time that fits that pattern best is the tempo; missed or extra kicks barely matter.
        self.onset = collections.deque(maxlen=int(8 * SR / BLOCK))
        self.onset_t = 0.0
        # beat POSITION (where the 1 and the beats sit) uses only how much louder the bass gets, in amplitude:
        # the kick is the loudest bass hit, while an offbeat bassline or hi-hat also makes a big *relative* rise
        # (that pulled the beat onto the offbeat). Same length as onset.
        self.kick_on = collections.deque(maxlen=int(8 * SR / BLOCK))
        self.prev_amp = None
        self.cand = None
        self.hist = []
        self.on_phase = None
        self.sound_t = None
        self.feat = collections.deque(maxlen=int(40 * SR / BLOCK))
        self.beat_t = None                   # called with the time of the latest beat (from the whole 8 s, not one kick)

    def feed_bass(self, energy, now=None):
        now = now or time.monotonic()
        le = math.log10(energy + 1e-12)
        rise = 0.0 if self.prev is None else max(0.0, le - self.prev)
        self.prev = le
        self.peak = max(le, self.peak - 0.002)
        db = 10 * (le - self.ref) + self.gain_db              # bass level in dB below full scale, after GAIN
        self.level = float(max(0.0, min(1.0, (db + 60) / 60)))   # meter: -60 dB empty .. 0 dB full
        gate = db > -45                                        # too quiet = no kicks (noise, room hum)
        if db > -55:
            self.sound_t = now                                 # AUTO DJ: there is music (bass) right now
        f = self.flux
        if len(f) > 20:
            mean = sum(f) / len(f)
            sd = math.sqrt(sum((x - mean) ** 2 for x in f) / len(f))
            k = 3.5 - 2.5 * self.sensitivity / 100          # 3.5 (strict) .. 1.0 (loose)
            loud = le > self.peak - 0.8                     # a kick is loud bass, not a small rise in a quiet gap
            if gate and loud and rise > mean + k * sd and rise > 0.08 and now - self.last > 0.22:
                if self.last:
                    dt = now - self.last
                    while dt > 0.6:                          # count skipped beats: fold into 100-200 BPM
                        dt /= 2
                    if dt > 0.3:
                        self.intervals.append(dt)
                self.last = now
                self.on_kick(self.bpm, now)
        f.append(rise)
        amp = math.sqrt(energy)
        self.kick_on.append(max(0.0, amp - self.prev_amp) if self.prev_amp is not None and db > -70 else 0.0)
        self.prev_amp = amp
        # tempo: bass rises plus hats/percussion rises (when the bass is EQ'd out in a mix, the hats still keep time)
        self.ema_b = 0.995 * getattr(self, "ema_b", rise) + 0.005 * rise
        ex = getattr(self, "extra", 0.0)
        self.extra = 0.0
        self.onset.append((rise / (self.ema_b + 1e-6) if db > -70 else 0.0) + ex)
        if now - self.onset_t > 0.25 and len(self.onset) >= self.onset.maxlen * 0.5:
            self.onset_t = now
            x = np.array(self.onset)
            # quick check on the last 4 s only: catches a tempo change in ~3 s instead of ~8 s
            q = tempo_from_onsets(x[-int(QWIN * SR / BLOCK):]) if self.bpm else None
            qe = self.qest = getattr(self, "qest", collections.deque(maxlen=6))
            if q:
                qe.append(q)
            hold = now < getattr(self, "hold_t", 0.0)
            nb = None
            n, m = agree(qe, 0.012)
            if self.bpm and n >= 5 and abs(m - self.bpm) > self.bpm * 0.025:
                nb = m                                               # the music clearly changed tempo
                self.hold_t = now + 6.0                              # let the long window fill with the new tempo
                self.est = collections.deque(maxlen=8)
            b = None if (hold or nb) else tempo_from_onsets(x)
            if b:
                self.beat_t = now                              # AUTO DJ: a steady beat is there
                # the shown tempo only moves when most recent estimates agree: a stray reading
                # (a fill, a hi-hat pattern) is outvoted instead of blocking the change
                est = self.est = getattr(self, "est", collections.deque(maxlen=8))
                est.append(b)
                if self.bpm is None:
                    n, m = agree(list(est)[-4:], 0.015)
                    if n >= 3:
                        nb = m
                else:
                    n, m = agree(est, 0.012)
                    if n >= 5 and abs(m - self.bpm) > self.bpm * 0.02:     # the music changed tempo
                        nb = m
                    elif n >= 6 and abs(m - self.bpm) >= 0.5:              # fine correction once it's sure
                        nb = m
                self.cand = b
            elif q and (hold or nb):
                self.beat_t = now
            if nb is not None:
                nb = round(nb * 2) / 2
                if self.bpm is None or abs(nb - self.bpm) >= 0.5:
                    self.bpm = nb
                    self.hist.append((round(now, 1), nb))
                    qe.clear()                                       # quick check starts fresh on the new tempo
            if self.bpm and self.on_phase:
                kx = np.array(self.kick_on)
                if kx.max(initial=0) <= 0:
                    kx = x
                w = kx[-int(4 * SR / BLOCK):] if now < getattr(self, "hold_t", 0.0) else kx
                self.on_phase(now - beat_offset(w, self.bpm) * BLOCK / SR)

    def feed_samples(self, mono, now=None):
        spec = np.abs(np.fft.rfft(mono * np.hanning(len(mono))))
        freqs = np.fft.rfftfreq(len(mono), 1 / SR)
        e = spec ** 2
        ex = 0.0
        for k, (lo, hi) in enumerate(((400, 2000), (2000, 8000))):
            le = math.log10(float(np.sum(e[(freqs >= lo) & (freqs < hi)])) + 1e-12)
            pv = getattr(self, "bprev", {}).get(k)
            r = 0.0 if pv is None else max(0.0, le - pv)
            self.bprev = {**getattr(self, "bprev", {}), k: le}
            em = self.bema = getattr(self, "bema", {})
            em[k] = 0.995 * em.get(k, r) + 0.005 * r
            if le > -6:                                   # audible at all
                ex += 0.5 * r / (em[k] + 1e-6)
        self.extra = ex
        bass = float(np.sum(e[(freqs > 40) & (freqs < 150)]))
        # phrase finder: how loud bass / mids / highs are, block by block (log energy)
        self.feat.append((now or time.monotonic(), math.log10(bass + 1e-12),
                          math.log10(float(np.sum(e[(freqs >= 150) & (freqs < 2000)])) + 1e-12),
                          math.log10(float(np.sum(e[(freqs >= 2000) & (freqs < 12000)])) + 1e-12)))
        self.feed_bass(bass, now)


def agree(vals, tol):
    """Largest group of tempo readings within tol (fraction) of each other: (how many, their mean)."""
    vals = sorted(vals)
    best = (0, None)
    for i, v in enumerate(vals):
        grp = [w for w in vals[i:] if w - v <= v * tol]
        if len(grp) > best[0]:
            best = (len(grp), sum(grp) / len(grp))
    return best


PEN = 0.5
CENTRE, WIDTH = 138, 0.45            # mild lean to the middle of 120-160 (the owner plays the whole span)


def tempo_from_onsets(x, lo=100.0, hi=175.0):
    """Tempo (BPM) that best explains a run of bass-rise values, or None if nothing repeats.
    Autocorrelation, with each candidate also checked at 2x and 4x its beat length (bars repeat too),
    so 140 isn't mistaken for 70 or 93."""
    x = x - x.mean()
    if not np.any(x):
        return None
    n = len(x)
    spec = np.fft.rfft(x, 2 * n)
    r = np.fft.irfft(spec * np.conj(spec))[:n]
    if r[0] <= 0:
        return None
    r = r / r[0]
    fps = SR / BLOCK
    best, best_s = None, 0.0
    for bpm in np.arange(lo, hi, 0.25):
        L = 60 / bpm * fps
        def at(lag):
            i = int(lag)
            if i + 1 >= n:
                return 0.0
            f = lag - i
            return r[i] * (1 - f) + r[i + 1] * f
        # the beat repeats, and so do 2 beats, half bars and bars: a true tempo lines up on all of them
        sc = (at(L) + at(2 * L) + 0.8 * at(3 * L) + at(4 * L) + 0.6 * at(8 * L)) / 4.4 - 0.25 * at(1.5 * L)
        # a wrong tempo related 3:4, 4:5 or 2:3 to the true one finds the TRUE beat at 4/3, 4/5 or 2/3 of its own
        # beat length (off-grid for a real tempo): that is how 155 was read as 124 and 124 as 165
        sc -= PEN * max(at(L * 4 / 3), at(L * 0.8), at(L * 2 / 3))
        # dance music sits around 120-145: prefer that region when two answers fit about equally
        sc *= math.exp(-0.5 * (math.log2(bpm / CENTRE) / WIDTH) ** 2)
        if sc > best_s:
            best, best_s = bpm, sc
    return float(best) if best and best_s > 0.1 else None


def beat_offset(x, bpm):
    """How many blocks ago the latest beat was: the offset where the bass rises line up best,
    folded over every beat in the window (so a missed kick or a hi-hat doesn't move it)."""
    p = 60 / bpm * SR / BLOCK
    n = len(x)
    best, best_s = 0, -1.0
    for o in range(int(p) + 1):
        idx = (n - 1 - o - np.arange(int((n - 1 - o) / p) + 1) * p).round().astype(int)
        idx = idx[idx >= 0]
        sc = float(x[idx].sum() + 0.5 * x[np.clip(idx - 1, 0, None)].sum() + 0.5 * x[np.clip(idx + 1, 0, n - 1)].sum())
        if sc > best_s:
            best, best_s = o, sc
    return best


def list_inputs():
    """Recording devices for the page: [{"id", "name", "channels"}]."""
    try:
        import soundcard as sc
        return [{"id": str(m.id), "name": m.name, "channels": int(m.channels)}
                for m in sc.all_microphones(include_loopback=False)]
    except Exception as ex:
        return [{"id": "", "name": f"(could not list inputs: {type(ex).__name__})", "channels": 0}]


class AudioInput:
    """Runs capture in a background thread. source: 'PC SOUND' | 'INPUT' | 'PHONE MIC' | None."""

    def __init__(self, detector):
        self.det = detector
        self.source = None
        self.device = None        # INPUT: device id from list_inputs
        self.channel = None       # INPUT: None = all channels mixed, 0 = input 1, 1 = input 2 ...
        self.error = ""
        self._stop = threading.Event()
        self._thread = None
        self.ring = collections.deque(maxlen=int(30 * SR / BLOCK))

    def save_recent(self, path):
        """Write the last 30 s of what the input heard to a WAV file (to check tempo detection on real sound)."""
        import wave
        if not self.ring:
            return 0.0
        x = np.concatenate(list(self.ring))
        pk = float(np.max(np.abs(x))) or 1.0
        pcm = (x / pk * 0.9 * 32767).astype(np.int16)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
        return len(x) / SR

    def set_source(self, source, device=None, channel=None):
        self.stop()
        if source == "PC MIC":
            source = "INPUT"
        self.source, self.device, self.channel = source, device, channel
        self.error = ""
        self.det.level = 0.0
        if source in ("PC SOUND", "INPUT"):
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self._thread = None

    def _run(self):
        try:
            import soundcard as sc
            if self.source == "PC SOUND":
                dev = sc.get_microphone(id=str(sc.default_speaker().name), include_loopback=True)
            elif self.device:
                dev = sc.get_microphone(id=self.device, include_loopback=False)
            else:
                dev = sc.default_microphone()
            with dev.recorder(samplerate=SR, blocksize=BLOCK) as rec:
                while not self._stop.is_set():
                    data = rec.record(numframes=BLOCK)
                    t = time.monotonic() - BLOCK / SR / 2      # middle of the block we just got
                    if data.ndim > 1:
                        ch = self.channel
                        data = data[:, ch] if ch is not None and ch < data.shape[1] else data.mean(axis=1)
                    self.det.feed_samples(data, t)
                    self.ring.append(np.asarray(data, dtype=np.float32).copy())   # last 30 s, for SAVE RECORDING
        except Exception as ex:
            self.error = f"{type(ex).__name__}: {ex}"
