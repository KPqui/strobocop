"""SET MODE directors: six different ways of telling the same recorded night with light.

Each director has its own movement vocabulary (motifs) and its own grammar: which motif plays in which kind of
section, how it changes every 8 bars, how the fast lamp (E14) is used. The light score (setshow.Score) supplies
the music facts (fader ride, sections, beats, onsets, story colours, peaks) and the shared drama (build black beat,
drop white hit, peak strobe).

A motif is f(c, lamp) -> (level 0..1, colour position 0..1 in the palette, or an (r,g,b) colour).
c is the moment's context, lamp = (index, place -1..1, pos 0..1, fast).
Motions are slow enough for the slow E27s (they crossfade ~0.5-0.8 s): passes that the E27s must follow run at
most once per half bar; per-beat or faster detail goes to fast lamps only.
"""

import math


# ---------------- shapes ----------------
def bump(x, w):
    """Soft window: 1 at x=0, 0 at |x|>=w (raised cosine)."""
    return 0.5 + 0.5 * math.cos(math.pi * x / w) if abs(x) < w else 0.0


def noise(t, seed):
    """Smooth value noise 0..1 (cosine-interpolated hashed lattice)."""
    i = math.floor(t)
    f = t - i

    def h(n):
        x = math.sin(n * 127.1 + seed * 311.7) * 43758.5453
        return x - math.floor(x)
    k = 0.5 - 0.5 * math.cos(math.pi * f)
    return h(i) * (1 - k) + h(i + 1) * k


def hash01(n, seed=0):
    x = math.sin(n * 12.9898 + seed * 78.233) * 43758.5453
    return x - math.floor(x)


def travel(phase, pos, width=0.45, back=False):
    """A light travelling across the room: phase 0..1 moves the centre from before the left to after the right."""
    c = -width + phase * (1 + 2 * width)
    if back:
        c = 1 - c
    return bump(pos - c, width)


def per(c, beats, slow_ok=True):
    """Phase 0..1 of a cycle of `beats` beats."""
    x = c["b"] / beats
    return x - math.floor(x)


# ---------------- NIGHT DRIVE: travel ----------------
def nd_pass(c, L):
    """Streetlights passing: one light runs left to right every bar (every half bar when the music pushes)."""
    beats = 2 if c["ride"] > 0.75 and c["allfast"] else 4
    return travel(per(c, beats), L[2], 0.42), 0.3 + 0.5 * L[2]


def nd_pingpong(c, L):
    """Wipers: left to right, then back, every 2 bars."""
    p = per(c, 8)
    back = p >= 0.5
    return travel((p * 2) % 1, L[2], 0.45, back), 0.5


def nd_metro(c, L):
    """Indicator: sides alternate on the bar, middle fills on beat 3 (no flicker, just turns)."""
    bar = math.floor(c["b"] / 4)
    beat = c["b"] % 4
    if L[1] == 0:
        return (0.8 if 2 <= beat < 3.5 else 0.25), 0.8
    side = -1 if bar % 2 == 0 else 1
    return (1.0 if L[1] == side else 0.2), 0.4


def nd_tail(c, L):
    """Tail lights: both sides red and steady, the middle passes through on the beat (fast lamp only)."""
    if L[1] != 0:
        return 0.9, 1.0
    if L[3]:
        return 0.15 + 0.85 * math.exp(-(c["b"] % 1) * c["spb"] / 0.2), 0.9
    return 0.6, 0.9


def nd_tunnel(c, L):
    """Tunnel: lights flash past fast and dim, all lamps, a pass per half bar."""
    return 0.25 + 0.75 * travel(per(c, 2), L[2], 0.3), 0.2


def nd_dark_road(c, L):
    """Break: an empty road, one dim light passes every 4 bars."""
    return 0.08 + 0.6 * travel(per(c, 16), L[2], 0.5), 0.0


# ---------------- EMBERS: fire ----------------
def em_flame(c, L):
    """Fire: every lamp flickers on its own slow noise; the bigger the music, the bigger the flame."""
    sp = 1.6 if L[3] else 0.7
    n = 0.6 * noise(c["t"] * sp, L[0] * 7 + 1) + 0.4 * noise(c["t"] * sp * 2.3, L[0] * 7 + 3)
    return 0.35 + 0.65 * n, 0.2 + 0.6 * n


