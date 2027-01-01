"""What an album sounds like, element by element, for its light show (albumshow.py): measured once from the files on
this PC (numpy only, nothing leaves it). Kicks are found by album.kicks; here: snare / clap, hats, bass line, melody,
chord changes, stereo width, parts and which of them come back, build-ups and drops, and which two elements lead each
part. Everything is a guess from the mixed sound: the SET page shows it as lanes, so a wrong one can be seen."""

import base64

import numpy as np

FPS, SLOW = 100, 10                 # frames a second: fast for hits, slow (long window) for notes
LEADS = ("kick", "snare", "hat", "bass", "melody")


def _spectra(mono, sr, size, fps, a, z):
    """Power spectra of frames a..z (a frame starts at a/fps seconds)."""
    idx = (np.arange(a, z) * sr / fps).astype(int)
    pad = mono[idx[0]:idx[-1] + size]
    pad = np.concatenate([pad, np.zeros(max(0, idx[-1] - idx[0] + size - len(pad)), np.float32)])
    block = pad[(idx - idx[0])[:, None] + np.arange(size)] * np.hanning(size).astype(np.float32)
    return (np.abs(np.fft.rfft(block, axis=1)) ** 2).astype(np.float32) / size


def _flat(p):
    """0 = a few clear tones, about 0.5 = noise."""
    return np.exp(np.log(p + 1e-12).mean(axis=1)) / (p.mean(axis=1) + 1e-12)


def _loud(db):
    """The level of the loud moments around each frame (p95 of the surrounding 9 s)."""
    return np.repeat([np.percentile(db[max(0, a - 4 * FPS):a + 5 * FPS], 95) for a in range(0, len(db), FPS)], FPS)[:len(db)]


