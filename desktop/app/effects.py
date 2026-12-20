"""
RAVE effect engine, built the way lighting desks (grandMA, ChamSys, Hog) build effects:
every look is a waveform running on the beat clock, spread across the lamps of a group by
PHASE, with WIDTH (how long a hit lasts), WINGS (mirror from the centre) and BLOCKS (lamps
that move together). Colours are not part of an effect: they come from a PALETTE, so any
movement can be reused with any colours. Layers are stacked HTP (highest level wins), like a desk.
"""
import math

FORMS = ["BUMP", "PULSE", "SINE", "SWING", "RAMP UP", "RANDOM", "HOLD"]
# polyrhythm: lamp 1 loops every 3 units, lamp 2 every 4 ... all on the beat grid, meeting again after the product
POLYS = {"OFF": None, "2:3": [2, 3], "3:4": [3, 4], "3:4:5": [3, 4, 5], "4:5:7": [4, 5, 7], "3:5:8": [3, 5, 8]}
COLOUR_MODES = ["ALL", "SPREAD", "FADE", "STEP ON HIT"]
DIRS = ["FWD", "REV", "BOUNCE"]
# SPACE: how the lamps are laid out for a layer. ROW = in group order (the old way). The others use where each
# lamp really is around the listener (angle: 0 = front middle, -40 left window, +40 right window, 180 behind):
# AROUND = a circle round the listener, FRONT/BACK = windows against the wall behind, SIDES = left against right
# (front middle and behind in between), FROM FRONT = from the middle window out and round to behind you.
SPACES = ["ROW", "AROUND", "FRONT/BACK", "SIDES", "FROM FRONT"]
RATES = [0.25, 0.5, 1, 2, 4, 8, 16, 32]
RATE_LABELS = ["1/16", "1/8", "1/4", "1/2", "1 BAR", "2 BARS", "4 BARS", "8 BARS"]
COLOUR_RATES = [0, 1, 4, 8, 16, 32]
COLOUR_RATE_LABELS = ["FIXED", "BEAT", "BAR", "2 BARS", "4 BARS", "8 BARS"]