def em_heat_move(c, L):
    """The heat wanders slowly around the room (2-bar drift between lamps)."""
    p = noise(c["b"] / 8, 99)
    return 0.3 + 0.7 * bump(L[2] - p, 0.6), 0.3 + 0.5 * bump(L[2] - p, 0.6)


def em_flare(c, L):
    """Drop: the fire flares white-hot on the 1 of each bar and burns down over the bar."""
    d = (c["b"] % 4) / 4
    n = noise(c["t"] * (2.0 if L[3] else 0.8), L[0] * 5)
    return (1.0 - 0.55 * d) * (0.75 + 0.25 * n), 1.0 - 0.6 * d


def em_sparks(c, L):
    """Fast lamp only: sparks on random 16ths when the hats hit (never on a grid)."""
    if not L[3]:
        return em_flame(c, L)
    q = math.floor(c["b"] * 4)
    hit = c["onset"] > 0.15 and hash01(q, 3) < 0.45
    lvl = math.exp(-((c["b"] * 4) % 1) * c["spb"] / 4 / 0.05) if hit else 0.0
    base, pos = em_flame(c, L)
    return max(base * 0.5, lvl), 1.0 if hit else pos


def em_embers(c, L):
    """Break: embers glowing very low, a rare pop."""
    n = noise(c["t"] * 0.25, L[0] * 11)
    pop = 0.5 if hash01(math.floor(c["t"] * 2), L[0]) > 0.985 else 0.0
    return 0.06 + 0.18 * n + pop, 0.0


# ---------------- DEEP SEA: waves ----------------
def ds_swell(c, L):
    """Swell: a long wave rolls across the room (2 bars per wave)."""
    ph = per(c, 8) - L[2] * 0.35
    s = 0.5 + 0.5 * math.sin(2 * math.pi * ph)
    return 0.2 + 0.8 * s, 0.2 + 0.5 * s


def ds_tide(c, L):
    """Tide: sides and middle breathe against each other (4 bars)."""
    s = math.sin(2 * math.pi * per(c, 16))
    v = s if L[1] == 0 else -s
    return 0.35 + 0.65 * (0.5 + 0.5 * v), 0.4


def ds_ripple(c, L):
    """Drop: a ripple from the middle outwards on every 1 (every half bar when it's hot)."""
    beats = 2 if c["ride"] > 0.8 else 4
    p = per(c, beats)
    d = abs(L[1])                                   # distance from the middle
    return 0.2 + 0.8 * bump(p * 1.6 - d, 0.5), 0.7 + 0.3 * bump(p * 1.6 - d, 0.5)


def ds_biolume(c, L):
    """Creatures glowing: one lamp at a time lights up bright in the accent colour and fades (random, 1 bar)."""
    bar = math.floor(c["b"] / 4)
    who = int(hash01(bar, 5) * c["n"])
    d = (c["b"] % 4) / 4
    if L[0] == who:
        return 1.0 - 0.7 * d, 1.0
    return 0.18, 0.1


def ds_abyss(c, L):
    """Break: the deep, almost black, one lamp slowly glows every 4 bars."""
    blk = math.floor(c["b"] / 16)
    who = int(hash01(blk, 9) * c["n"])
    p = per(c, 16)
    return (0.03 + 0.35 * math.sin(math.pi * p) ** 2) if L[0] == who else 0.03, 0.6


# ---------------- CATHEDRAL: symmetry ----------------
def ca_choir(c, L):
    """Call and response: left answers on bar 1, right on bar 2, the middle on bar 3, all on bar 4."""
    bar = math.floor(c["b"] / 4) % 4
    d = (c["b"] % 4) / 4
    who = {0: -1, 1: 1, 2: 0}.get(bar)
    on = who is None or L[1] == who
    return (0.2 + 0.8 * (1 - 0.4 * d)) if on else 0.18, 0.6 if on else 0.2


def ca_mirror(c, L):
    """Symmetry: the sides breathe together, the middle holds a steady candle."""
    if L[1] == 0:
        return 0.7, 0.9
    s = 0.5 + 0.5 * math.sin(2 * math.pi * per(c, 8))
    return 0.25 + 0.75 * s, 0.3


def ca_procession(c, L):
    """Procession: one slow light walks left to right over 2 bars, leaving a glow behind."""
    p = per(c, 8)
    return 0.22 + 0.78 * travel(p, L[2], 0.55), 0.6


