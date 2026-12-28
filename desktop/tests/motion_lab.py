"""A simulated flat with people in it: how well do different ways to do motion light work?   python motion_lab.py [days]

What the lamps do is ASSUMED (nobody measured it here yet): somebody is noticed after 0.5-3 s, "nobody" comes 60 s after the
last movement noticed, somebody sitting still moves enough to be noticed every 45 s on average. Compare the ways with
each other, don't take the numbers as a promise."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app" / "device"))
from motion import Flow  # noqa: E402

ROOMS = ("music", "kitchen", "bedroom")


def evening(rnd, people):
    """[(t0, t1, place)] per person for 6 h; "out" = bathroom or away. Between two places 4-9 s in the corridor."""
    out = []
    for _ in range(people):
        t, at, way = 0.0, rnd.choice(ROOMS), []
        while t < 6 * 3600:
            stay = rnd.choice((rnd.uniform(20, 180), rnd.uniform(300, 1500), rnd.uniform(1800, 5400)))
            way.append((t, t + stay, at))
            t += stay
            walk = rnd.uniform(4, 9)
            way.append((t, t + walk, "corridor"))
            t += walk
            at = rnd.choice([r for r in ROOMS + ("out",) if r != at])
        out.append(way)
    return out


def sensing(rnd, ways, zones, still=45.0, slow=3.0, leak=0.0):
    """[(t, zone, somebody)] as the lamps would report it. zones = the places they can watch. leak =
    how much of the movement in the music room the corridor zone notices too (it shares a lamp there)."""
    ev = []
    for z in zones:
        marks = []
        for way in ways:
            for a, b, p in way:
                near = leak if z == "corridor" and p == "music" else 0.0
                if p != z and not near:
                    continue
                t = a + rnd.uniform(0.5, slow)
                while t < b:
                    if p == z or rnd.random() < near:
                        marks.append(t)
                    busy = t - a < 20 or b - t < 5                # walking in and out is easy to notice
                    t += rnd.uniform(1, 4) if busy else min(rnd.expovariate(1 / still), max(1.0, b - 4 - t))
        marks.sort()
        on = None
        for t in marks:
            if on is not None and t - on > 60:
                ev.append((on + 60, z, False))
            ev.append((t, z, True))
            on = t
        if on is not None:
            ev.append((on + 60, z, False))
    return sorted(ev)


class Plain:
    """What the WiZ app does by itself: every zone for its own room, nothing for the corridor."""
    def __init__(self):
        self.on = {}

    def event(self, z, s, t):
        self.on[z] = s

    def lit(self, t):
        return [z for z, s in self.on.items() if s]


class LateCorridor(Plain):
    """Without sensing in the corridor: light it when a room is reported empty."""
    until = 0

    def event(self, z, s, t):
        super().event(z, s, t)
        if not s:
            self.until = t + 60

    def lit(self, t):
        return super().lit(t) + (["corridor"] if t < self.until else [])


def score(make, zones, days, people, seed=1, **world):
    rnd = random.Random(seed)
    walks = good = sat = dark = waste = lit_s = 0
    for _ in range(days):
        ways = evening(rnd, people)
        ev, brain, i = sensing(rnd, ways, zones, **world), make(), 0
        entered = {}
        for t in range(0, 6 * 3600):
            while i < len(ev) and ev[i][0] <= t:
                brain.event(ev[i][1], ev[i][2], ev[i][0])
                i += 1
            lit = brain.lit(t)
            at = {}
            for k, way in enumerate(ways):
                while way and way[0][1] <= t:
                    way.pop(0)
                if way:
                    at.setdefault(way[0][2], []).append(t - way[0][0])
                    if way[0][2] == "corridor":
                        entered.setdefault((k, way[0][0]), []).append("corridor" in lit)
            for r in ROOMS:
                if r in at and max(at[r]) > 5:
                    sat += 1
                    dark += r not in lit
            for r in lit:
                lit_s += 1
                waste += r not in at
        walks += len(entered)
        good += sum(sum(x) >= len(x) / 2 for x in entered.values())
    return {"corridor lit while walking through %": round(100 * good / max(1, walks)),
            "in the dark while sitting there %": round(100 * dark / max(1, sat), 1),
            "light with nobody there %": round(100 * waste / max(1, lit_s))}


WAYS = {"WiZ alone": (Plain, ROOMS), "corridor lit when a room is empty": (LateCorridor, ROOMS),
        "rooms only (LIGHT FOLLOWS ME)": (lambda: Flow(ROOMS, None), ROOMS),
        "whole flat, corridor sensed": (lambda: Flow(ROOMS), ROOMS + ("corridor",))}

if __name__ == "__main__":
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    worlds = {"as assumed": {}, "sensing twice as slow": {"slow": 6.0}, "people sit very still": {"still": 150.0},
              "corridor zone also hears the music room": {"leak": 0.3}}
    print("%-42s%-36s%10s%10s%10s" % ("", "", "corridor", "in dark", "wasted"))
    for people in (1, 2):
        for w, world in worlds.items():
            for name, (make, zones) in WAYS.items():
                r = list(score(make, zones, days, people, **world).values())
                print("%d  %-39s%-36s%8s %%%8s %%%8s %%" % (people, w, name, *r))
