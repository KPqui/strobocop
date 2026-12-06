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

    def feed_bass(self, energy, now=None):
        now = now or time.monotonic()
        le = math.log10(energy + 1e-12)
        rise = 0.0 if self.prev is None else max(0.0, le - self.prev)
        self.prev = le
        self.peak = max(le, self.peak - 0.002)
        db = 10 * (le - self.ref) + self.gain_db              # bass level in dB below full scale, after GAIN
        self.level = float(max(0.0, min(1.0, (db + 60) / 60)))   # meter: -60 dB empty .. 0 dB full
        gate = db > -45                                        # too quiet = no kicks (noise, room hum)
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
                if len(self.intervals) >= 6:
                    med = float(np.median(self.intervals))
                    close = [x for x in self.intervals if abs(x - med) < med * 0.04]
                    if len(close) >= len(self.intervals) * 0.6:      # steady enough to trust
                        b = 60 / (sum(close) / len(close))
                        while b < 100:
                            b *= 2
                        self.bpm = round(b * 2) / 2
                self.on_kick(self.bpm, now)
        f.append(rise)

    def feed_samples(self, mono, now=None):
        spec = np.abs(np.fft.rfft(mono * np.hanning(len(mono))))
        freqs = np.fft.rfftfreq(len(mono), 1 / SR)
        self.feed_bass(float(np.sum(spec[(freqs > 40) & (freqs < 150)] ** 2)), now)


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
        except Exception as ex:
            self.error = f"{type(ex).__name__}: {ex}"