def ca_revelation(c, L):
    """Drop: white light opens from the middle outwards and holds."""
    p = min(1.0, (c["t"] - c["s0"]) / (8 * c["spb"]))     # over the first 2 bars of the drop
    d = abs(L[1])
    return 0.35 + 0.65 * min(1.0, max(0.0, p * 1.5 - d * 0.6)), (255, 244, 225) if p * 1.5 > d else 0.9


def ca_vigil(c, L):
    """Break: only the middle candle, very low and still."""
    return (0.22 if L[1] == 0 else 0.0), 0.5


# ---------------- POLAR NIGHT: aurora ----------------
def pn_curtain(c, L):
    """Aurora curtains: every lamp shows a different part of the palette, slowly drifting across the room."""
    pos = (L[2] * 0.6 + c["t"] / 40) % 1
    s = noise(c["t"] * 0.3, L[0] * 13)
    return 0.4 + 0.6 * s, abs(2 * pos - 1)


def pn_shimmer(c, L):
    """Shimmer: the curtain ripples, a brighter fold travels left to right every 2 bars."""
    lvl, pos = pn_curtain(c, L)
    return min(1.0, 0.6 * lvl + 0.6 * travel(per(c, 8), L[2], 0.5)), pos


def pn_storm(c, L):
    """Drop: magnetic storm, the light jumps between lamps (fast lamp every 8th, slow lamps every half bar)."""
    step = 0.5 if L[3] else 2.0
    q = math.floor(c["b"] / step)
    who = int(hash01(q, 21) * c["n"])
    if L[0] == who:
        return 1.0, 1.0
    return 0.2 + 0.2 * noise(c["t"], L[0]), 0.6


def pn_still(c, L):
    """Break: still ice, one colour, almost motionless."""
    return 0.18 + 0.05 * noise(c["t"] * 0.2, L[0]), 0.0


def pn_accumulate(c, L):
    """Build: lamps light up one after another from the left, faster as the build goes on."""
    lit = c["u"] * (c["n"] + 0.5)
    return (0.9 if L[0] < lit else 0.05), L[2]


# ---------------- generic build / outro ----------------
# ---------------- DEEP SPACE: around the listener ----------------
# These motifs know where each lamp is around the listener (front left -40 deg, middle 0, right +40, behind 180),
# so light can orbit, sweep and press from front to back. With only front lamps they still work (as an arc).
def ring(c, L):
    """Place on the ring around the listener, in lamp steps: left 0 .. right n-1, behind n (ring of n+1),
    so a light going round spends the same time at every lamp."""
    n = max(1, c["n"])
    return n if L[1] == BACK else (L[1] + 1) / 2 * (n - 1), n + 1


def rdist(a, b, size):
    d = (a - b) % size
    return min(d, size - d)


def sp_orbit(c, L):
    """A planet light orbits the room once every 4 bars (left, middle, right, behind you, back to left)."""
    r, size = ring(c, L)
    g = bump(rdist(r, size * per(c, 16), size), 1.3)
    return 0.07 + 0.93 * g, 0.25 + 0.6 * g


def sp_nebula(c, L):
    """Nebula: every lamp a slow cloud of its own (8-bar drift), the one behind glows a little deeper."""
    k = L[0] * 5 + (17 if L[1] == BACK else 0)
    n = noise(c["b"] / 32, k)
    m = noise(c["b"] / 21, k + 3)
    return (0.12 + 0.5 * n) * (1.15 if L[1] == BACK else 1.0), 0.15 + 0.7 * m


def sp_eclipse(c, L):
    """Eclipse: the light slowly moves from in front of you to behind you and back (8 bars each way)."""
    s = 0.5 - 0.5 * math.cos(2 * math.pi * per(c, 64))      # 0 = front lit, 1 = behind lit
    behind = L[1] == BACK
    v = s if behind else 1 - s
    return 0.06 + 0.8 * v * v, 0.3 + 0.5 * v


def sp_gravity(c, L):
    """Drop: bass pressure. The front is hit on the 1 and sinks over the bar; the push reaches the wall
    behind you half a bar later, like the air moving from the speakers through the room."""
    d = (c["b"] % 4) / 4
    if L[1] == BACK:
        d = ((c["b"] - 2) % 4) / 4
    return 0.12 + 0.88 * (1 - d) ** 1.7, 0.85 - 0.5 * d


def sp_pulsar(c, L):
    """Drop: a pulsar beam sweeps round you, one lamp per 2 beats (a full turn every 2 bars)."""
    r, size = ring(c, L)
    g = bump(rdist(r, size * per(c, 8), size), 0.9)
    return 0.1 + 0.9 * g, 0.5 + 0.5 * g


