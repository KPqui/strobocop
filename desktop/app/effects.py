"""
RAVE effect engine, built the way lighting desks (grandMA, ChamSys, Hog) build effects:
every look is a waveform running on the beat clock, spread across the lamps of a group by
PHASE, with WIDTH (how long a hit lasts), WINGS (mirror from the centre) and BLOCKS (lamps
that move together). Colours are not part of an effect: they come from a PALETTE, so any
movement can be reused with any colours. Layers are stacked HTP (highest level wins), like a desk.
"""
import math

FORMS = ["BUMP", "PULSE", "SINE", "RAMP UP", "RANDOM", "HOLD"]
COLOUR_MODES = ["ALL", "SPREAD", "FADE", "STEP ON HIT"]
DIRS = ["FWD", "REV", "BOUNCE"]
RATES = [0.25, 0.5, 1, 2, 4, 8, 16, 32]
RATE_LABELS = ["1/16", "1/8", "1/4", "1/2", "1 BAR", "2 BARS", "4 BARS", "8 BARS"]
COLOUR_RATES = [0, 1, 4, 8, 16, 32]
COLOUR_RATE_LABELS = ["FIXED", "BEAT", "BAR", "2 BARS", "4 BARS", "8 BARS"]

PALETTES = [
    {"name": "ICE", "colours": ["#00E5FF", "#FFFFFF"]},
    {"name": "MIAMI", "colours": ["#FF2E88", "#35E0FF"]},
    {"name": "ACID", "colours": ["#9DFF3A", "#FF00C8"]},
    {"name": "INFERNO", "colours": ["#FF2000", "#FF7A00", "#FFB000"]},
    {"name": "UV", "colours": ["#5A00FF", "#FF00C8"]},
    {"name": "CLUB RED", "colours": ["#FF0000", "#FF0040"]},
    {"name": "DEEP SEA", "colours": ["#0033FF", "#00E5FF", "#7A00FF"]},
    {"name": "GOLD", "colours": ["#FFB000", "#FFF1D0"]},
    {"name": "RGB", "colours": ["#FF0000", "#00FF00", "#0000FF"]},
    {"name": "WHITE", "colours": ["#FFFFFF"]},
]


def layer(**kw):
    base = {"on": True, "group": "ALL", "form": "BUMP", "rate": 1, "width": 50, "phase": 0, "offset": 0.0,
            "dir": "FWD", "wings": False, "odd_even": False, "blocks": 1, "per_lamp": False, "level": 100, "base": 0,
            "colour_mode": "ALL", "colour_rate": 16, "colour_slot": 0}
    base.update(kw)
    return base


# Ten looks to test with: hits, smooth movement and combinations. Each says where it comes from.
PRESETS = [
    {"name": "KICK BUMP", "kind": "HIT", "note": "Four-on-the-floor bump: every lamp hits on the kick and falls off. The standard house/techno base look.",
     "layers": [layer(form="BUMP", rate=1, width=55, base=4, colour_rate=16)]},
    {"name": "PING PONG", "kind": "HIT", "note": "Step chase on 8ths that bounces end to end (a desk 'bounce' chase).",
     "layers": [layer(form="PULSE", rate=0.5, per_lamp=True, phase=360, width=90, dir="BOUNCE", colour_rate=16)]},
    {"name": "ODD / EVEN", "kind": "HIT", "note": "Classic A/B alternate: odd and even lamps swap on every beat, in two colours that swap each bar.",
     "layers": [layer(form="PULSE", rate=2, phase=180, odd_even=True, width=48, colour_mode="SPREAD", colour_rate=4)]},
    {"name": "OFFBEAT", "kind": "HIT", "note": "Stab on the 'and' between kicks, where the open hi-hat sits, over a dim wash.",
     "layers": [layer(form="BUMP", rate=1, offset=0.5, width=35, base=12, colour_rate=32)]},
    {"name": "CLAP 2 & 4", "kind": "COMBO", "note": "Short strobe-like hit on the clap/snare (beats 2 and 4) over a slow colour drift.",
     "layers": [layer(form="SINE", rate=16, phase=120, base=15, level=45, colour_mode="FADE", colour_rate=16),
                layer(form="PULSE", rate=2, offset=1, width=10, colour_slot=1, colour_rate=0)]},
    {"name": "CENTRE OUT", "kind": "HIT", "note": "Fan from the middle: the centre hits on the beat, the outside lamps half a beat later (wings).",
     "layers": [layer(form="BUMP", rate=1, wings=True, phase=180, width=60, colour_mode="STEP ON HIT", colour_rate=0)]},
    {"name": "COLOUR WAVE", "kind": "SMOOTH", "note": "A slow sine wave rolling across the lamps, colours crossfading through the palette.",
     "layers": [layer(form="SINE", rate=8, phase=360, base=35, colour_mode="FADE", colour_rate=8)]},
    {"name": "BREATHE", "kind": "SMOOTH", "note": "All lamps breathe together over 4 bars: for breakdowns and intros.",
     "layers": [layer(form="SINE", rate=16, base=18, colour_mode="FADE", colour_rate=32)]},
    {"name": "WASH + SPARKLE", "kind": "COMBO", "note": "Soft colour wash with random 16th-note sparkles on top (a 'random' effect over a base).",
     "layers": [layer(form="SINE", rate=8, phase=240, base=30, level=55, colour_mode="FADE", colour_rate=16),
                layer(form="RANDOM", rate=0.25, width=22, colour_slot=1, colour_rate=0)]},
    {"name": "WAVE + KICK", "kind": "COMBO", "note": "Rolling colour wave with the kick punching through in the second colour: the main-room look.",
     "layers": [layer(form="SINE", rate=8, phase=360, base=25, level=55, colour_mode="FADE", colour_rate=8),
                layer(form="BUMP", rate=1, width=40, colour_slot=1, colour_rate=0)]},
]