PALETTES = [                       # dark club: few colours, deep and cold, lots of black
    {"name": "BUNKER", "colours": ["#FF0000", "#FF2A00"]},
    {"name": "COLD", "colours": ["#BFDFFF", "#2A6BFF"]},
    {"name": "SODIUM", "colours": ["#FF5A00", "#FF2A00"]},
    {"name": "UV", "colours": ["#4B00FF", "#C000FF"]},
    {"name": "RED / COLD", "colours": ["#FF0000", "#BFDFFF"]},
    {"name": "ACID", "colours": ["#39FF14", "#003BFF"]},
    {"name": "SMOKE", "colours": ["#2A6BFF", "#7A00FF", "#FF0040"]},
    {"name": "STROBE WHITE", "colours": ["#FFFFFF"]},
    {"name": "ICE", "colours": ["#00E5FF", "#FFFFFF"]},
    {"name": "MAGENTA", "colours": ["#FF0060", "#7A00FF"]},
    # second set (0.11.2)
    {"name": "TUNGSTEN", "colours": ["#FF8A2A", "#FF3B00"]},
    {"name": "BLOOD MOON", "colours": ["#B00000", "#FF2A00", "#3A0000"]},
    {"name": "DEEP SEA", "colours": ["#0018FF", "#00A0FF"]},
    {"name": "VIOLET HOUR", "colours": ["#7A00FF", "#FF2A6B"]},
    {"name": "TEAL / AMBER", "colours": ["#00C8B4", "#FF8A00"]},
    {"name": "LASER", "colours": ["#FF0040", "#00E5FF"]},
    {"name": "FIRE ESCAPE", "colours": ["#FF2A00", "#FFB000"]},
    {"name": "TOXIC", "colours": ["#9DFF00", "#FF00A0"]},
    {"name": "NIGHT SHIFT", "colours": ["#002BFF", "#BFDFFF", "#FF0000"]},
    {"name": "ROSE", "colours": ["#FF2E88", "#FF9AB8"]},
    {"name": "EMERALD", "colours": ["#00FF6A", "#00704A"]},
    {"name": "MONO RED", "colours": ["#FF0000"]},
    # story palettes (SET MODE storylines): each one a feeling, not just a colour pair
    {"name": "STREETLIGHT", "colours": ["#FF7A10", "#FF4A00", "#401000"]},
    {"name": "TUNNEL", "colours": ["#0030FF", "#00B8FF", "#000A40"]},
    {"name": "TAIL LIGHTS", "colours": ["#FF0010", "#FF0050", "#300000"]},
    {"name": "DAWN ROAD", "colours": ["#FF6A80", "#FFB070", "#6A2AFF"]},
    {"name": "CANDLE", "colours": ["#FF9A30", "#FF6A10"]},
    {"name": "BLAZE", "colours": ["#FF2000", "#FF7000", "#FFC000"]},
    {"name": "WHITE HEAT", "colours": ["#FFFFFF", "#FFD8A0", "#FF3000"]},
    {"name": "ASH", "colours": ["#6A7A9A", "#2A3550", "#FF3A10"]},
    {"name": "SHALLOWS", "colours": ["#00D8C0", "#0090FF"]},
    {"name": "ABYSS", "colours": ["#0010C0", "#00004A", "#3000FF"]},
    {"name": "BIOLUME", "colours": ["#00FFB0", "#8000FF", "#00E0FF"]},
    {"name": "SURFACING", "colours": ["#40C0FF", "#FFB0D0"]},
    {"name": "VIGIL", "colours": ["#FFB040", "#FF7020", "#400800"]},
    {"name": "SACRAMENT", "colours": ["#C00010", "#600000", "#FFB040"]},
    {"name": "INCENSE", "colours": ["#6000C0", "#C00060", "#200040"]},
    {"name": "REVELATION", "colours": ["#FFFFFF", "#C00010"]},
    {"name": "POLAR NIGHT", "colours": ["#2050FF", "#A0D0FF", "#000820"]},
    {"name": "AURORA", "colours": ["#00FF80", "#00C0A0", "#4000FF"]},
    {"name": "MAGNETIC", "colours": ["#FF00A0", "#00FF80", "#4000FF"]},
    {"name": "FIRST LIGHT", "colours": ["#FF90A0", "#FFD090", "#80A0FF"]},
    # DEEP SPACE story
    {"name": "COSMIC DUST", "colours": ["#14062E", "#3A1A80", "#00305A"]},
    {"name": "NEBULA", "colours": ["#2A0070", "#00186A", "#A000C0"]},
    {"name": "PULSAR", "colours": ["#0018A0", "#0070FF", "#80E0FF"]},
    {"name": "EVENT HORIZON", "colours": ["#08001A", "#3000A0", "#FF4000"]},
    {"name": "RED SHIFT", "colours": ["#300010", "#A00020", "#400060"]},
    {"name": "EARTHRISE", "colours": ["#001A40", "#0060A0", "#FF9050"]},
    # MIDNIGHT (0.34): dim, low-key colours for quiet late listening
    {"name": "INDIGO HOUR", "colours": ["#4A00FF", "#2000B0", "#0040A0"]},
    {"name": "MIDNIGHT TEAL", "colours": ["#00A0B0", "#0040C0", "#3000A0"]},
    {"name": "LOW EMBER", "colours": ["#FF4000", "#A01000", "#C00030"]},
    {"name": "VELVET", "colours": ["#A00090", "#4000B0", "#C00020"]},
    {"name": "MOONWATER", "colours": ["#4070FF", "#2040A0", "#7050E0"]},
]


def layer(**kw):
    base = {"on": True, "group": "ALL", "form": "BUMP", "rate": 1, "width": 50, "phase": 0, "offset": 0.0,
            "dir": "FWD", "wings": False, "odd_even": False, "blocks": 1, "per_lamp": False, "level": 100, "base": 0,
            "colour_mode": "ALL", "colour_rate": 16, "colour_slot": 0,
            "soft": 0, "poly": "OFF", "react": 0, "space": "ROW"}
    base.update(kw)
    return base