def sp_void(c, L):
    """Break: deep space, nearly black. One distant star glows up somewhere around you every 8 bars."""
    blk = math.floor(c["b"] / 32)
    who = int(hash01(blk, 13) * (c["n"] + 1))                 # the lamp behind counts as one more place
    me = c["n"] if L[1] == BACK else L[0]
    p = per(c, 32)
    star = math.sin(math.pi * p) ** 2
    return (0.03 + 0.4 * star) if me == who else 0.03, 0.9


def sp_approach(c, L):
    """Build: something comes closer from behind. The wall behind lights first, then the light reaches the
    windows and grows, faster and faster towards the drop."""
    u = c["u"]
    rate = 8 if u < 0.5 else 4 if u < 0.8 else 2
    pulse = 0.5 + 0.5 * math.cos(2 * math.pi * per(c, rate))
    if L[1] == BACK:
        return 0.2 + 0.7 * pulse * (1 - 0.5 * u), 0.4
    return (0.05 + 0.9 * max(0.0, u - 0.15) / 0.85) * (0.5 + 0.5 * pulse), 0.5 + 0.4 * u


def build_accumulate(c, L):
    return pn_accumulate(c, L)


def build_speedup(c, L):
    """Build: a pass that gets faster: 2 bars, 1 bar, half bar (fast lamps go on to quarter bars)."""
    u = c["u"]
    beats = 8 if u < 0.35 else 4 if u < 0.65 else 2 if (u < 0.85 or not L[3]) else 1
    return 0.25 + 0.75 * travel(per(c, beats), L[2], 0.4), 0.3 + 0.6 * u


DIRECTORS = {
    "NIGHT DRIVE": {
        "idea": "Movement. Lights pass from left to right like streetlights on a night drive; the faster the music, the faster they pass.",
        "groove": [nd_pass, nd_pingpong, nd_metro, nd_pass],
        "drop": [nd_tunnel, nd_tail],
        "break": [nd_dark_road],
        "build": [build_speedup],
        "intro": [nd_dark_road], "outro": [nd_dark_road],
        "fast_kick": "drop",            # when the fast lamp may pump on the kick
        "back": {"pos": 1.35, "lag": 0.5, "gain": 0.8, "cp": 1.0, "why": "the car has passed: its light reaches the wall behind you half a beat later, as a red tail"},
    },
    "EMBERS": {
        "idea": "Fire. No chases at all: every lamp flickers like a flame, the music makes the fire bigger; drops flare white-hot.",
        "groove": [em_flame, em_heat_move, em_flame],
        "drop": [em_flare, em_sparks],
        "break": [em_embers],
        "build": [em_flame],
        "intro": [em_embers], "outro": [em_embers],
        "fast_kick": None,
        "back": {"pos": 0.5, "lag": 0.0, "gain": 0.55, "cp": 0.0, "why": "the glow of the fire on the wall behind you: same flame, lower and warmer"},
    },
    "DEEP SEA": {
        "idea": "Water. Slow waves roll across the room; on drops ripples spread from the middle and single creatures glow.",
        "groove": [ds_swell, ds_tide, ds_swell],
        "drop": [ds_ripple, ds_biolume],
        "break": [ds_abyss],
        "build": [build_speedup],
        "intro": [ds_abyss], "outro": [ds_tide],
        "fast_kick": None,
        "back": {"pos": -0.35, "lag": 0.0, "gain": 0.75, "cp": None, "why": "waves arrive from behind first and roll over you to the windows"},
    },
    "CATHEDRAL": {
        "idea": "Ritual. Symmetry, call and response between the lamps, slow processions; drops open white from the middle.",
        "groove": [ca_choir, ca_mirror, ca_procession],
        "drop": [ca_revelation, ca_choir],
        "break": [ca_vigil],
        "build": [build_accumulate],
        "intro": [ca_vigil], "outro": [ca_vigil],
        "fast_kick": None,
        "back": {"pos": 0.5, "lag": 1.0, "gain": 0.85, "cp": None, "why": "call and response: the front calls, the wall behind answers one beat later"},
    },
    "POLAR NIGHT": {
        "idea": "Aurora. Each lamp a different colour, curtains drift across the room; drops are magnetic storms jumping between lamps.",
        "groove": [pn_curtain, pn_shimmer],
        "drop": [pn_storm, pn_shimmer],
        "break": [pn_still],
        "build": [pn_accumulate],
        "intro": [pn_still], "outro": [pn_curtain],
        "fast_kick": "drop",
        "back": {"pos": 1.4, "lag": 0.0, "gain": 0.8, "cp": None, "why": "the aurora curtain keeps drifting past the right window over to the wall behind you"},
    },
    "DEEP SPACE": {
        "idea": "Space around the listener: nebula clouds, a planet light orbiting the room, an eclipse moving from in front to behind; drops are bass gravity pressing from the front to the wall behind and pulsar beams sweeping round you.",
        "groove": [sp_orbit, sp_nebula, sp_eclipse],
        "drop": [sp_gravity, sp_pulsar],
        "break": [sp_void],
        "build": [sp_approach],
        "intro": [sp_nebula], "outro": [sp_void],
        "fast_kick": "drop",
        "around": True,
        "back": {"pos": 0.5, "lag": 0.0, "gain": 1.0, "cp": None, "why": "every motif is made for the full circle: the lamp behind is part of it"},
    },
}