def hex_rgb(h):
    h = (h or "#000000").lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _hash(a, b):
    x = (a * 73856093) ^ (b * 19349663) ^ 0x5bd1e995
    x = (x ^ (x >> 13)) * 0x5bd1e995 & 0xFFFFFFFF
    return ((x ^ (x >> 15)) & 0xFFFF) / 0xFFFF


def _smooth(u):
    return u * u * (3 - 2 * u)


def layer_values(ly, ids, beat, colours):
    """{fixture_id: (level 0..1, (r, g, b))} for one layer at beat position `beat`."""
    n = len(ids)
    if not n or not ly.get("on", True):
        return {}
    blocks = max(1, int(ly.get("blocks", 1)))
    cnt = math.ceil(n / blocks)
    wings = ly.get("wings")
    if wings:
        cnt_w = math.ceil(cnt / 2)
    rate = float(ly.get("rate", 1)) or 1
    width = max(0.01, ly.get("width", 50) / 100)
    if ly.get("per_lamp"):
        steps = cnt_w if wings else cnt
        if ly.get("dir") == "BOUNCE" and steps > 1:
            steps = 2 * steps - 2
        rate *= steps
        width /= steps
    spread = ly.get("phase", 0) / 360
    off = float(ly.get("offset", 0))
    lvl, base = ly.get("level", 100) / 100, ly.get("base", 0) / 100
    cols = [hex_rgb(c) for c in colours] or [(255, 255, 255)]
    k0 = int(ly.get("colour_slot", 0))
    cols = cols[k0 % len(cols):] + cols[:k0 % len(cols)]
    crate = float(ly.get("colour_rate", 0))
    t = (beat - off) / rate                  # group clock, in cycles
    out = {}
    for i, fid in enumerate(ids):
        idx = i // blocks
        if ly.get("odd_even"):               # A/B: every other lamp is one phase step later
            pos = float(idx % 2)
        elif wings:                          # mirror: centre first, outsides last
            c = (cnt - 1) / 2
            pos = abs(idx - c) / max(1e-9, cnt / 2)
        else:
            pos = idx / cnt
        d = ly.get("dir", "FWD")
        if d == "REV":
            pos = (1 - pos - 1 / cnt) % 1 if not wings else 1 - pos
        if d == "BOUNCE" and cnt > 1 and not wings:
            if ly.get("per_lamp"):           # chase there and back: positions 0..cnt-1..1
                period = 2 * cnt - 2
                pos = idx / period
                pos2 = (period - idx) / period if 0 < idx < cnt - 1 else None
            else:
                if int(math.floor(t)) % 2:
                    pos = 1 - pos - 1 / cnt
                pos2 = None
        else:
            pos2 = None
        v = 0.0
        hit_cycle = 0
        for p in ([pos] if pos2 is None else [pos, pos2]):
            x = t - p if ly.get("per_lamp") else t - p * spread
            cyc = math.floor(x)
            f = x - cyc
            form = ly.get("form", "BUMP")
            if form == "SINE":
                val = 0.5 - 0.5 * math.cos(2 * math.pi * f)
            elif form == "PULSE":
                val = 1.0 if f < width else 0.0
            elif form == "BUMP":
                val = (1 - f / width) ** 2 if f < width else 0.0
            elif form == "RAMP UP":
                val = f * f
            elif form == "RANDOM":
                val = 1.0 if _hash(cyc, i) < width * 1.0 and f < 0.6 else 0.0
            else:
                val = 1.0
            if val >= v:
                v, hit_cycle = val, cyc
        level = (base + (1 - base) * v) * lvl
        # colour
        m = ly.get("colour_mode", "ALL")
        step = math.floor(beat / crate) if crate else 0
        if m == "SPREAD":
            rgb = cols[(idx + step) % len(cols)]
        elif m == "FADE" and crate:
            u = beat / crate + pos * spread
            a = math.floor(u)
            k = _smooth(u - a)
            ca, cb = cols[a % len(cols)], cols[(a + 1) % len(cols)]
            rgb = tuple(x + (y - x) * k for x, y in zip(ca, cb))
        elif m == "STEP ON HIT":
            rgb = cols[hit_cycle % len(cols)]
        else:
            rgb = cols[step % len(cols)]
        out[fid] = (level, rgb)
    return out