# The looks, rebuilt (0.23) for lamps AROUND the listener: three at the windows in front, one on the wall behind.
# Three banks by what they do (bank key / shown as):
#   soft DEEP = CALM: no beat, very slow, into the dark and back (listening, breaks, AUTO DJ ambient)
#   DEEP      = GROOVE: moody, moves with the beat, kicks only nudge it
#   DRIVE     = PEAK: percussive hits for dancing
# Space is the new instrument: light that orbits you, washes from the windows over you to the wall, or answers
# from behind. All dark-room looks: low or no base light, mostly one colour at a time.
A, FB, SD, FF = "AROUND", "FRONT/BACK", "SIDES", "FROM FRONT"
PRESETS = [
    # ---------------- CALM ----------------
    {"name": "CLOUD", "bank": "DEEP", "soft": True, "note": "A warm glow slowly circling the room around you, one orbit every 16 bars, sinking into the dark and coming back.",
     "layers": [layer(form="SINE", rate=64, phase=360, space=A, level=90, colour_mode="FADE", colour_rate=128)]},
    {"name": "TIDE", "bank": "DEEP", "soft": True, "note": "Waves wash in from the windows, over you, to the wall behind, every 8 bars. Colours crossfade as they roll.",
     "layers": [layer(form="SINE", rate=32, phase=180, space=FF, level=85, colour_mode="FADE", colour_rate=64)]},
    {"name": "HALO", "bank": "DEEP", "soft": True, "note": "The light breathes from the windows in front to the wall behind you and back, 8 bars each way.",
     "layers": [layer(form="SINE", rate=64, phase=360, space=FB, level=85, colour_mode="FADE", colour_rate=96)]},
    {"name": "CANDLELIGHT", "bank": "DEEP", "soft": True, "note": "Each lamp glows on its own slow loop (3:4:5), like candles around you in a still room.",
     "layers": [layer(form="SINE", rate=8, poly="3:4:5", level=85, colour_mode="FADE", colour_rate=96, phase=240, space=A)]},
    {"name": "LAVA", "bank": "DEEP", "soft": True, "note": "Two slow blobs of colour orbiting through each other: a 12-bar circle plus lamp-by-lamp swells.",
     "layers": [layer(form="SINE", rate=48, phase=360, space=A, level=90, colour_mode="FADE", colour_rate=64),
                layer(form="SINE", rate=20, poly="3:5:8", level=40, colour_mode="FADE", colour_rate=80, colour_slot=1)]},
    {"name": "AURORA", "bank": "DEEP", "soft": True, "note": "Light leans slowly from the left window to the right one over 16 bars; the middle and the wall behind stay in between.",
     "layers": [layer(form="SWING", rate=64, space=SD, level=90, colour_mode="FADE", colour_rate=48, phase=180)]},
    {"name": "COCOON", "bank": "DEEP", "soft": True, "note": "You in the middle: the wall behind and the side windows glow around a calmer middle window, 8 bars in and out.",
     "layers": [layer(form="SINE", rate=32, phase=180, space=FF, level=85, colour_mode="FADE", colour_rate=96)]},
    {"name": "SLOW MOTION", "bank": "DEEP", "soft": True, "note": "One very slow wave (32 bars) going once round the room. Almost still.",
     "layers": [layer(form="SINE", rate=128, phase=360, space=A, level=90, colour_mode="FADE", colour_rate=128)]},
    {"name": "DRIFTWOOD", "bank": "DEEP", "soft": True, "note": "Every lamp its own colour, each drifting on a slow loop (4:5:7). Like light under water.",
     "layers": [layer(form="SINE", rate=6, poly="4:5:7", level=80, colour_mode="SPREAD", colour_rate=0)]},
    # ---- MIDNIGHT (0.34): for quiet, hypnotic late listening. Low, slow, no hits, no flashes; the beat only
    # shows as a faint heartbeat. Keep the brightest point low so the room glows rather than shines.
    {"name": "HYPNOTIC", "bank": "DEEP", "soft": True, "note": "MIDNIGHT · A dim glow circling you every 8 bars over a faint floor; the kick lifts it just a breath.",
     "layers": [layer(form="HOLD", level=8, colour_rate=128),
                layer(form="SINE", rate=32, phase=360, space=A, level=50, colour_mode="FADE", colour_rate=128, react=8)]},
    {"name": "HEARTBEAT", "bank": "DEEP", "soft": True, "note": "MIDNIGHT · The whole room swells softly once a bar, like slow breathing in the dark. No edges.",
     "layers": [layer(form="HOLD", level=6, colour_rate=128),
                layer(form="BUMP", rate=4, width=85, soft=95, level=40, colour_mode="FADE", colour_rate=128)]},
    {"name": "PENDULUM", "bank": "DEEP", "soft": True, "note": "MIDNIGHT · Light leans from the left to the right side of the room and back, 8 bars each way, very dim.",
     "layers": [layer(form="HOLD", level=6, colour_rate=96),
                layer(form="SWING", rate=32, space=SD, level=48, colour_mode="FADE", colour_rate=96)]},
    {"name": "STILL WATER", "bank": "DEEP", "soft": True, "note": "MIDNIGHT · Each lamp its own deep colour, drifting on a slow 4:5:7 loop. Hardly moves.",
     "layers": [layer(form="HOLD", level=8, colour_mode="SPREAD", colour_rate=0),
                layer(form="SINE", rate=8, poly="4:5:7", level=42, colour_mode="SPREAD", colour_rate=0)]},
    {"name": "NIGHT WATCH", "bank": "DEEP", "soft": True, "note": "MIDNIGHT · A dim glow trades slowly between the windows and the wall behind you, 16 bars each way.",
     "layers": [layer(form="SINE", rate=64, phase=180, space=FB, level=48, colour_mode="FADE", colour_rate=128, offset=0.5)]},
    # ---------------- GROOVE ----------------
    {"name": "ORBIT", "bank": "DEEP", "note": "One glow circling you every 4 bars, left window, middle, right window, behind. Kicks push it up a little.",
     "layers": [layer(form="SINE", rate=16, phase=360, space=A, level=55, colour_mode="FADE", colour_rate=64, react=15)]},
    {"name": "UNDERTOW", "bank": "DEEP", "note": "Slow side-to-side swing over 4 bars between the left and right window. Kicks push it up a little.",
     "layers": [layer(form="SWING", rate=16, space=SD, level=55, colour_mode="FADE", colour_rate=64, react=15)]},
    {"name": "DUB ECHO", "bank": "DEEP", "note": "A soft swell at the windows on the 1; its echo answers from the wall behind you on the 3.",
     "layers": [layer(form="BUMP", rate=4, phase=360, space=FB, width=60, soft=70, level=50, colour_rate=32)]},
    {"name": "NIGHT BUS", "bank": "DEEP", "note": "Headlights: a glow rises at the middle window and passes over you to the wall behind, every 4 bars.",
     "layers": [layer(form="RAMP UP", rate=16, phase=180, space=FF, soft=90, level=45, colour_rate=32)]},
    {"name": "HAZE WOBBLE", "bank": "DEEP", "note": "Front and back trade places every bar as soft curves: the room tilts towards you and away.",
     "layers": [layer(form="PULSE", rate=8, phase=360, space=FB, width=50, soft=90, level=45, colour_mode="SPREAD", colour_rate=32)]},
    {"name": "LIGHTHOUSE", "bank": "DEEP", "note": "A soft beam turning round the room, one lamp every 2 bars.",
     "layers": [layer(form="PULSE", rate=8, per_lamp=True, space=A, width=90, soft=85, level=45, colour_rate=32)]},
    {"name": "POLY DRIFT", "bank": "DEEP", "note": "Each lamp breathes on its own loop: 6, 8 and 10 beats. They drift apart and meet again every 30 bars.",
     "layers": [layer(form="SINE", rate=2, poly="3:4:5", level=50, colour_mode="SPREAD", colour_rate=0, react=10)]},
    {"name": "MIST 3:5:8", "bank": "DEEP", "note": "Each lamp breathes on its own loop of 3, 5 and 8 beats. Never repeats the same way twice.",
     "layers": [layer(form="SINE", rate=1, poly="3:5:8", level=40, colour_mode="SPREAD", colour_rate=0, react=10)]},
    {"name": "SUBMERGED", "bank": "DEEP", "note": "A dim steady glow that the kicks push up from below. Breathes with the music, never hits.",
     "layers": [layer(form="HOLD", level=18, colour_rate=64),
                layer(form="SINE", rate=8, level=35, colour_mode="FADE", colour_rate=64, react=35)]},
    {"name": "SOFT KICK", "bank": "DEEP", "note": "A soft swell every 2 beats instead of a hit, the windows first and the wall behind a moment later.",
     "layers": [layer(form="BUMP", rate=2, width=60, soft=80, phase=45, space=FF, level=45, colour_rate=64)]},
    {"name": "EMBERS", "bank": "DEEP", "note": "Random lamps around you glow up and fade, one bar each, like embers. Mostly dark.",
     "layers": [layer(form="RANDOM", rate=4, width=40, soft=95, level=40, colour_rate=0, react=10)]},
    # ---------------- PEAK ----------------
    {"name": "KICK BUMP", "bank": "DRIVE", "note": "Four-on-the-floor: every lamp hits on the kick and falls to black.",
     "layers": [layer(form="BUMP", rate=1, width=45, colour_rate=16)]},
    {"name": "SURROUND", "bank": "DRIVE", "note": "Kick in front, snare behind you: the windows hit on 1 and 3, the wall behind on 2 and 4.",
     "layers": [layer(form="BUMP", rate=2, phase=360, space=FB, width=40, colour_rate=16)]},
    {"name": "PING PONG", "bank": "DRIVE", "note": "The kick hits the windows, the offbeat answers from behind you: front, back, front, back.",
     "layers": [layer(form="BUMP", rate=1, phase=360, space=FB, width=45, colour_mode="STEP ON HIT", colour_rate=0)]},
    {"name": "SPIN", "bank": "DRIVE", "note": "One lamp at a time, going round you on every beat: left, middle, right, behind.",
     "layers": [layer(form="PULSE", rate=1, per_lamp=True, space=A, width=85, colour_rate=16)]},
    {"name": "RUNNER", "bank": "DRIVE", "note": "A fast spin on 8th notes, round and round the room.",
     "layers": [layer(form="PULSE", rate=0.5, per_lamp=True, space=A, width=80, colour_rate=16)]},
    {"name": "WINGS", "bank": "DRIVE", "note": "Hits open from the middle window out to the sides and close behind you, every 2 beats.",
     "layers": [layer(form="BUMP", rate=2, phase=200, space=FF, width=40, colour_mode="SPREAD", colour_rate=16)]},
    {"name": "OFFBEAT", "bank": "DRIVE", "note": "Stab on the 'and' between kicks, where the open hi-hat sits.",
     "layers": [layer(form="BUMP", rate=1, offset=0.5, width=35, colour_rate=32)]},
    {"name": "ODD / EVEN", "bank": "DRIVE", "note": "A/B: left window and right window against middle and behind, swapping on every beat.",
     "layers": [layer(form="PULSE", rate=2, phase=180, odd_even=True, width=45, colour_mode="SPREAD", colour_rate=8)]},
    {"name": "HALF TIME", "bank": "DRIVE", "note": "A hit on every other kick: heavy and slow, for half-time breaks and rolling tracks.",
     "layers": [layer(form="BUMP", rate=2, width=40, colour_rate=16)]},
    {"name": "GALLOP", "bank": "DRIVE", "note": "The kick plus a short stab on the last 16th before the next one: da-DUM, da-DUM.",
     "layers": [layer(form="BUMP", rate=1, width=40, colour_rate=16),
                layer(form="BUMP", rate=1, offset=0.75, width=20, level=60, colour_slot=1, colour_rate=16)]},
    {"name": "PRESSURE", "bank": "DRIVE", "note": "Dim swing between the sides underneath, kick hits on top in the second colour. Main-floor look.",
     "layers": [layer(form="SWING", rate=8, space=SD, level=30, colour_rate=0),
                layer(form="BUMP", rate=1, width=40, colour_slot=1, colour_rate=0, react=20)]},
    {"name": "POLY HITS", "bank": "DRIVE", "note": "Hits on 3 against 4 against 5 beats: the lamps play a polyrhythm against the kick.",
     "layers": [layer(form="BUMP", rate=1, poly="3:4:5", width=20, colour_mode="SPREAD", colour_rate=0)]},
    {"name": "SCATTER", "bank": "DRIVE", "note": "Random lamps around you hit on each beat, never the same pattern twice.",
     "layers": [layer(form="RANDOM", rate=1, width=30, colour_mode="SPREAD", colour_rate=8)]},
    {"name": "VORTEX", "bank": "DRIVE", "note": "A 16th-note spin round the room on top of the kick. For the hardest part of the set.",
     "layers": [layer(form="BUMP", rate=1, width=45, level=70, colour_rate=16),
                layer(form="PULSE", rate=0.25, per_lamp=True, space=A, width=60, level=55, colour_slot=1, colour_rate=16)]},
    {"name": "PEAK TIME", "bank": "DRIVE", "note": "Kick hits plus 16th flicker on top in the second colour. For the hardest part of the set.",
     "layers": [layer(form="BUMP", rate=1, width=45, colour_rate=16),
                layer(form="PULSE", rate=0.25, width=50, level=35, colour_slot=1, colour_rate=16)]},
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


def space_pos(space, ang):
    """Position 0..1 of a lamp for a SPACE layout, from its angle around the listener (degrees, 0 = front)."""
    a = ((ang + 180) % 360) - 180
    if space == "AROUND":
        return ((a + 40) % 360) / 360               # clockwise from the left window: left, middle, right, behind
    if space == "FRONT/BACK":
        return 0.5 if abs(a) > 90 else 0.0
    if space == "SIDES":
        return 0.5 + 0.5 * math.sin(math.radians(a))
    if space == "FROM FRONT":
        return abs(a) / 180
    return None


def layer_values(ly, ids, beat, colours, kick=0.0, angles=None):
    """{fixture_id: (level 0..1, (r, g, b))} for one layer at beat position `beat`.
    kick: 0..1 envelope of the last kick heard live (for REACT). angles: {id: degrees around the listener}."""
    n = len(ids)
    if not n or not ly.get("on", True):
        return {}
    space = ly.get("space", "ROW") if angles else "ROW"
    if space == "AROUND":                        # steps and chases go round the room in angle order
        ids = sorted(ids, key=lambda i: space_pos("AROUND", angles.get(i, 0)))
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
    t0 = (beat - off) / rate                 # group clock, in cycles
    poly = POLYS.get(ly.get("poly", "OFF"))
    soft = max(0.0, min(1.0, ly.get("soft", 0) / 100))
    react = ly.get("react", 0) / 100 * kick
    out = {}
    for i, fid in enumerate(ids):
        idx = i // blocks
        t = t0 / poly[idx % len(poly)] if poly else t0
        sp = space_pos(space, angles.get(fid, 0)) if space != "ROW" and not ly.get("per_lamp") else None
        if sp is not None:                   # where the lamp really is around the listener
            pos = sp
        elif ly.get("odd_even"):             # A/B: every other lamp is one phase step later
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
            elif form == "SWING":                # side to side: left up while right goes down, and back
                side = 1 - 2 * (idx / (cnt - 1)) if cnt > 1 else 1
                if space != "ROW":               # real sides: left window -1 .. right window +1, middle/behind 0
                    side = -math.sin(math.radians(angles.get(fid, 0))) / math.sin(math.radians(40))
                    side = max(-1.0, min(1.0, side))
                val = 0.5 + 0.5 * math.sin(2 * math.pi * (t if ly.get("per_lamp") else x)) * side
            elif form == "PULSE":
                val = 1.0 if f < width else 0.0
                if soft:                         # FADE: hit -> curve centred on the hit
                    val = val * (1 - soft) + soft * (0.5 + 0.5 * math.cos(2 * math.pi * (f - width / 2)))
            elif form == "BUMP":
                val = (1 - f / width) ** 2 if f < width else 0.0
                if soft:
                    val = val * (1 - soft) + soft * (0.5 + 0.5 * math.cos(2 * math.pi * f)) ** 1.5
            elif form == "RAMP UP":
                val = f * f
            elif form == "RANDOM":
                chosen = _hash(cyc, i) < width
                val = 1.0 if chosen and f < 0.6 else 0.0
                if soft:
                    val = val * (1 - soft) + soft * (0.5 - 0.5 * math.cos(2 * math.pi * f) if chosen else 0.0)
            else:
                val = 1.0
            if val >= v:
                v, hit_cycle = val, cyc
        level = min(1.0, (base + (1 - base) * v) * lvl + react)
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