def motif_for(story, label, block, sec_index):
    d = DIRECTORS.get(story) or DIRECTORS["NIGHT DRIVE"]
    pool = d.get(label) or d["groove"]
    return pool[(block + sec_index) % len(pool)]


# ---------------- the lamp behind the listener ----------------
BACK = 2          # place value of a lamp behind the listener (front lamps: -1 left .. 1 right)
BACK_WORDS = ("behind", "back", "rear", "hinten", "wall", "wand", "corridor", "hall", "flur")


def is_back(name):
    n = (name or "").lower()
    return any(w in n for w in BACK_WORDS)


def back_light(story, motif, c, n_front, fast):
    """What the lamp behind the listener does: the same motif as the front, seen from the room's depth.
    Each director decides how (DIRECTORS[story]["back"]): an echo, a glow, an answer, a wave that comes from behind."""
    d = DIRECTORS.get(story) or {}
    if d.get("around") or getattr(motif, "around", False):   # made for the full circle: the motif places the lamp behind itself
        return motif(c, (n_front, BACK, 0.5, fast))
    sp = d.get("back") or {"pos": 0.5, "lag": 0.5, "gain": 0.7, "cp": None}
    cc = dict(c)
    if sp["lag"]:
        cc["b"] = c["b"] - sp["lag"]
        cc["t"] = c["t"] - sp["lag"] * c["spb"]
    m, cp = motif(cc, (n_front, 0.0, sp["pos"], fast))
    if sp.get("cp") is not None and not isinstance(cp, tuple):
        cp = 0.6 * sp["cp"] + 0.4 * cp
    return max(0.0, m) * sp["gain"], cp


# ---------------- GROOVE GRAMMAR: how the lamps move, chosen by what the music does (groove.py) ----------------
# The director (story) still gives the colours. These motifs come from DJ/club lighting practice:
# - four to the floor (PULSE): movement locked to the bar. Sweeps ("swooshes") that run round the room once a
#   bar, fans that open from the middle out to the sides and the wall behind, a kick pump on the quick lamps.
# - broken beats (BROKEN): light where the drums really are. Quick lamps hit on the recorded kicks, the lamp
#   behind answers the snares/claps; the slow window lamps swing on the half-time feel and swell with the bass.
# - pads (WASH): the room fills; a wide soft tide rolls round the listener, colours slide, no hits.
# - meditative / ambient (FLOAT): near dark, one slow wave travels front to back over 4 bars, drifting colour.
# All of them treat the four lamps as a ring around the listener (left, middle, right windows, the wall behind).

def _ringpos(c, L):
    r, size = ring(c, L)
    return r, size


