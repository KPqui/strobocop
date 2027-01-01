"""ALBUM SHOW, part 1: a folder of audio files becomes one recording for SET MODE plus its map (beats, energy, hits).
A continuous mix is split into its tracks
at the "start" ("4:05") each track has in lightshow.json, or where this PC finds the single tracks in it (they may lie
in the same folder as the mix, or in a subfolder "tracks"). Runs on this PC; nothing leaves it. Output in DATA/albums/<name>/: album.wav (gapless, exact seeking), strobocop.json and,
if the folder holds one, lightshow.json (colours and movements per track, see albumshow.py)."""

import base64
import json
import re
import shutil
from pathlib import Path

import numpy as np

import ears

AUDIO = (".flac", ".wav", ".aif", ".aiff", ".mp3", ".ogg")
FPS = 100                       # analysis frames a second
WIN = 2048


def tracks_in(folder):
    """The audio files of a folder in playing order (1, 2 ... 10, not 1, 10, 2)."""
    files = [p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in AUDIO]
    return sorted(files, key=lambda p: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", p.name.lower())])


def title_of(path):
    return re.sub(r"^[\s\d._-]+", "", path.stem).strip() or path.stem


def mix_marks(folder):
    """[(seconds, title)] of a continuous mix, from the "start" of every track in lightshow.json; [] without."""
    try:
        rows = json.loads((Path(folder) / "lightshow.json").read_text(encoding="utf-8"))["tracks"]
        marks = []
        for k, r in enumerate(rows):
            at = 0.0
            for part in str(r["start"]).split(":"):
                at = at * 60 + float(part)
            marks.append((at, str(r.get("title") or r.get("match") or f"Part {k + 1}")))
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return marks if marks == sorted(marks) else []


def fingerprint(mono, sr):
    """10 values a second in 12 frequency bands: enough to find a piece of a track inside a mix."""
    hop, win = sr / 10, 4096
    n = max(1, int(len(mono) / hop))
    pad = np.concatenate([mono, np.zeros(win, np.float32)])
    freq = np.fft.rfftfreq(win, 1 / sr)
    edges = np.geomspace(40, min(8000, sr / 2 - 1), 13)
    bands = [(freq >= a) & (freq < b) for a, b in zip(edges, edges[1:])]
    out = np.zeros((n, len(bands)), np.float32)
    for a in range(0, n, 500):
        at = (np.arange(a, min(n, a + 500)) * hop).astype(int)
        mag = np.abs(np.fft.rfft(pad[at[:, None] + np.arange(win)] * np.hanning(win), axis=1))
        out[a:a + len(at)] = np.log1p(np.stack([mag[:, b].sum(axis=1) for b in bands], axis=1))
    return out


def where(mix, piece):
    """(position in mix, likeness -1..1) of the best match of a piece, both fingerprints."""
    m, n = len(piece), len(mix)
    if m < 50 or m > n:
        return 0, 0.0
    p = piece - piece.mean(axis=0)
    size = 2 ** int(np.ceil(np.log2(n + m)))
    num = np.fft.irfft(np.fft.rfft(mix, size, axis=0) * np.conj(np.fft.rfft(p, size, axis=0)), size, axis=0)[:n - m + 1].sum(axis=1)
    run = lambda x: np.concatenate([np.zeros((1, x.shape[1])), np.cumsum(x, axis=0, dtype=np.float64)])
    s1, s2 = run(mix), run(mix.astype(np.float64) ** 2)
    var = ((s2[m:] - s2[:-m]) - (s1[m:] - s1[:-m]) ** 2 / m).sum(axis=1)
    like = num / np.sqrt(np.maximum(var, 1e-9) * max(1e-9, float((p ** 2).sum())))
    k = int(np.argmax(like))
    return k, float(like[k])


def find_in_mix(singles, mono, sr, say):
    """[(seconds, title)] where each single track starts in the mix; [] unless every one is found, in this order."""
    import soundfile as sf
    mix, marks = fingerprint(mono, sr), []
    for p in singles:
        say(f"Looking for {title_of(p)} in the mix")
        x, rate = sf.read(str(p), dtype="float32", always_2d=True)
        f = fingerprint(x.mean(axis=1), rate)
        a = max(0, len(f) // 2 - 300)                      # a minute from the middle: the ends are blended away
        k, like = where(mix, f[a:a + 600])
        if like < 0.5:
            say(f"{title_of(p)}: not found in the mix")
            return []
        marks.append((max(0.0, (k - a) / 10), title_of(p)))
    return sorted(marks)                                   # in the order they play, whatever the files are called


def split_off_mix(files):
    """A folder holding a continuous mix next to its own single tracks: ([the mix], [the singles]); else (files, [])."""
    import soundfile as sf
    if len(files) < 3:
        return files, []
    secs = [sf.info(str(p)).duration for p in files]
    k = max(range(len(files)), key=secs.__getitem__)
    others = secs[:k] + secs[k + 1:]
    if secs[k] >= 2 * max(others) and 0.6 * sum(others) <= secs[k] <= 1.1 * sum(others):
        return [files[k]], files[:k] + files[k + 1:]
    return files, []


def features(mono, sr):
    """Per 1/100 s: loudness, bass loudness, brightness (Hz) and how much new sound starts (onset)."""
    hop = sr / FPS
    n = max(1, int(len(mono) / hop))
    pad = np.concatenate([mono, np.zeros(WIN, np.float32)])
    freq = np.fft.rfftfreq(WIN, 1 / sr)
    low_bins, win = freq < 150, np.hanning(WIN).astype(np.float32)
    rms, low, cen, flux = (np.zeros(n, np.float32) for _ in range(4))
    prev = None
    for a in range(0, n, 2000):
        idx = (np.arange(a, min(n, a + 2000)) * hop).astype(int)
        block = pad[idx[:, None] + np.arange(WIN)] * win
        mag = np.abs(np.fft.rfft(block, axis=1)).astype(np.float32)
        z = a + len(idx)
        rms[a:z] = np.sqrt((block ** 2).mean(axis=1))
        low[a:z] = np.sqrt((mag[:, low_bins] ** 2).sum(axis=1)) / WIN
        cen[a:z] = (mag * freq).sum(axis=1) / (mag.sum(axis=1) + 1e-9)
        lg = np.log1p(20 * mag)
        d = np.diff(np.vstack([lg[:1] if prev is None else prev, lg]), axis=0)
        flux[a:z] = np.clip(d, 0, None).mean(axis=1)
        prev = lg[-1:]
    return rms, low, cen, flux


def tempo(flux, low, sr=44100):
    """(beat times in seconds, how sure 0..1) of one track; ([], 0) when there is no pulse. A coarse tempo first, then the
    beats are locked onto the hits all along the track (a grid from one number drifts by a quarter second)."""
    x = flux - flux.mean()
    n = len(x)
    if n < 20 * FPS or not np.any(x):
        return [], 0.0
    f = np.fft.rfft(x, 2 * n)
    ac = np.fft.irfft(f * np.conj(f))[:n]
    best, per, strength = 0.0, 0.0, 0.0
    for bpm in np.arange(60.0, 170.0, 0.25):
        p = FPS * 60 / bpm
        at = [ac[int(round(p * k))] for k in (1, 2, 4) if p * k < n - 1]
        s = float(np.mean(at)) / float(ac[0])
        w = s * np.exp(-0.5 * (np.log2(bpm / 100) / 0.7) ** 2)          # two answers alike: the calmer middle wins
        if w > best:
            best, per, strength = w, p, s
    if not per or strength < 0.04:
        return [], 0.0
    # where the beat sits, window by window: how far the hits are from a grid of that period (an angle), kick first
    kick = np.clip(np.diff(low, prepend=low[:1]), 0, None)
    hits = flux / (flux.std() + 1e-9) + 2 * kick / (kick.std() + 1e-9)
    hits = np.clip(hits - np.median(hits), 0, None)
    size = int(max(8 * per, 6 * FPS))
    turn, w = np.exp(-2j * np.pi * np.arange(n) / per), np.hanning(size)
    starts = range(0, max(1, n - size + 1), max(1, size // 4))
    z = np.array([np.sum(hits[a:a + size] * w[:n - a] * turn[a:a + size]) for a in starts])
    at = np.array([a + min(size, n - a) / 2 for a in starts])
    ok = np.abs(z) > 0.35 * np.median(np.abs(z))                        # a break has no say: its beats are carried over
    angle = np.unwrap(np.angle(z[ok]))
    k = np.arange(-1, int(n / per) + 2)
    beats = per * (k - np.interp(per * k, at[ok], angle) / (2 * np.pi))
    beats = per * (k - np.interp(beats, at[ok], angle) / (2 * np.pi))
    beats = beats[(beats >= 0) & (beats < n - 1)]
    bar = max(range(4), key=lambda j: float(low[beats[j::4].astype(int)].sum()))
    late = WIN / 2 / sr                                                 # a hit shows when it reaches the window's middle
    return [round(float(b) / FPS + late, 3) for b in beats[bar:]], min(1.0, max(0.0, (strength - 0.04) / 0.2))


def sections(level, start):
    """[start, end, label, energy] of one track from its loudness per second: quieter stretches are "break"."""
    step, mid = 8, float(np.median(level))
    out = []
    for a in range(0, len(level), step):
        e = float(np.mean(level[a:a + step]))
        lab = "break" if e < mid - 0.12 else "groove"
        if out and out[-1][2] == lab:
            out[-1][1] = start + min(len(level), a + step)
            out[-1][3] = (out[-1][3] + e) / 2
        else:
            out.append([start + a, start + min(len(level), a + step), lab, e])
    return out


def _norm(x, lo=5, hi=99):
    a, b = np.percentile(x, lo), np.percentile(x, hi)
    return np.clip((x - a) / max(1e-9, b - a), 0, 1)


def stops(rms):
    """[[stopped, sound again]] in seconds: loud music breaking off at once, with nothing after it for most of a second."""
    db = 20 * np.log10(np.asarray(rms) + 1e-6)
    out, back, w = [], 3 * FPS, FPS * 3 // 20
    if len(db) <= back:
        return out
    recent = np.lib.stride_tricks.sliding_window_view(db, w).max(axis=1)[:-1]      # loudest of the 0.15 s before
    for i in np.flatnonzero(db[w:] < recent - 12) + w:
        if i < back:
            continue
        before = float(np.median(db[i - 3 * FPS:i]))           # what had been playing, not one lone hit
        after = db[i + FPS // 10:i + FPS * 7 // 10].max(initial=-120)
        if before < -45 or recent[i - w] < before - 6 or after > before - 18:
            continue
        heard = np.flatnonzero(db[i + FPS * 7 // 10:i + 6 * FPS] > before - 24)
        back = i + FPS * 7 // 10 + int(heard[0]) if len(heard) else i + 6 * FPS
        if not len(heard) and back >= len(db):
            back = len(db) + 10 * FPS                          # the end: nothing comes back
        out.append([round(int(i) / FPS, 2), round(int(back) / FPS, 2)])
    return out


def kicks(mono, sr):
    """[[seconds, strength 0..1]] of the low thumps: kick drums and bass hits, whatever the tempo grid says."""
    low, pad, size = np.zeros(len(mono), np.float32), sr // 10, 4 * sr
    for a in range(0, len(mono), size):                        # only what is under 150 Hz
        lead = min(a, pad)
        x = mono[a - lead:a + size + pad]
        f = np.fft.rfft(x)
        edge = np.clip((200 - np.arange(len(f)) * sr / len(x)) / 100, 0, 1)      # a soft edge: a hard one rings ahead of a hit
        f *= (1 - np.cos(np.pi * edge)) / 2
        low[a:a + size] = np.fft.irfft(f, len(x))[lead:lead + len(low[a:a + size])]
    n = int(len(mono) * FPS / sr)
    if n < 2 * FPS:
        return []
    edges = (np.arange(n + 1) * sr / FPS).astype(int)
    power = np.add.reduceat(low[:edges[-1]] ** 2, edges[:-1]) / (sr / FPS)
    power = np.convolve(power, np.ones(3) / 3)[:n]             # the last 30 ms: one whole wave of a deep note
    db = 10 * np.log10(power + 1e-12)
    loud = [np.percentile(db[max(0, a - 4 * FPS):a + 5 * FPS], 95) for a in range(0, n, FPS)]      # of those seconds
    db = np.maximum(db, np.repeat(loud, FPS)[:n] - 30)         # 30 dB under the loud hits is silence, not a rise
    onset = np.clip(np.diff(db, prepend=db[0]), 0, None)
    regular = []                                                # per second: does the low end repeat, as a beat does?
    for a in range(0, n, FPS):
        x = onset[max(0, a - 3 * FPS):a + 4 * FPS]
        x = x - x.mean()
        f = np.fft.rfft(x, 2 * len(x))
        ac = np.fft.irfft(f * np.conj(f))[:len(x)]
        regular.append(float(ac[FPS * 3 // 10:FPS * 12 // 10].max(initial=0) / (ac[0] + 1e-9)))
    found = []
    for i in range(6, n):
        if db[i] - db[i - 6:i].min() < 6:
            continue
        peak, jump = db[i:i + 8].max(), db[i:i + 8].max() - db[i - 6:i].min()
        if peak < loud[i // FPS] - 10 or peak < -45:            # a small bump in the quiet is no thump
            continue
        out_of = peak - np.median(db[max(0, i - FPS // 2):i + FPS // 2])      # how far it stands out of what surrounds it
        if not (out_of >= 10 or out_of >= 2 and regular[i // FPS] >= 0.2):    # one big boom, or a thump that repeats
            continue
        gap, louder = (i - found[-1][0], peak - found[-1][1]) if found else (n, 0.0)
        if gap < FPS * 35 // 100 and louder < -3:               # a quieter bump in a hit's shadow: its tail, a bass note
            continue
        if gap < FPS * 18 // 100:
            if louder > 3:                                      # ... and the real hit right after a quiet bump
                found[-1] = (i, peak, jump)
            continue
        found.append((i, peak, jump))
    out, at = [], np.array([f[0] for f in found])
    top = np.array([f[1] for f in found])
    for i, peak, jump in found:                                  # the kick, not the quieter bass notes between
        near = top[np.searchsorted(at, i - 4 * FPS):np.searchsorted(at, i + 4 * FPS)]
        if peak < np.percentile(near, 75) - 6:
            continue
        s = 0.5 * min(1.0, (peak - loud[i // FPS] + 10) / 10) + 0.5 * min(1.0, jump / 18)
        out.append([round(i / FPS, 2), round(float(s), 2)])
    return out


def unheard(map_path):
    """The map of an album added by an older version, which has yet to be listened to fully; None if it was."""
    night = json.loads(Path(map_path).read_text(encoding="utf-8"))
    done = "kicks" in night and "ears" in night
    return None if done or not (Path(map_path).parent / "album.wav").exists() else night


def add_missing(map_path):
    """An album added by an older version is listened to again, from its own copy."""
    import soundfile as sf
    night = unheard(map_path)
    if not night:
        return
    wav = Path(map_path).parent / "album.wav"
    sr = sf.info(str(wav)).samplerate
    mono, side = [], []
    for x in sf.blocks(str(wav), blocksize=1 << 20, dtype="float32", always_2d=True):
        mono.append(x.mean(axis=1))
        side.append((x[::8, 0] - x[::8, -1]) / 2)
    mono, side = np.concatenate(mono), np.concatenate(side)
    night["kicks"] = kicks(mono, sr)
    night["ears"] = ears.listen(mono, side, sr, night["tracks"], night["kicks"])
    Path(map_path).write_text(json.dumps(night), encoding="utf-8")


def level_of(files):
    """(highest level in the files, where 1.0 is full; places where the file itself is already flat at full level)."""
    import soundfile as sf
    peak, flat = 0.0, 0
    for p in files:
        for x in sf.blocks(str(p), blocksize=65536, dtype="float32", always_2d=True):
            peak = max(peak, float(np.abs(x).max(initial=0)))
            rail = (np.abs(x[1:-1]) >= 0.999) & (x[1:-1] == x[:-2]) & (x[1:-1] == x[2:])
            flat += int((rail[1:] & ~rail[:-1]).sum())
    return peak, flat


def build(folder, out_root, say=print):
    """Analyse a folder; returns the folder of the finished album in out_root. say(text) reports progress.
    A folder with a continuous mix and its single tracks gives two albums: the mix, and "<name> singles"."""
    folder = Path(folder)
    files = tracks_in(folder)
    if not files:
        raise ValueError("no audio files (FLAC, WAV, MP3 ...) in that folder")
    files, singles = split_off_mix(files)
    if len(files) == 1 and not singles and (folder / "tracks").is_dir():
        singles = tracks_in(folder / "tracks")
    name = folder.name.strip() or "album"
    out = Path(out_root) / (re.sub(r"[^\w .-]+", "_", name)[:60].strip(" .") or "album")
    if out.resolve() == folder.resolve():                  # the sources were put where the copies go: keep them apart
        out = out.with_name(out.name + " show")
    titles = render(files, out, name, folder, singles, say)
    if singles and len(files) == 1:
        by_title = {title_of(p): p for p in singles}
        order = [by_title[t] for t in titles if t in by_title]             # as they come in the mix
        render(order if len(order) == len(singles) else singles, out.with_name(out.name + " singles"),
               name + " singles", folder, [], say)
    return out


def render(files, out, name, folder, singles, say):
    """One album: the gapless copy and its map in out. Returns the titles of its parts in playing order."""
    import soundfile as sf
    out.mkdir(parents=True, exist_ok=True)
    peak, flat = level_of(files)
    gain = 0.97 / peak if peak > 0.999 else 1.0             # a hot 32-bit file would be cut off at full level
    deep = any(sf.info(str(p)).subtype in ("PCM_24", "PCM_32", "FLOAT", "DOUBLE") for p in files)
    sr = sf.info(str(files[0])).samplerate
    mono, side, spans, t = [], [], [], 0                    # t in samples
    with sf.SoundFile(str(out / "album.wav"), "w", samplerate=sr, channels=2, subtype="PCM_24" if deep else "PCM_16") as wav:
        for k, p in enumerate(files):
            say(f"Listening to {k + 1} of {len(files)}: {title_of(p)}")
            x, rate = sf.read(str(p), dtype="float32", always_2d=True)
            x = x[:, :2] if x.shape[1] > 1 else np.repeat(x, 2, axis=1)
            if rate != sr:
                at = np.arange(int(len(x) * sr / rate)) * rate / sr
                x = np.stack([np.interp(at, np.arange(len(x)), x[:, c]) for c in (0, 1)], axis=1).astype(np.float32)
            if gain != 1.0:
                x = x * np.float32(gain)
            wav.write(x)                                    # every sample, so one track runs into the next
            mono.append(x.mean(axis=1))
            side.append((x[::8, 0] - x[::8, 1]) / 2)
            spans.append((title_of(p), t, t + len(x)))
            t += len(x)
    mono, side = np.concatenate(mono), np.concatenate(side)
    if len(files) == 1:
        marks = mix_marks(folder)
        if not marks and singles:
            marks = find_in_mix(singles, mono, sr, say)
        marks = [m for m in marks if m[0] * sr < len(mono) - 10 * sr]
        if marks:
            cuts = [0] + [int(round(at * sr)) for at, _ in marks[1:]] + [len(mono)]
            spans = [(m[1], a, z) for m, a, z in zip(marks, cuts, cuts[1:])]
    say("Putting the album together")
    tracks, parts = [], []
    for title, a, z in spans:                                # analysis frames on one clock for the whole album
        f0, f1 = int(round(a * FPS / sr)), int(round(z * FPS / sr))
        parts.append(features(mono[int(f0 * sr / FPS):int(f1 * sr / FPS)], sr))
        tracks.append({"n": len(tracks) + 1, "title": title, "artist": "", "start": round(a / sr, 3), "end": round(z / sr, 3)})
    rms, low, cen, flux = (np.concatenate([p[i] for p in parts]) for i in range(4))
    sec = max(1, len(rms) // FPS)
    per_s = lambda x: x[:sec * FPS].reshape(sec, FPS).mean(axis=1) if len(x) >= FPS else x[:1]
    level = _norm(20 * np.log10(per_s(rms) + 1e-6), 2, 99)
    bass = _norm(20 * np.log10(per_s(low) + 1e-6), 2, 99)
    bright = _norm(np.log(per_s(cen) + 1.0), 5, 95)
    five = len(flux) // 5
    on20 = _norm(flux[:five * 5].reshape(five, 5).max(axis=1), 30, 99.5)
    lo20 = _norm(low[:five * 5].reshape(five, 5).max(axis=1), 5, 99.5)
    b64 = lambda x: base64.b64encode((x * 255).astype(np.uint8).tobytes()).decode()
    beats, secs = [], []
    for tr, (r, lw, _, fl) in zip(tracks, parts):
        bt, sure = tempo(fl, lw, sr)
        beats.append({"track": tr["n"], "beats": [round(tr["start"] + b, 3) for b in bt], "downbeat_first_index": 0,
                      "sure": round(sure, 2)})
        a, z = int(tr["start"]), max(int(tr["start"]) + 1, min(len(level), int(tr["end"])))
        for s0, s1, lab, e in sections(level[a:z], tr["start"]):
            secs.append({"start": round(s0, 2), "end": round(min(s1, tr["end"]), 2), "label": lab, "energy": round(e, 3),
                         "bars": max(1, int((s1 - s0) / 2.4))})
    say("Listening for drums, bass, melody and parts")
    thumps = kicks(mono, sr)
    note, cuts_ = [], stops(rms)
    if cuts_:
        note.append(f"Found {len(cuts_)} sudden stop{'s' if len(cuts_) > 1 else ''}: the light cuts with the music.")
    if gain != 1.0:
        note.append(f"Your file goes above full level: this copy is {-20 * np.log10(gain):.1f} dB quieter so nothing clips.")
    if flat:
        note.append(f"The file itself is already flat at full level in {flat} places.")
    night = {"format": "strobocop-night", "album": name, "recording": name, "duration_s": round(t / sr, 2), "tracks": tracks,
             "beats": beats, "sections": secs, "mixes": [], "note": " ".join(note), "stops": cuts_, "kicks": thumps,
             "ears": ears.listen(mono, side, sr, tracks, thumps),
             "energy": {"t0": 0, "level": level.round(3).tolist(), "low": bass.round(3).tolist(), "bright": bright.round(3).tolist()},
             "sync": {"rate_hz": 20, "onset": b64(on20), "low": b64(lo20)}}
    (out / "strobocop.json").write_text(json.dumps(night), encoding="utf-8")
    if (folder / "lightshow.json").exists():
        shutil.copy(folder / "lightshow.json", out / "lightshow.json")
    return [tr["title"] for tr in tracks]
