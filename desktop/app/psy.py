"""PSYCHEDELIC add-on: hue morphing on top of any look (RAVE and SET).

Only the hue is moved (same saturation, same level): the lamps never get brighter or darker just because the
colour moves; black stays black, white stays white.

Modes
- DRIFT      the whole look swings round the colour wheel and back, one swing per `bars` (amount = how far).
- AFTERIMAGE successive contrast: at every `bars` line the lamps cut to the opposite colour for a moment.
             Eyes adapted to a colour see its complement unnaturally vivid (the negative afterimage).
             amount = how long the negative holds (1 to 8 beats).
- WHEEL      every lamp sits on the colour wheel at its place around the listener (left window -40 degrees,
             right +40, the wall behind 180 = the complement) and the wheel turns once per `bars`.
             amount = how wide the lamps are spread (100 = their real angles).
- KICK WALK  every kick (every beat in SET MODE) nudges the hue on, up to 30 degrees at amount 100; the walk
             keeps a direction for a while and sometimes turns round. Busy grooves wander, breakdowns rest.
"""
import math
import random

MODES = ["DRIFT", "AFTERIMAGE", "WHEEL", "KICK WALK"]


def rotate(rgb, deg):
    """The same colour with its hue turned by deg degrees, same saturation and same level (brightest channel).
    An equal-lightness OKLCH turn was tried first: on bulbs it turned deep blue into olive and red into a pale
    teal, so the turn keeps the colour as saturated as it was (what bulbs do best)."""
    if not deg or max(rgb) <= 0:
        return rgb
    import colorsys
    h, s, v = colorsys.rgb_to_hsv(*(float(x) / 255 for x in rgb))
    if s < 0.02:
        return rgb                                   # white / grey: no hue to turn
    r, g, b = colorsys.hsv_to_rgb((h + deg / 360.0) % 1.0, s, v)
    return (r * 255, g * 255, b * 255)


class Psy:
    def __init__(self):
        self.walk = 0.0          # KICK WALK: where the hue is going (degrees)
        self.shown = 0.0         # ...and where it is (eased)
        self.dir = 1
        self.count = None

    def offsets(self, cfg, b, ids, angles, kicks, dt):
        """{fixture id: hue offset in degrees} for beat position b."""
        mode = cfg.get("mode", "DRIFT")
        amt = max(0.0, min(100.0, float(cfg.get("amount", 50)))) / 100
        span = 4 * max(1, int(cfg.get("bars", 16)))
        if mode == "DRIFT":
            o = 180 * amt * math.sin(2 * math.pi * b / span)
            return {i: o for i in ids}
        if mode == "AFTERIMAGE":
            hold = 1 + 7 * amt                        # beats
            pos = b % span
            on = pos < hold
            # soft edges (a quarter beat) so quick lamps don't snap; the E27s crossfade by themselves
            e = min(1.0, pos / 0.25, (hold - pos) / 0.25) if on else 0.0
            return {i: 180 * e for i in ids}
        if mode == "WHEEL":
            turn = 360 * (b % span) / span
            return {i: turn + amt * angles.get(i, 0) for i in ids}
        # KICK WALK
        if self.count is None:
            self.count = kicks
        steps = kicks - self.count
        self.count = kicks
        for _ in range(max(0, min(4, steps))):
            if random.random() < 0.12:
                self.dir = -self.dir                 # now and then the walk turns round
            self.walk += self.dir * 30 * amt * (0.6 + 0.4 * random.random())
        self.shown += (self.walk - self.shown) * min(1.0, dt / 0.35)
        return {i: self.shown for i in ids}

    def apply(self, out, cfg, b, angles, kicks, dt):
        if not cfg or not cfg.get("on"):
            return out
        offs = self.offsets(cfg, b, list(out), angles, kicks, dt)
        return {fid: rotate(c, offs.get(fid, 0.0)) for fid, c in out.items()}
