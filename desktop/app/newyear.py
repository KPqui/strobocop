"""NEW YEAR (PLAY): a one-minute build-up to the New Year by this PC's clock, then either darkness to watch the sky or our
own fireworks. Pure light maths: x = seconds from midnight (negative before), one colour per lamp, None = really off."""
import datetime
import math
import random
import time

BUILD = 60
END = {"sky": 620, "fireworks": 120}                     # s after midnight until everything is as before
AMBER, GOLD, CHAMPAGNE = (255, 120, 20), (255, 170, 45), (255, 220, 160)
ROCKETS = (GOLD, CHAMPAGNE, (255, 20, 10), (80, 170, 255), (150, 60, 255))
NIGHT = (0, 6, 30)                                       # the sky between two rockets


def next_new_year(now=None):
    """The coming 1 January, 0:00 by this PC's clock."""
    year = datetime.datetime.fromtimestamp(time.time() if now is None else now).year
    return datetime.datetime(year + 1, 1, 1).timestamp()


def preview_x(e, finale):
    """A preview squeezes the first 50 s into 8, shows the last ten as they are, then a taste of the end.
    None = over."""
    x = -BUILD + e * 50 / 8 if e < 8 else -10 + (e - 8)
    return x if x < (12 if finale == "fireworks" else 4) else None


def _scale(c, k):
    return tuple(v * max(0.0, min(1.0, k)) for v in c)


def light(x, finale, n):
    return [_lamp(x, finale, i, n) for i in range(n)]


def _lamp(x, finale, i, n):
    tick = math.exp(-(x % 1.0) * 4)                      # a soft pulse on every second
    if x < -30:                                          # the second hand: one lamp after the other
        if i == int(x + BUILD) % n:
            return _scale(AMBER, (0.3 + 0.4 * (x + BUILD) / 30) * (0.5 + 0.5 * tick))
        return _scale(AMBER, 0.05)
    if x < -10:                                          # the glass fills with gold
        u = (x + 30) / 20
        if i <= u * n:
            return _scale(GOLD, (0.35 + 0.3 * u) * (0.7 + 0.3 * tick))
        return _scale(AMBER, 0.05)
    if x < -0.6:                                         # ten, nine ... everybody, brighter each time
        u = (x + 10) / 10
        c = tuple(a + (b - a) * u for a, b in zip(GOLD, CHAMPAGNE))
        return _scale(c, (0.4 + 0.6 * u) * (0.35 + 0.65 * tick))
    if x < 0:
        return None                                      # one breath in the dark
    if finale == "sky":
        return None if x < 600 else _scale(GOLD, 0.4 * (x - 600) / 20)
    if x < 1.5:
        return _scale(CHAMPAGNE, 1 - x / 3)
    if x >= 90:                                          # embers
        return _scale(GOLD, 0.4 + 0.12 * math.sin(x * 1.3 + i))
    best, col = 0.0, NIGHT
    last = int((x - 1.5) * 2)                            # a rocket every half second
    for j in range(max(0, last - 7), last + 1):
        r = random.Random(j * 104729 + 7)
        at, c = r.randrange(n), ROCKETS[r.randrange(len(ROCKETS))]
        age, reach = x - 1.5 - j / 2, 1.0
        if at != i:
            if abs(at - i) != 1:
                continue
            age, reach = age - 0.18, 0.45                # the sparks reach the lamps beside it
        if age < 0:
            continue
        k = reach * min(1.0, age / 0.12) * math.exp(-age / 0.9)
        if age > 0.4:
            k *= 0.75 + 0.25 * random.Random(j * 31 + int(age * 12)).random()      # crackle
        if k > best:
            best, col = k, c
    return _scale(col, best) if best > 0.08 else NIGHT
