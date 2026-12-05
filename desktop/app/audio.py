"""
Listens to sound and finds the kicks, so RAVE follows the music.

Sources: "PC SOUND" (whatever the PC is playing, captured directly; no mic needed),
"PC MIC" (any input device) or "PHONE MIC" (the phone page sends its level readings).
Detection is simple on purpose: bass energy jumping well above its recent average = kick.
"""
import collections
import threading
import time

import numpy as np

SR = 44100
BLOCK = 1024


class BeatDetector:
    def __init__(self, on_kick):
        self.on_kick = on_kick
        self.avg = 1e-6
        self.last = 0.0
        self.intervals = collections.deque(maxlen=16)
        self.sensitivity = 1.6          # how far above average counts as a kick (UI: SENS knob)
        self.level = 0.0                # 0..1 for the energy meter
        self.bpm = None

    def feed_bass(self, energy, now=None):
        now = now or time.monotonic()
        self.avg = 0.95 * self.avg + 0.05 * energy
        self.level = float(min(1.0, energy / (self.avg * 3 + 1e-9)))
        if energy > self.avg * self.sensitivity and now - self.last > 0.25:
            if self.last:
                dt = now - self.last
                if 0.3 < dt < 0.8:          # 75..200 BPM
                    self.intervals.append(dt)
            self.last = now
            if len(self.intervals) >= 4:
                b = 60 / float(np.median(self.intervals))
                self.bpm = round(b * 2) / 2
            self.on_kick(self.bpm)

    def feed_samples(self, mono):
        spec = np.abs(np.fft.rfft(mono * np.hanning(len(mono))))
        freqs = np.fft.rfftfreq(len(mono), 1 / SR)
        bass = float(np.sum(spec[(freqs > 40) & (freqs < 150)] ** 2))
        self.feed_bass(bass)


class AudioInput:
    """Runs capture in a background thread. source: 'PC SOUND' | 'PC MIC' | 'PHONE MIC' | None."""

    def __init__(self, detector):
        self.det = detector
        self.source = None
        self.error = ""
        self._stop = threading.Event()
        self._thread = None

    def set_source(self, source):
        self.stop()
        self.source = source
        self.error = ""
        self.det.level = 0.0
        if source in ("PC SOUND", "PC MIC"):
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
            else:
                dev = sc.default_microphone()
            with dev.recorder(samplerate=SR, blocksize=BLOCK) as rec:
                while not self._stop.is_set():
                    data = rec.record(numframes=BLOCK)
                    self.det.feed_samples(data.mean(axis=1) if data.ndim > 1 else data)
        except Exception as ex:
            self.error = f"{type(ex).__name__}: {ex}"
