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


def tempo(flux, low):
    """(beat times, how sure 0..1) of one track, assuming a steady tempo; ([], 0) when there is no pulse."""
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
    grid = np.arange(0, n - 1, per)
    off = max(range(int(per) + 1), key=lambda o: float(flux[np.clip((grid + o).astype(int), 0, n - 1)].sum()))
    beats = (grid + off)[(grid + off) < n]
    bar = max(range(4), key=lambda k: float(low[beats[k::4].astype(int)].sum()))
    return [round(float(b) / FPS, 3) for b in beats[bar:]], min(1.0, max(0.0, (strength - 0.04) / 0.2))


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


def build(folder, out_root, say=print):
    """Analyse a folder; returns the folder of the finished album in out_root. say(text) reports progress."""
    import soundfile as sf
    folder = Path(folder)
    files = tracks_in(folder)
    if not files:
        raise ValueError("no audio files (FLAC, WAV, MP3 ...) in that folder")
    files, singles = split_off_mix(files)
    name = folder.name.strip() or "album"
    out = Path(out_root) / (re.sub(r"[^\w .-]+", "_", name)[:60].strip(" .") or "album")
    if out.resolve() == folder.resolve():                  # the sources were put where the copies go: keep them apart
        out = out.with_name(out.name + " show")
    out.mkdir(parents=True, exist_ok=True)
    first = sf.info(str(files[0]))
    sr = first.samplerate
    parts, tracks, t = [], [], 0.0
    with sf.SoundFile(str(out / "album.wav"), "w", samplerate=sr, channels=2,
                      subtype="PCM_24" if first.subtype == "PCM_24" else "PCM_16") as wav:     # as good as the source
        for k, p in enumerate(files):
            say(f"Listening to track {k + 1} of {len(files)}: {title_of(p)}")
            x, rate = sf.read(str(p), dtype="float32", always_2d=True)
            x = x[:, :2] if x.shape[1] > 1 else np.repeat(x, 2, axis=1)
            if rate != sr:
                at = np.arange(int(len(x) * sr / rate)) * rate / sr
                x = np.stack([np.interp(at, np.arange(len(x)), x[:, c]) for c in (0, 1)], axis=1).astype(np.float32)
            x = x[:len(x) // (sr // FPS) * (sr // FPS)]       # whole analysis frames: the clock can't drift
            wav.write(x)
            marks = []
            if len(files) == 1:
                marks = mix_marks(folder)
                if not singles and (folder / "tracks").is_dir():
                    singles = tracks_in(folder / "tracks")
                if not marks and singles:
                    marks = find_in_mix(singles, x.mean(axis=1), sr, say)
                marks = [m for m in marks if m[0] * sr < len(x) - 10 * sr]
            cuts = [0] + [int(round(a * sr)) for a, _ in marks[1:]] + [len(x)]
            names = [m[1] for m in marks] or [title_of(p)]
            for name_, a, z in zip(names, cuts, cuts[1:]):
                parts.append(features(x[a:z].mean(axis=1), sr))
                dur = (z - a) / sr
                tracks.append({"n": len(tracks) + 1, "title": name_, "artist": "", "start": round(t, 3), "end": round(t + dur, 3)})
                t += dur
    say("Putting the album together")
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
    beats, secs, pos = [], [], 0
    for tr, (r, lw, _, fl) in zip(tracks, parts):
        bt, sure = tempo(fl, lw)
        beats.append({"track": tr["n"], "beats": [round(tr["start"] + b, 3) for b in bt], "downbeat_first_index": 0,
                      "sure": round(sure, 2)})
        a, z = int(tr["start"]), max(int(tr["start"]) + 1, min(len(level), int(tr["end"])))
        for s0, s1, lab, e in sections(level[a:z], tr["start"]):
            secs.append({"start": round(s0, 2), "end": round(min(s1, tr["end"]), 2), "label": lab, "energy": round(e, 3),
                         "bars": max(1, int((s1 - s0) / 2.4))})
    night = {"format": "strobocop-night", "album": name, "recording": name, "duration_s": round(t, 2), "tracks": tracks,
             "beats": beats, "sections": secs, "mixes": [],
             "energy": {"t0": 0, "level": level.round(3).tolist(), "low": bass.round(3).tolist(), "bright": bright.round(3).tolist()},
             "sync": {"rate_hz": 20, "onset": b64(on20), "low": b64(lo20)}}
    (out / "strobocop.json").write_text(json.dumps(night), encoding="utf-8")
    if (folder / "lightshow.json").exists():
        shutil.copy(folder / "lightshow.json", out / "lightshow.json")
    return out