def onsets(power, rise=6.0, out=3.0, gap=0.1):
    """[(frame, strength 0..1)] of sudden hits in one band's power per 1/100 s."""
    db = 10 * np.log10(power + 1e-12)
    if len(db) < FPS:
        return []
    loud = _loud(db)
    db = np.maximum(db, loud - 30)
    before = np.lib.stride_tricks.sliding_window_view(db, 4).min(axis=1)[:-1]
    found = []
    for i in np.flatnonzero(db[4:] - before >= rise) + 4:
        peak = db[i:i + 5].max()
        if peak < loud[i] - 12 or peak < -70 or peak - np.median(db[max(0, i - FPS // 2):i + FPS // 2]) < out:
            continue
        if found and i - found[-1][0] < gap * FPS:
            if peak > found[-1][1] + 3:
                found[-1] = (int(i), peak, found[-1][2])
            continue
        found.append((int(i), peak, db[i:i + 5].max() - before[i - 4]))
    return [(i, round(float(0.5 * min(1.0, max(0.0, (p - loud[i] + 12) / 12)) + 0.5 * min(1.0, j / 18)), 2)) for i, p, j in found]


def _b64(x):
    return base64.b64encode((np.clip(x, 0, 1) * 255).astype(np.uint8).tobytes()).decode()


def unpack(s):
    return np.frombuffer(base64.b64decode(s), dtype=np.uint8) / 255 if s else np.zeros(1)


def _norm(x, lo=5, hi=97, floor=40.0):
    """dB values to 0..1 over what this album does; silence (floor dB under the loud parts) stays 0."""
    top = np.percentile(x, hi)
    bottom = max(np.percentile(x, lo), top - floor)
    return np.clip((x - bottom) / max(6.0, top - bottom), 0, 1)


def listen(mono, side, sr, tracks, kicks):
    """mono: the album; side: every 8th sample of (left - right) / 2 (its loudness is all that is needed);
    tracks: [{"start", "end"}]; kicks: [[t, strength]]."""
    n, m = int(len(mono) * FPS / sr), int(len(mono) * SLOW / sr)
    if m < 20:
        return {}
    fast = lambda hz: int(hz * 1024 / sr)
    mid, high, flat = (np.zeros(n, np.float32) for _ in range(3))
    for a in range(0, n, 2000):
        z = min(n, a + 2000)
        p = _spectra(mono, sr, 1024, FPS, a, z)
        band = p[:, fast(1000):fast(5000)]
        mid[a:z], flat[a:z] = band.sum(axis=1), _flat(band)
        high[a:z] = p[:, fast(7000):fast(16000) + 1].sum(axis=1)
    freq = np.fft.rfftfreq(8192, 1 / sr)
    low, notes, song = (freq >= 30) & (freq < 250), (freq >= 60) & (freq < 2000), (freq >= 250) & (freq < 4000)
    pc = np.round(12 * np.log2(np.maximum(freq, 1) / 440)).astype(int) % 12
    to_chroma = np.array([(pc == k) & notes for k in range(12)], np.float32)
    pitch, weight, clear, sing, tone = (np.zeros(m, np.float32) for _ in range(5))
    chroma = np.zeros((m, 12), np.float32)
    for a in range(0, m, 500):
        z = min(m, a + 500)
        p = _spectra(mono, sr, 8192, SLOW, a, z)
        lp = p[:, low]
        pitch[a:z] = np.log2(np.maximum(freq[low][lp.argmax(axis=1)], 30) / 30) / np.log2(250 / 30)
        weight[a:z] = 10 * np.log10(lp.sum(axis=1) + 1e-12)
        clear[a:z] = lp.max(axis=1) / (lp.sum(axis=1) + 1e-12)
        chroma[a:z] = np.sqrt(p) @ to_chroma.T
        sp = p[:, song]
        sing[a:z] = 10 * np.log10(sp.sum(axis=1) + 1e-12)
        tone[a:z] = np.log((sp * freq[song]).sum(axis=1) / (sp.sum(axis=1) + 1e-12) + 1)
        clear_song = np.clip((0.3 - _flat(sp)) / 0.25, 0, 1)                  # held notes, not noise
        sing[a:z] = np.where(clear_song > 0, sing[a:z] + 10 * np.log10(clear_song + 1e-3), -120)
    weight = _norm(weight)
    melody = _norm(sing, floor=24.0) if (sing > -119).any() else np.zeros(m)
    melody = np.where(sing > -119, melody, 0)
    tone = np.clip((tone - np.log(300)) / (np.log(3000) - np.log(300)), 0, 1)
    chroma /= np.linalg.norm(chroma, axis=1, keepdims=True) + 1e-9

    # a snare or clap: a noisy crack (not a note) with a good part of it in the middle (a hat is nearly all treble)
    snare = [(i, s) for i, s in onsets(mid, gap=0.12)
             if flat[i:i + 4].max() > 0.25 and mid[i:i + 5].max() > 0.12 * high[i:i + 5].max()]
    near = np.array([i for i, _ in snare] or [-FPS])
    hat = [(i, s) for i, s in onsets(high, gap=0.07) if np.abs(near - i).min() > 4]
    events = lambda xs: [[round(i / FPS, 2), s] for i, s in xs]

    secs = m // SLOW
    width = np.zeros(secs)
    if side is not None and secs:
        def rms(x, per):                                   # per second; per = samples of x in a second
            edges = (np.arange(secs + 1) * per).astype(int)
            return np.sqrt(np.add.reduceat(x[:edges[-1]] ** 2, edges[:-1]) / per)
        s, mm = rms(side, sr / 8), rms(mono, sr)
        width = np.clip(s / (mm + s + 1e-9) / 0.4, 0, 1)                      # 0 = one point, 1 = all around

    # where the chords change: the next 2 s sound in other notes than the last 2
    change, last = [], -99.0
    score = np.zeros(m)
    for i in range(4 * SLOW, m - 4 * SLOW):
        x, y = chroma[i - 4 * SLOW:i].mean(axis=0), chroma[i:i + 4 * SLOW].mean(axis=0)
        score[i] = 1 - float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-9))
    for i in range(4 * SLOW, m - 4 * SLOW):
        if score[i] > 0.06 and score[i] == score[max(0, i - 2 * SLOW):i + 2 * SLOW].max() and i / SLOW - last >= 6:
            last = i / SLOW
            change.append(round(last, 1))

    # parts: where the sound turns into something else, and which of them is an earlier one come back
    per_s = lambda x: x[:secs * SLOW].reshape(secs, SLOW, *x.shape[1:]).mean(axis=1)
    level = _norm(10 * np.log10(np.add.reduceat(mono[:secs * sr] ** 2, np.arange(secs) * sr) / sr + 1e-12))
    top = _norm(10 * np.log10(high[:secs * FPS].reshape(secs, FPS).mean(axis=1) + 1e-12))
    rate = np.histogram([k[0] for k in kicks], bins=np.arange(secs + 1))[0]
    feat = np.column_stack([per_s(chroma) * 0.7, per_s(weight), per_s(melody), level, top, np.minimum(1, rate / 2)])
    parts, seen, drops, builds = [], [], [], []
    for tr in tracks:
        a, z = int(tr["start"]), min(secs, int(round(tr["end"])))
        if z - a < 1:
            continue
        nov = np.zeros(z - a)
        for i in range(6, z - a - 5):
            nov[i] = np.linalg.norm(feat[a + max(0, i - 8):a + i].mean(axis=0) - feat[a + i:a + i + 8].mean(axis=0))
        cuts = [0]
        for i in range(8, z - a - 7):
            if nov[i] > 0.3 and nov[i] == nov[i - 5:i + 6].max() and i - cuts[-1] >= 10:
                cuts.append(i)
        cuts.append(z - a)
        for x, y in zip(cuts, cuts[1:]):
            sig = feat[a + x:a + y].mean(axis=0)
            dist = [np.linalg.norm(sig - s) for s in seen]
            if dist and min(dist) < 0.25:
                k = int(np.argmin(dist))
            else:
                k = len(seen)
                seen.append(sig)
            parts.append([a + x if x else tr["start"], a + y if y < z - a else tr["end"], k])
        # drops: the kick comes back after 4 s or more without it; a build: the top rises into it
        ks = [k[0] for k in kicks if tr["start"] <= k[0] < tr["end"]]
        for p, q in zip(ks, ks[1:]):
            if q - p >= 4 and sum(q <= k < q + 4 for k in ks) >= 4:
                drops.append(q)
                i, j = int(max(p, q - 8)), int(q)
                if j - i >= 4 and top[(i + j) // 2:j].mean() + level[(i + j) // 2:j].mean() > \
                        top[i:(i + j) // 2].mean() + level[i:(i + j) // 2].mean() + 0.1:
                    builds.append([i, q])

    count = lambda ev, x, y: [s for t, s in ev if x <= t < y]
    for part in parts:
        x, y = part[0], part[1]
        span, i, j = max(1.0, y - x), int(x * SLOW), max(int(x * SLOW) + 1, int(y * SLOW))
        hits = lambda ev, full: (min(1.0, len(count(ev, x, y)) / span / full) * float(np.mean(count(ev, x, y))) if count(ev, x, y) else 0.0)
        score = {"kick": hits(kicks, 1.0) * 1.3, "snare": hits(events(snare), 0.5), "hat": hits(events(hat), 2.5) * 0.8,
                 "bass": float((weight[i:j] * (clear[i:j] > 0.15)).mean()) * 0.6,
                 "melody": float(melody[i:j].mean()) * 0.9}
        part.append([k for k in sorted(score, key=score.get, reverse=True) if score[k] > 0.15][:2])
    return {"snare": events(snare), "hat": events(hat), "pitch": _b64(pitch), "weight": _b64(weight), "melody": _b64(melody),
            "tone": _b64(tone), "width": [round(float(w), 2) for w in width], "change": change,
            "parts": [[round(float(a), 2), round(float(b), 2), k, lead] for a, b, k, lead in parts], "drops": drops,
            "builds": builds}