def gr_sweep(c, L):
    """PULSE: a swoosh runs round the room once a bar; every 4 bars it turns and runs the other way."""
    r, size = _ringpos(c, L)
    bar = math.floor(c["b"] / 4)
    p = per(c, 4)
    if (bar // 4) % 2:
        p = 1 - p
    g = bump(rdist(r, size * p, size), 1.25)
    kick = c.get("kick", 0.0) if L[3] else 0.0
    return 0.06 + 0.8 * g + 0.25 * kick, 0.2 + 0.7 * g


def gr_fan(c, L):
    """PULSE: a fan opens every bar: the middle window on the 1, the sides on 2-3, the wall behind on 4."""
    beat = c["b"] % 4
    if L[1] == BACK:
        d = (beat - 3) % 4
    elif L[1] == 0:
        d = beat
    else:
        d = (beat - 1.3) % 4
    g = math.exp(-d * 1.1)
    return 0.07 + 0.9 * g, 0.3 + 0.6 * g


def gr_pump(c, L):
    """PULSE: the quick lamps pump with the real kick, the windows breathe over 2 bars, the wall behind answers
    the offbeat."""
    if L[3]:
        if L[1] == BACK:
            off = math.exp(-((c["b"] - 0.5) % 1) * c["spb"] / 0.12)
            return 0.1 + 0.8 * off, 0.8
        return 0.12 + 0.85 * max(c.get("kick", 0.0), math.exp(-(c["b"] % 1) * c["spb"] / 0.14) * 0.6), 0.6
    s = 0.5 - 0.5 * math.cos(2 * math.pi * per(c, 8) + (math.pi if L[1] > 0 else 0))
    return 0.15 + 0.6 * s, 0.25 + 0.4 * s


def gr_hits(c, L):
    """BROKEN: light where the drums are. Quick lamps flash on the recorded kicks, the wall behind on the snares
    and claps; the window lamps swell with the bassline."""
    if L[3]:
        if L[1] == BACK:
            return 0.06 + 0.94 * c.get("snare", 0.0), 0.95
        return 0.06 + 0.94 * c.get("kick", 0.0), 0.7
    lo = max(0.0, c.get("low", 0.5) - 0.35) / 0.65
    side = -1 if L[1] < 0 else 1                    # and a slow lean between the windows (4 bars), so they never stand still
    lean = 0.5 + 0.5 * math.cos(2 * math.pi * per(c, 16) + (0 if side < 0 else math.pi))
    return 0.06 + 0.45 * lo + 0.4 * lean, 0.15 + 0.3 * lo + 0.4 * lean


def gr_swing(c, L):
    """BROKEN: half-time swing. The windows lean left and right every 2 beats (the kick / snare feel); quick
    lamps still catch the real hits."""
    if L[3]:
        return gr_hits(c, L)
    side = -1 if L[1] < 0 else 1
    p = per(c, 4 if c.get("half") else 8)
    s = 0.5 + 0.5 * math.cos(2 * math.pi * p + (0 if side < 0 else math.pi))
    return 0.08 + 0.8 * s, 0.3 + 0.5 * s


def gr_tide(c, L):
    """WASH: the room fills; a wide soft tide rolls round the listener every 4 bars, colours slide with it."""
    r, size = _ringpos(c, L)
    g = bump(rdist(r, size * per(c, 16), size), 2.2)
    return 0.3 + 0.55 * g, (per(c, 64) + 0.25 * g) % 1.0


def gr_breathe(c, L):
    """WASH: the whole room breathes slowly (2 bars) with the pad, the wall behind half a breath later."""
    off = 0.5 if L[1] == BACK else 0.12 * (L[1] + 1)
    s = 0.5 - 0.5 * math.cos(2 * math.pi * (per(c, 8) - off))
    return 0.25 + 0.6 * s, 0.2 + 0.6 * noise(c["b"] / 24, L[0] + 7)


def gr_float(c, L):
    """FLOAT: near dark; one slow wave travels from the windows over you to the wall behind every 4 bars."""
    depth = 1.0 if L[1] == BACK else 0.0
    p = per(c, 16)
    g = bump(p - (0.25 + 0.4 * depth), 0.3)
    return 0.04 + 0.45 * g, 0.2 + 0.6 * noise(c["b"] / 32, L[0] + 3)


def gr_drift(c, L):
    """FLOAT: every lamp drifts on its own (8-bar clouds), very low."""
    k = L[0] * 5 + (17 if L[1] == BACK else 0)
    return 0.04 + 0.35 * noise(c["b"] / 32, k), 0.1 + 0.8 * noise(c["b"] / 20, k + 3)


GRAMMAR = {
    "PULSE": [gr_sweep, gr_fan, gr_pump],
    "BROKEN": [gr_hits, gr_swing],
    "WASH": [gr_tide, gr_breathe],
    "FLOAT": [gr_float, gr_drift],
}
for _pool in GRAMMAR.values():
    for _f in _pool:
        _f.around = True


def grammar_for(kind, block, label):
    """The groove's motif for this 8-bar block. Drops of a four-to-the-floor track favour the sweep and pump."""
    pool = GRAMMAR.get(kind) or GRAMMAR["PULSE"]
    if label == "drop" and kind == "PULSE":
        pool = [gr_sweep, gr_pump]
    return pool[block % len(pool)]
