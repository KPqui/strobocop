"""SUNDOWN, VACATION and simple light control without the PC: runs on an ESP32 with MicroPython.

The PC works out a year of evenings in advance (setup_device.py) and writes them here:
  sundown.txt  "<unix time> 0 <level 0-100> <r> <g> <b>" per line, sorted: the same light for every lamp
  plan.txt     "<unix time> <lamp number> <level 0-100>": VACATION, level 0 = off, " 1 1 1" behind it = plays TV.
               After the last line: all off.
  conf.json    lamps, Wi-Fi, pins, page key (private, never in the repo)
This file plays them back, slowly: it connects to one lamp, tells it its light, and lets it go again. A phone in the
home Wi-Fi can change rooms on page.html. While STROBOCOP runs on the PC, the PC has the lamps and this steps back.
Whoever touches the lights last has them: a tap on the page takes them, a tap in STROBOCOP takes them back.
"""
import asyncio
import hashlib
import json
import math
import os
import time

CHAR = "00010203-0405-0607-0809-0a0b0c0d2b11"
SERVICE = "00010203-0405-0607-0809-0a0b0c0d1910"
WARM = (255, 160, 80)
REFRESH = 1800            # s: every lamp is told its light again this often (a lamp forgets it in a power cut)
RETRY = (60, 120, 300, 600)   # s until a lamp that didn't answer is tried again
EPOCH = 946684800 if time.gmtime(0)[0] == 2000 else 0      # ESP32 counts from 2000, the plan from 1970
HOLD = 12 * 3600          # s: a room set by hand goes back to SUNDOWN after this
FLIP, FLICK = 3600, 300   # s: switched off and on at the wall, the lamp's room has light this long: on VACATION full white, else as SUNDOWN
SILENT = 6                # questions in a row a lamp left open (one every 1-2 s): its power was off
PC_GONE = 45              # s without a sign of STROBOCOP on the PC (it sends one every 10 s) until the lamps are ours again
OFF = (0, (0, 0, 0))      # a light is (level 0-100, (r, g, b) at full strength)
COLOURS = {"warm": WARM, "white": (255, 214, 170), "red": (255, 0, 0), "pink": (255, 0, 96), "violet": (122, 0, 255),
           "blue": (0, 60, 255), "teal": (0, 200, 180), "green": (0, 255, 80), "full": (255, 200, 145, 3600), "day": (255, 228, 206, 5000)}
# a colour with a fourth number (K) is the lamp's own white: as bright as it can, whatever its usual maximum
WHITES = ((2200, 147, 44), (2700, 169, 87), (3600, 200, 145), (5000, 228, 206), (6500, 249, 253))      # K, green, blue
FADE = 17                 # steps of 0.3 s (5 s): a lamp that changes by itself does it softly
TV = (1, 1, 1)            # a lamp with this colour plays TV: a new picture every few seconds
SHOTS = ((30, (150, 175, 255)), (14, (120, 150, 255)), (48, (190, 205, 255)), (24, (255, 190, 130)), (40, (150, 175, 255)),
         (18, (255, 120, 80)), (34, (140, 220, 170)))
SCENES = {"cosy": (85, (255, 146, 39)), "daylight": (100, (255, 219, 186)), "moonlight": (76, (61, 91, 255)),
          "velvet": (75, (255, 23, 84)), "rouge": (80, (255, 8, 0))}                               # as on HOME in STROBOCOP (a test compares them)
# the Party and String lights of HOME, with their movements (a test compares them): level, colours, movement, its seconds
# and depth in %. The box says about five steps a second (glide()); the lamps follow about six cleanly.
MOVING = {"golden": (95, ((255, 154, 48), (255, 180, 90), (255, 122, 32)), "rotate", 90, 0),
          "aperitivo": (93, ((255, 90, 40), (255, 160, 96), (255, 106, 72)), "rotate", 75, 0),
          "cocktail": (90, ((255, 42, 24), (255, 138, 40), (255, 58, 72)), "rotate", 60, 0),
          "bluehour": (92, ((24, 80, 255), (255, 154, 48)), "breathe", 24, 30),
          "fairy": (92, ((255, 146, 39),), "twinkle", 9, 70),
          "champagne": (97, ((255, 177, 110),), "twinkle", 5, 60),
          "candle": (92, ((255, 154, 40), (255, 26, 8)), "twinkle", 8, 65),
          "winter": (92, ((32, 64, 255), (255, 160, 48)), "twinkle", 10, 65),
          "wandering": (92, ((255, 138, 32),), "wander", 30, 75),
          "jewel": (93, ((255, 16, 48), (16, 192, 96), (24, 72, 255), (255, 160, 24), (144, 24, 224)), "twinkle", 7, 70),
          "peacock": (93, ((0, 192, 160), (24, 56, 224), (128, 16, 200), (208, 16, 112)), "rotate", 24, 0),
          "flash": (65, ((255, 138, 32),), "sparkle", 4, 100)}
# the movements HOME lays over a scene: how, seconds, depth % (a test compares them too)
MOVES = {"breathing": ("breathe", 12, 45), "focus": ("focus", 40, 85), "golden": ("golden", 17, 65), "candle": ("candle", 1, 40),
         "tide": ("tide", 18, 70), "wander": ("wander", 30, 75), "twinkle": ("twinkle", 8, 70), "drift": ("drift", 40, 50),
         "sparkle": ("sparkle", 4, 90)}
STEP = 30                 # s: in an effect every lamp moves on to the next colour this often
EFFECTS = {"embers": ((255, 60, 0), (255, 110, 20), (200, 16, 0)), "sea": ((0, 60, 255), (0, 200, 180), (0, 20, 200)),
           "night": ((122, 0, 255), (255, 0, 96), (0, 60, 255))}
PARTS = ("player.py", "hardware.py", "page.html", "lamps.json", "plan.txt", "sundown.txt")     # may come over Wi-Fi
WDT_MS = 120000           # the chip restarts itself if the loop hangs this long


def packet(*data):
    b = bytearray(data) + bytearray(19 - len(data))
    x = 0
    for v in b:
        x ^= v
    return bytes(b) + bytes([x])


def full_strength(hexa):
    """"ff8040" -> (255, 128, 64), brought up to full strength: how bright it is, is the level's business."""
    c = [int(hexa[k:k + 2], 16) for k in (0, 2, 4)]
    m = max(c) or 1
    return tuple([x * 255 // m for x in c]) if max(c) else (255, 255, 255)


def white(name):
    """"k2700" -> the lamp's own white at 2700 K, None = not such a name."""
    if name[:1] != "k" or not name[1:].isdigit():
        return None
    k = max(2200, min(6500, int(name[1:])))
    for (a, g, b), (c, g2, b2) in zip(WHITES, WHITES[1:]):
        if k <= c:
            x = (k - a) / (c - a)
            return 255, round(g + (g2 - g) * x), round(b + (b2 - b) * x), k


def fit(lamp, light):
    """This lamp's range (lowest .. highest) and COLOUR BALANCE, as set in STROBOCOP."""
    level, rgb = light
    if len(rgb) > 3:
        return level, rgb[:3]                      # full light is full, whatever the lamp usually gives
    m = max(rgb)                               # the balance is for warm light only, see balance() in engine.py
    k = max(0, min(1, ((rgb[0] - rgb[2]) / m - 0.3) / 0.3)) if m else 0
    high = lamp.get("trim", 100)
    low = min(lamp.get("low", 0), high) * min(1, level / 4)      # as in engine.py: a fade to black still ends in black
    return low + (high - low) * level / 100 if level else 0, [c * (1 - k * (1 - g / 100)) for c, g in zip(rgb, lamp.get("gain") or (100, 100, 100))]


def govee_packets(lamp, light):
    """The same commands as drivers/govee_ble.py: power, colour at full strength, brightness."""
    level, rgb = fit(lamp, light)
    if not level:
        return [packet(0x33, 0x01, 0)]
    v, (r, g, b) = lamp.get("color_cmd") or "B", [round(c) for c in rgb]
    col = (packet(0x33, 0x05, 0x02, r, g, b) if v == "A"
           else packet(0x33, 0x05, 0x15, 0x01, r, g, b, 0, 0, 0, 0, 0, 0xFF, 0xFF) if v == "C"
           else packet(0x33, 0x05, 0x0D, r, g, b))
    scale = lamp.get("bri_scale") or (100 if v == "B" else 255)
    return [packet(0x33, 0x01, 1), col, packet(0x33, 0x04, max(1, min(scale, round(level * scale / 100))))]


def wiz_params(lamp, light):
    """The same light as pilot() in drivers/wiz.py (a test compares them)."""
    level, rgb = fit(lamp, light)
    x = level / 100 * max(rgb) / 255
    if x < 0.005:
        return {"state": False}
    if len(light[1]) > 3:                      # much brighter than any mix
        return {"state": True, "temp": light[1][3], "dimming": round(10 + 0.9 * level)}
    m = max(rgb)
    col = [c * 255 / m for c in rgb]
    if x < 0.06:
        col, pct = [c * (x / 0.06) ** 1.5 for c in col], 10
    else:
        pct = 10 + 90 * ((x - 0.06) / 0.94) ** 0.6
    w = min(col)
    r, g, b = [round(c - w) for c in col]
    p = {"state": True, "r": r, "g": g, "b": b, "dimming": max(10, min(100, round(pct)))}
    if w >= 1:
        cool = min(1, rgb[2] / max(1e-6, rgb[0])) ** 2
        t = w * lamp.get("tint", 0) / 100 * (1 - 2 * cool) if cool < 0.5 else 0
        p["w"], p["r"], p["g"] = round(w - t), min(255, r + round(t)), min(255, g + round(t * 0.42))
        if cool * w >= 1:
            p["c"] = round(w * cool)
    if not (r or g or b or "w" in p):
        p["r"] = p["g"] = p["b"] = 1
    return p


def shown_as(p):
    """A lamp's answer to getPilot as a light (level, colour): wiz_params the other way round, near enough to fade from."""
    if not p.get("state"):
        return OFF
    pct = p.get("dimming", 100)
    if p.get("temp"):
        return max(1, min(100, round((pct - 10) / 0.9))), white("k%d" % p["temp"]) or WARM
    rgb = [p.get(k, 0) + p.get("w", 0) for k in "rgb"]
    m = max(rgb)
    x = 0.06 + 0.94 * ((pct - 10) / 90) ** (1 / 0.6) if pct > 10 else 0.06 * (m / 255) ** (1 / 1.5)
    return max(1, min(100, round(100 * x))), tuple([min(255, v * 255 // m) for v in rgb]) if m else (255, 255, 255)


def far_apart(a, b):
    """Would going from light a to light b at once be seen as a jump?"""
    return abs(a[0] - b[0]) > 8 or bool(a[0] and b[0]) and max([abs(p - q) for p, q in zip(a[1], b[1])]) > 60


def turned(rgb, deg):
    """The colour turned round the colour circle by deg; white stays white."""
    hi, lo = max(rgb), min(rgb)
    if hi == lo:
        return rgb
    r, g, b = rgb
    h = ((g - b) / (hi - lo) if hi == r else (b - r) / (hi - lo) + 2 if hi == g else (r - g) / (hi - lo) + 4) + deg / 60
    return tuple([round(lo + (hi - lo) * max(0, min(1, abs((h + q) % 6 - 3) - 1))) for q in (0, 4, 2)])


def moving(how, per, depth, cols, level, i, n, t):
    """(level, colour) of lamp i of n under a movement at time t (seconds): the maths of engine.py's movements."""
    rgb, k, d = cols[i % len(cols)], 1.0, min(1, depth / 100)
    w = 2 * math.pi * t / per
    if how == "rotate":                    # the colours travel from lamp to lamp
        pos = (t / per * n + i) % n
        j, x = int(pos), pos - int(pos)
        x = x * x * (3 - 2 * x)
        a, b = cols[j % len(cols)], cols[(j + 1) % n % len(cols)]
        rgb = tuple([round(p + (q - p) * x) for p, q in zip(a, b)])
    elif how in ("breathe", "tide"):       # all swell together, or one wave rolls through
        k = 1 - d * 0.5 * (1 - math.sin(w - i * (2 * math.pi / n if how == "tide" else 0.2)))
    elif how == "twinkle":                 # every lamp softly up and down in its own time
        k = 1 - d * (0.5 - 0.5 * math.sin(w / (0.7 + 0.6 * (i * 0.618 % 1)) + i * 2.4))
    elif how == "wander":                  # one glow goes from lamp to lamp
        away = abs((t / per * n - i + n / 2) % n - n / 2)
        k = 1 - d + d * max(0.0, 1 - away / 2) ** 2
    elif how == "focus":                   # some lamps sink while others rise
        v = min(1.0, max(0.0, math.sin(w + 2 * math.pi * (i * 0.618 % 1)) * 1.7 + 0.5))
        k = 1 - d * (1 - v * v * (3 - 2 * v))
    elif how == "golden":                  # two waves in the golden ratio: it never repeats
        k = 1 - d * 0.5 * (1 - (math.sin(w + i * 2.4) + math.sin(w / 1.618 + i * 3.9)) / 2)
    elif how == "candle":                  # a restless shimmer
        k = 1 - d * 0.5 * (1 - (math.sin(t * 2.3 + i * 5.1) * math.sin(t * 3.7 + i * 1.7) + 0.5 * math.sin(t * 6.1 + i * 2.9)) / 1.5)
    elif how == "drift":                   # the colour sways around itself
        rgb = turned(rgb, 60 * d * math.sin(w - i * 0.5))
    elif i == int(int(t / per) * 0.618034 % 1 * n) and t % per < 1.5:     # sparkle: now and then one lamp flares
        return round(level + (100 - level) * d), tuple([round(c + (x - c) * d) for c, x in zip(rgb, (255, 215, 160))])
    return max(1, round(level * k)), rgb


def between(a, b, x):
    """The light on the way from a to b, x = 0..1."""
    ca, cb = a[1] if a[0] else b[1], b[1] if b[0] else a[1]
    return max(1, round(a[0] + (b[0] - a[0]) * x)), ca if ca == cb else tuple([round(p + (q - p) * x) for p, q in zip(ca, cb)])


def hexed(b):
    return "".join(["%02x" % x for x in b])


def sign(secret, *parts):
    """HMAC-SHA256, the same as sign() in update.py."""
    k = secret.encode()                        # 64 characters, exactly one block
    inner = hashlib.sha256(bytes([x ^ 0x36 for x in k]))
    inner.update(" ".join([str(p) for p in parts]).encode())
    return hexed(hashlib.sha256(bytes([x ^ 0x5C for x in k]) + inner.digest()).digest())


def drop(name):
    try:
        os.remove(name)
    except OSError:
        pass


def read(name, default=None):
    try:
        with open(name) as f:
            return f.read()
    except OSError:
        return default


def write(name, text):
    try:
        with open(name, "w") as f:
            f.write(text)
    except OSError as ex:
        print("could not write", name, ex)


class Plan:
    """A plan file read line by line, so a year of evenings needs no memory. The file is only open while it is read."""
    def __init__(self, name="plan.txt"):
        self.name = name
        self.t = None

    def at(self, t):
        """{lamp number: light} at unix time t."""
        if self.t is None or t < self.t or t - self.t > 86400:      # first use, or the clock was changed: search
            self.state, self.pos, self.next = {}, self.find(t - 2 * 86400), 0     # everything is off every morning
        self.t = t
        if self.next is None or t < self.next:
            return self.state
        with open(self.name) as f:
            f.seek(self.pos)
            while True:
                line = f.readline()
                if not line:
                    self.next = None           # nothing left: everything is off by now
                    return self.state
                try:
                    a, i, lv, *rgb = [int(x) for x in line.split()]
                except ValueError:             # a damaged line costs one change, not the evening
                    a = None
                if a is not None:
                    if a > t:
                        self.next = a
                        return self.state
                    self.state[i] = (lv, tuple(rgb) if len(rgb) == 3 else WARM) if lv else OFF
                self.pos += len(line)

    def next_light(self, t):
        """When the first lamp goes on after t, None = no evenings left."""
        with open(self.name) as f:
            f.seek(self.find(t))
            for line in f:
                try:
                    a, _, lv = [int(x) for x in line.split()[:3]]
                except ValueError:
                    continue
                if a > t and lv:
                    return a
        return None

    def evening(self, t, lines=None):
        """(first light, lights out) of the evening at t: until 4 h after lights out it is still the last one.
        lines = a list that gets the whole evening, [[t, level, r, g, b]]."""
        on = None
        with open(self.name) as f:
            f.seek(self.find(t - 86400))
            for line in f:
                try:
                    a, _, lv, *rgb = [int(x) for x in line.split()]
                except ValueError:
                    continue
                if lines is not None:
                    if on is None:
                        lines[:] = []
                    lines.append([a, lv] + rgb)
                if lv and on is None:
                    on = a
                elif not lv:
                    if on is not None and a > t - 4 * 3600:
                        return on, a
                    on = None
        return None

    def find(self, t):
        """Position of a line shortly before unix time t (halving the file, so a restart doesn't read a year)."""
        with open(self.name) as f:
            lo, hi = 0, f.seek(0, 2)
            while hi - lo > 2000:
                f.seek((lo + hi) // 2)
                f.readline()
                p = f.tell()
                try:
                    early = int(f.readline().split()[0]) < t
                except (ValueError, IndexError):
                    early = False
                if early and p < hi:
                    lo = p
                else:
                    hi = (lo + hi) // 2
        return lo


class Player:
    def __init__(self, conf, hw):
        self.conf, self.hw = conf, hw
        try:
            conf["lamps"] = json.loads(read("lamps.json") or "x")         # newer than the ones from the USB setup
        except ValueError:
            pass
        self.nonce, self.got, self.news = None, set(), -1e9
        self.lamps = conf["lamps"]
        self.plan, self.sun = Plan(), Plan("sundown.txt")
        self.away = read("away.flag") is not None                   # VACATION instead of SUNDOWN
        self.eve = read("eve.flag") is not None                     # scenes dim with the evening and go out at bedtime
        self.nights = set()                    # lamps given a scene after bedtime: a night light, as it is
        how = (read("move.txt") or "- 100").split()
        self.move = how[0] if how[0] in MOVES else ""        # the movement laid over whatever scene is on
        self.amount = max(25, min(175, int(how[1])))         # and how strong movements are, %
        self.top = (None, 0, 1)                # (the evening, when it is brightest, how bright)
        self.tonight = self.moved(read("tonight.txt", "")) or (0, 0, 0, 0)
        self.untold = False                    # tonight was moved here and the PC doesn't know yet
        self.night = None                      # (first light, lights out) of the usual evening
        self.rooms = []
        for l in self.lamps:
            if l.get("room") not in self.rooms:
                self.rooms.append(l.get("room"))
        self.own = {}                          # lamp number -> (level, colour or effect name, when): set by hand
        self.timer = {}                        # lamp number -> (from, seconds, light at that moment): fades to off
        self.breath = set()                    # lamps whose light breathes softly
        self.fresh = set()                     # lamps somebody is waiting for
        self.picked = set()                    # lamps just set by hand: they don't fade
        self.lent = True                       # somebody else set the lamps (the PC, or power just came back)
        self.taps = 0
        self.wiz = [i for i, l in enumerate(self.lamps) if l["kind"] == "wiz"]
        self.open = {}                         # lamp number -> questions it left open
        self.turn = 0
        self.blind = -1e9                      # when no lamp at all answered (router off?)
        self.pc = None                         # when STROBOCOP on the PC was last heard
        self.took, self.said = False, -1e9     # taken over on the page; when the PC was last told so
        self.told = {}                         # lamp number -> (light, when)
        self.fails = {}                        # lamp number -> (count, when)
        self.on = read("off.flag") is None
        try:                                   # HAND TO WIZ: (1/0, unix time of that choice), the same on the PC
            self.free, self.free_t = [int(x) for x in read("free.txt").split()]
        except (AttributeError, ValueError):
            self.free, self.free_t = 0, 0
        self.clock = None                      # "wifi", "battery", "saved" or None: how the time was found

    def start_time(self):
        """Time after switching on: the battery clock if there is one, else the last time written to flash (late by as
        long as the power was gone). Wi-Fi time replaces it as soon as it answers."""
        lo = self.conf["made"]
        t = self.hw.rtc_time()
        if t and t >= lo:
            self.hw.set_time(t)
            self.clock = "battery"
            return
        try:
            t = max(lo, int(read("time.txt", "0")))
        except ValueError:
            t = lo
        if self.hw.now() < t:                  # after a soft restart the running clock is still right
            self.hw.set_time(t)
        self.clock = "saved"

    async def ask_time(self):
        t = await self.hw.wifi_time()
        if t and t >= self.conf["made"]:       # a nonsense answer is ignored
            self.hw.set_time(t)
            self.hw.set_rtc(t)
            self.clock = "wifi"
            return True
        return False

    def moved(self, text):
        """"<from> <usual> <bed> <usual bed>" from tonight() in export.py as numbers, None = nonsense."""
        try:
            a, b, c, d = x = tuple([int(v) for v in text.split()])
        except ValueError:
            return None
        return x if not any(x) or a < c and b < d else None

    def evening(self, now):
        """Where in the usual evening we are, if bedtime was moved for tonight."""
        a, b, c, d = self.tonight
        if not a <= now < c + 3 * 3600:
            return now
        return b + (now - a) * (d - b) // (c - a) if now < c else d + now - c

    def curve(self):
        """Tonight's light for the page, at the times it really happens."""
        now, c = self.hw.now(), []
        u = self.evening(now)
        if self.away or not self.sun.evening(u, c):
            c = []
        (a, b, to, d), ends = self.tonight, self.off_at(now)
        if c and ends and ends[0] != ends[1]:  # bedtime was moved for tonight
            for x in c:
                x[0] = x[0] if x[0] < b else a + (x[0] - b) * (to - a) // (d - b) if x[0] < d else to + x[0] - d
        return {"now": now, "c": c}

    def usual(self, u):
        """(first light, lights out) of the usual evening at u, None = no evenings left."""
        if not self.night or not self.night[1] - 72000 < u < self.night[1] + 14400:
            try:
                self.night = self.sun.evening(u)
            except OSError:
                self.night = None
        return self.night

    def off_at(self, now):
        """When the lights go out tonight and when they usually do."""
        night = self.usual(self.evening(now))
        if not night:
            return None
        a, b, c, d = self.tonight
        off = night[1]
        if now < c + 3 * 3600 and b < off + 3600 and d > night[0]:       # moved, and it is this evening
            return (a + (off - b) * (c - a) // (d - b) if off < d else c + off - d), off
        return off, off

    def shift(self, mins, now):
        """LATER / EARLIER TONIGHT, as bed_shift in engine.py: from now on the evening is stretched to the new end.
        0 = back to the usual one."""
        ends = self.off_at(now)
        if not ends:
            return
        (on, usual), u = self.usual(self.evening(now)), self.evening(now)
        off = max(usual - 3 * 3600, min(usual + 6 * 3600, ends[0] + mins * 60 if mins else usual), now + 900)
        a, b = (now, u) if u > on else (on, on)
        if u >= usual:                         # already dark: back to the deep late colours
            if mins <= 0:
                return
            b, off = usual - 2700, max(off, now + 1800)
        self.tonight = (0, 0, 0, 0) if b == on and off == usual else (a, b, off, usual)
        write("tonight.txt", " ".join([str(x) for x in self.tonight]))
        self.untold = True
        self.tell_tonight()

    def tell_tonight(self):
        self.hw.tell_pc("bed %d %d %d %d" % self.tonight)

    def wanted(self, now):
        """[light] of every lamp now."""
        plan = self.plan.at(now) if self.away else self.sun.at(self.evening(now))
        out = []
        for i in range(len(self.lamps)):
            if i in self.timer:
                t, secs, (level, rgb) = self.timer[i]
                left = 1 - (now - t) / secs
                if 0 < left <= 1:
                    out.append((max(1, round(level * left)), rgb))
                    continue
                del self.timer[i]
                self.own[i] = (0, "warm", now)
            level, name, t = self.own.get(i, (0, None, 0))
            if name and not 0 <= now - t < HOLD:
                del self.own[i]
                name = None
            if name == "keep":                 # as STROBOCOP left it
                out.append(None)
            elif not name:
                light = plan.get(i if self.away else 0, OFF)
                out.append(SHOTS[now // 4 * 5 % len(SHOTS)] if light[1] == TV else light)
            elif not level:
                out.append(OFF)
            else:
                fx = EFFECTS.get(name)
                if self.eve and not self.away and (name in SCENES or name in MOVING or fx):    # FOLLOW THE EVENING (scenes only)
                    k = self.dim(now, i)
                    if k is None:              # it was on when bedtime came: the evening is over, SUNDOWN again
                        del self.own[i]
                        self.breath.discard(i)
                        out.append(plan.get(0, OFF))
                        continue
                    level = max(1, round(level * k))
                if i in self.breath:           # up and down by a seventh in 14 s, every lamp a little later than the one before
                    level = max(1, min(100, round(level * (1 + 0.14 * math.sin(now * 0.449 + i * 0.8)))))
                if name in MOVING or self.move and (name in SCENES or fx):
                    how, per, depth = MOVES[self.move] if self.move else MOVING[name][2:]
                    cols = MOVING[name][1] if name in MOVING else (fx[(now // STEP + i) % len(fx)],) if fx else (SCENES[name][1],)
                    out.append(moving(how, per, depth * self.amount / 100, cols, level, i, len(self.lamps), self.hw.uptime()))
                    continue
                out.append((level, fx[(now // STEP + i) % len(fx)] if fx else COLOURS.get(name) or name in SCENES and SCENES[name][1] or white(name) or full_strength(name)))
        return out

    def lively(self, i):
        """Is this lamp's light moving?"""
        o = self.own.get(i)
        return bool(o and o[0] and (o[1] in MOVING or self.move and (o[1] in SCENES or o[1] in EFFECTS)))

    def dim(self, now, i):
        """As evening_factor() in engine.py: what is left of lamp i's scene, 1 by day, down SUNDOWN's evening; None = lights
        out came while it was on."""
        u = self.evening(now)
        night = self.usual(u)
        if not night:
            return 1
        first, off = night
        if i in self.nights:
            if u < first or u >= off:
                return 0.35
            self.nights.discard(i)             # the next evening has begun
        if u >= off:
            return None
        if u < first:
            return 1
        if self.top[0] != night:
            lines = []
            self.sun.evening(u, lines)
            best = max(lines, key=lambda x: x[1]) if lines else (u, 1)
            self.top = (night, best[0], best[1] or 1)
        return 1 if u <= self.top[1] else min(1, self.sun.at(u).get(0, OFF)[0] / self.top[2])

    def due(self, now):
        """The lamps to talk to now, [(lamp number, light)]: those somebody waits for first (the quick Wi-Fi ones before
        the Bluetooth ones), then longest waiting first."""
        out = []
        for i, lv in enumerate(self.wanted(now)):
            if lv is None:
                continue
            n, t = self.fails.get(i, (0, 0))
            if n and 0 <= now - t < RETRY[min(n, len(RETRY)) - 1]:
                continue
            told = self.told.get(i)
            if told is None or told[0] != lv or not 0 <= now - told[1] < REFRESH:
                out.append((i not in self.fresh, i in self.fresh and self.lamps[i]["kind"] != "wiz", told[1] if told else 0, i, lv))
        return [x[3:] for x in sorted(out)]

    async def tell(self, i, light):
        lamp = self.lamps[i]
        if lamp["kind"] == "wiz":
            return await self.tell_wiz([(i, light)])
        try:
            ok = await self.hw.govee(lamp, govee_packets(lamp, light))
        except Exception as ex:                # not in reach, radio error: next lamp, try again later
            print(lamp["name"], "not reached:", type(ex).__name__, ex)
            ok = False
        self.note(i, light, ok)
        return ok

    async def tell_wiz(self, todo):
        """All Wi-Fi lamps at the same moment."""
        try:
            done = await self.hw.wiz({self.lamps[i]["mac"]: wiz_params(self.lamps[i], light) for i, light in todo})
        except Exception as ex:
            print("Wi-Fi lamps not reached:", type(ex).__name__, ex)
            done = ()
        for i, light in todo:
            self.note(i, light, self.lamps[i]["mac"] in done)
        return len(done) == len(todo)

    def note(self, i, light, ok):
        now = self.hw.now()
        if ok:
            self.told[i] = (light, now)
            self.fails.pop(i, None)
        else:
            self.fails[i] = (self.fails.get(i, (0, 0))[0] + 1, now)

    def toggle(self):
        """The button: off = this device leaves the lamps alone (somebody is home)."""
        if self.free:                          # handed to WiZ: the button takes them back
            self.set_free(0)
            self.hw.tell_pc("wiz 0 %d" % self.free_t)
            if self.on:
                return
        self.on = not self.on
        if self.on:
            self.hw.remove("off.flag")
            self.told, self.fails = {}, {}
        else:
            write("off.flag", "1")

    def set_free(self, on, t=None):
        """HAND TO WIZ: not a word to the lamps until somebody takes them back."""
        self.free, self.free_t = int(on), t or max(self.hw.now(), self.free_t + 1)
        write("free.txt", "%d %d" % (self.free, self.free_t))
        self.took, self.own, self.timer, self.breath = False, {}, {}, set()
        self.told, self.fails, self.open = {}, {}, {}
        self.taps += 1

    def pc_here(self):
        return self.pc is not None and self.hw.uptime() - self.pc < PC_GONE

    def step_back(self):
        """The PC has the lamps: from here on nobody knows what they show."""
        self.pc = self.hw.uptime()
        self.told, self.fails = {}, {}
        if not self.took:
            self.own, self.timer, self.breath = {}, {}, set()

    def do(self, a):
        """One tap on the page. lamp or room = numbers, or nothing for all; set = auto, off, a level, a colour, a white or an effect."""
        what = a.get("set", "")
        if "free" in a:
            self.set_free(a["free"] == "1")
            self.hw.tell_pc("wiz %d %d" % (self.free, self.free_t))
            return
        if self.free:                          # nothing else works until they are taken back
            return
        if "pc" in a:
            self.took, self.said = a["pc"] == "take", -1e9
            if not self.took:
                self.hw.tell_pc("back")
                self.step_back()               # at once; if the PC is off after all, this runs out
            return
        if "move" in a or "amount" in a:       # settings of this box too
            if "move" in a:
                self.move = a["move"] if a["move"] in MOVES else ""
            if "amount" in a:
                self.amount = max(25, min(175, int(a["amount"])))
            write("move.txt", "%s %d" % (self.move or "-", self.amount))
            self.taps += 1
            return
        if "eve" in a:                         # a setting of this box: it takes no lamps from the PC
            self.eve = a["eve"] == "1"
            if self.eve:
                write("eve.flag", "1")
            else:
                self.hw.remove("eve.flag")
            self.taps += 1
            return
        if "bed" in a:
            self.shift(int(a["bed"]), self.hw.now())
            self.taps += 1
            return
        if self.pc_here() and not self.took:   # the tap takes the lamps; the PC answers "yours" in a moment
            self.took, self.said = True, self.hw.uptime()
            self.hw.tell_pc("grab")
        if "away" in a:
            self.away = a["away"] == "1"
            if self.away:
                write("away.flag", "1")
            else:
                self.hw.remove("away.flag")
            self.own = {}
            what = "auto"
        if len(what) == 6 and what not in EFFECTS and what not in SCENES and what not in MOVING:
            full_strength(what)                # any colour from the circle; nonsense is refused here
        self.taps += 1
        rooms = [self.rooms[int(x)] for x in a["room"].split(",")] if a.get("room") else self.rooms
        only = [int(x) for x in a["lamp"].split(",")] if a.get("lamp") else None
        now = self.hw.now()
        mins = int(a["timer"]) if "timer" in a else None
        was = self.wanted(now)
        plan = self.plan.at(now) if self.away else self.sun.at(self.evening(now))
        ends = self.off_at(now)
        late = bool(ends) and ends[0] <= now < ends[0] + 6 * 3600     # picked after bedtime
        for i, l in enumerate(self.lamps):
            if l.get("room") not in rooms or only is not None and i not in only:
                continue
            if what != "breathe" and mins is None:
                self.nights.add(i) if late else self.nights.discard(i)
            level, name, _ = self.own.get(i, (0, None, 0))
            name = None if name == "keep" else name
            if mins is not None:
                light = was[i] or (40, WARM)   # None: STROBOCOP left a light here that we don't know
                self.timer.pop(i, None)
                if mins and light[0]:
                    self.timer[i] = (now, 60 * max(1, min(240, mins)), light)
                continue
            self.timer.pop(i, None)
            if what == "breathe":
                self.breath ^= {i}
                continue
            if what in SCENES or what in MOVING:
                self.own[i] = ((SCENES if what in SCENES else MOVING)[what][0], what, now)
                self.fresh.add(i)
                self.picked.add(i)
                self.told.pop(i, None)
                self.fails.pop(i, None)
                continue
            if what == "on":                   # as planned, or a warm light if nothing is planned now
                self.own.pop(i, None)
                if not plan.get(i if self.away else 0, OFF)[0]:
                    self.own[i] = (60, "k2700", now)
            elif what == "auto":
                self.own.pop(i, None)
                self.breath.discard(i)
            elif what == "off":
                self.own[i] = (0, name or "warm", now)
            elif what in COLOURS or what in EFFECTS or white(what) or len(what) == 6:
                self.own[i] = (100 if what in ("full", "day") else level or 60, what, now)
            else:
                self.own[i] = (max(1, min(100, int(what))), name or "k2700", now)      # full brightness is always in reach
            self.fresh.add(i)
            self.picked.add(i)
            self.told.pop(i, None)
            self.fails.pop(i, None)
        if not self.on:
            self.toggle()

    def shown(self, i, light):
        """One lamp as the page shows it."""
        level, rgb = light or OFF
        o, t = self.own.get(i), self.timer.get(i)
        return {"light": (level, rgb[:3]), "k": rgb[3] if len(rgb) > 3 else 0, "set": o[1] if o else None, "miss": int(i in self.fails),
                "wait": int(i in self.fresh), "breathe": i in self.breath,
                "timer": max(0, round((t[0] + t[1] - self.hw.now()) / 60)) if t else None}

    def state(self):
        want = self.wanted(self.hw.now())
        rooms = []
        for r in self.rooms:
            lamps = [dict(self.shown(i, want[i]), id=i, name=l["name"]) for i, l in enumerate(self.lamps) if l.get("room") == r]
            rooms.append(dict(lamps[0], name=r, lamps=lamps, miss=sum([x["miss"] for x in lamps]), wait=sum([x["wait"] for x in lamps])))
        return {"pc": self.pc_here(), "took": self.took, "away": self.away, "eve": self.eve, "move": self.move, "amount": self.amount, "on": self.on, "free": self.free, "rooms": rooms, "bed": self.off_at(self.hw.now()),
                "next": self.next_light(), "clock": self.clock != "saved", "pcip": getattr(self.hw, "pc_ip", None)}

    def next_light(self):
        """VACATION: 1 = lamps are on now, else when the next one goes on, None = no evenings left."""
        now = self.hw.now()
        if not self.away:
            return None
        try:
            return 1 if any([x[0] for x in self.plan.at(now).values()]) else self.plan.next_light(now)
        except OSError:
            return None

    async def soften(self, todo, n):
        """Lamps that change by themselves get there in 5 s. False = somebody else has the lamps now."""
        way = {i: (self.told[i][0], light) for i, light in todo if i in self.told and i not in self.fails and light not in SHOTS
               and far_apart(self.told[i][0], light) and not self.lively(i)}     # (movement is meant)
        at_once = [x for x in todo if x[0] not in self.told and x[0] not in self.fails]
        if way and at_once:                    # set by hand: they don't wait for the others' fade
            await self.tell_wiz(at_once)
        for k in range(1, FADE):
            if not way:
                break
            await self.tell_wiz([(i, between(a, b, k / FADE)) for i, (a, b) in way.items()])
            way = {i: x for i, x in way.items() if i not in self.fails}      # a silent lamp must not hold up the others
            self.hw.feed()
            await self.pause(0.3)
            if n != self.taps or not self.on or self.free or self.pc_here():
                return False
        return True

    async def catch_up(self):
        """The lamps are ours again: read what they show, so the change from there is a fade and not a jump."""
        shines = getattr(self.hw, "shines", None)          # (the simulated board of the tests has none)
        if not shines:
            return
        try:
            seen = await shines([self.lamps[i]["mac"] for i in self.wiz])
        except Exception as ex:
            print("lamps not read:", type(ex).__name__, ex)
            return
        for i in self.wiz:
            p = seen.get(self.lamps[i]["mac"])
            if p and i not in self.picked:
                self.told[i] = (shown_as(p), -1e9)
                self.fails.pop(i, None)

    async def web(self, r, w):
        """The page for phones in the home Wi-Fi. Only with the key from the link."""
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                b = await asyncio.wait_for(r.read(512), 5)
                head += b
                if not b or len(head) > 4096:      # junk must not fill the memory
                    raise ValueError
            method, path, _ = head.split(b"\r\n", 1)[0].decode().split(" ", 2)
            path, _, q = path.partition("?")
            if path in ("/hello", "/put", "/commit"):
                return await self.update(path, dict([x.split("=", 1) for x in q.split("&")]), head.split(b"\r\n\r\n", 1)[1], r, w)
            a = dict([x.split("=", 1) for x in q.split("&") if "=" in x])
            code, kind, body = "200 OK", "application/json", None
            key = self.conf.get("key")
            if not key or a.get("k") != key and ("sc_b=" + key).encode() not in head:      # the link, or a phone that had it
                code, kind, body = "403 Forbidden", "text/plain", "Open the link that the setup showed."
            elif method == "GET" and path == "/":
                kind = "text/html; charset=utf-8"
            elif method == "POST" and path == "/do":
                self.do(a)
                body = json.dumps(self.state())
            elif path == "/curve":
                body = json.dumps(self.curve())
            elif path in ("/do", "/state"):
                body = json.dumps(self.state())
            else:
                code, kind, body = "404 Not Found", "text/plain", "Not here."
            more = "Set-Cookie: sc_b=%s; Max-Age=31536000; Path=/; SameSite=Strict\r\n" % key if code[0] == "2" and a.get("k") else ""
            w.write(("HTTP/1.0 %s\r\nContent-Type: %s\r\nCache-Control: no-store\r\n%s\r\n" % (code, kind, more)).encode())
            if body is None:
                with open("page.html", "rb") as f:
                    while True:
                        b = f.read(1024)
                        if not b:
                            break
                        w.write(b)
                        await w.drain()
            else:
                w.write(body.encode())
            await w.drain()
        except (OSError, ValueError, KeyError, IndexError, asyncio.TimeoutError):    # a broken request costs only itself
            pass
        finally:
            w.close()
            await w.wait_closed()

    async def update(self, path, a, body, r, w):
        """The other half of update.py: STROBOCOP on the PC brings a new version, lamps or evenings."""
        secret, ok, out = self.conf["secret"], False, {}
        if path == "/hello":
            if len(a["c"]) != 32:
                return
            self.nonce, self.got = hexed(os.urandom(16)), set()
            out = {"nonce": self.nonce, "fp": read("fp.txt", ""), "proof": sign(secret, "hello", a["c"], self.nonce)}
        elif self.nonce is None:
            return
        elif path == "/put":
            name, n = a["name"], int(a["len"])
            if a["mac"] != sign(secret, "put", self.nonce, name, n, a["sha"]) or name not in PARTS:
                return
            h = hashlib.sha256()
            with open(name + ".new", "wb") as f:
                while True:
                    f.write(body)
                    h.update(body)
                    n -= len(body)
                    if n <= 0:
                        break
                    body = await asyncio.wait_for(r.read(min(n, 2048)), 10)
                    if not body:
                        break
            ok = n == 0 and hexed(h.digest()) == a["sha"]
            if ok:
                self.got.add(name)
            else:
                drop(name + ".new")
        elif a["mac"] == sign(secret, "commit", self.nonce, a["fp"]) and len(self.got) == len(PARTS):
            ok = True
        w.write(b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n" + json.dumps(out or {"ok": ok}).encode())
        await w.drain()
        if path == "/commit" and ok:
            self.nonce = None
            write("trial.txt", "0")            # from here on main.py can bring the old version back
            for name in PARTS:
                if name[-3:] == ".py" or name == "page.html":
                    drop(name + ".old")
                    os.rename(name, name + ".old")
                os.rename(name + ".new", name)
            write("fp.txt", a["fp"])
            await self.hw.sleep(1)
            self.hw.restart()

    def show(self):
        self.hw.led("off" if not self.on or self.free else "clock" if self.clock == "saved" else "lamp" if self.fails else "ok")

    async def run(self):
        self.start_time()
        asked = saved = -1e9
        await self.hw.serve(self.web)
        await self.pause(12)                   # is the PC there? then leave the lamps alone from the start
        trial = read("trial.txt") is not None
        while True:
            self.hw.feed()
            up = self.hw.uptime()
            if trial and up > 60 and self.hw.online():              # it runs and can be reached: this version stays
                trial = False
                drop("trial.txt")
            if up - asked > (86400 if self.clock == "wifi" else 600):
                asked = up
                await self.ask_time()
                self.hw.feed()
            if up - saved > 900:
                saved = up
                write("time.txt", str(self.hw.now()))
            if self.pc_here() or not self.on or self.free:
                self.fresh = set()
                self.lent = self.lent or self.pc_here()
            else:
                n, back = self.taps, self.lent
                if back:
                    self.lent = False
                    await self.catch_up()
                due = self.due(self.hw.now())
                self.fresh &= set([x[0] for x in due])          # nobody waits for a lamp that has nothing to do
                wiz = [x for x in due if self.lamps[x[0]]["kind"] == "wiz"]
                if wiz:
                    if (back or not self.fresh) and not await self.soften(wiz, n):
                        continue
                    await self.tell_wiz(wiz)
                    self.hw.feed()
                    self.show()
                    for i, _ in wiz:
                        if n != self.taps:     # a tap meanwhile: this light is out of date already
                            self.told.pop(i, None)
                        else:
                            self.fresh.discard(i)
                    if n != self.taps:
                        continue
                for i, lv in due:
                    if self.lamps[i]["kind"] == "wiz":
                        continue
                    await self.tell(i, lv)
                    if n != self.taps:         # a tap meanwhile: this list is out of date, also for this lamp
                        self.told.pop(i, None)
                        break
                    self.fresh.discard(i)
                    self.hw.feed()
                    self.show()
                    await self.pause(2)
                    if n != self.taps or not self.on or self.free or self.pc_here():
                        break
                if n == self.taps:
                    self.picked = set()
            self.show()
            lively = [i for i in self.own if self.lively(i)]
            if lively and getattr(self.hw, "flick", None):
                await self.glide(lively)
            else:
                tv = self.away and TV in [x[1] for x in self.plan.state.values()]
                await self.pause(1 if lively or tv else 2 if self.breath else 5)

    async def glide(self, lamps):
        """The second until the next full round: four more steps of the movement in between, so that it flows.
        They are only said, no answer is awaited; the full round hears which lamps are there."""
        n = self.taps
        for k in range(5):
            await self.pause(0.2)
            if k == 4 or n != self.taps or self.fresh or not self.on or self.free or self.pc_here():
                return
            want = self.wanted(self.hw.now())       # may end a scene: then lively() is over too
            self.hw.flick({self.lamps[i]["mac"]: wiz_params(self.lamps[i], want[i]) for i in lamps
                           if self.lamps[i]["kind"] == "wiz" and self.lively(i) and i not in self.fails})

    def flipped(self, i):
        """The wall switch: light in this lamp's room for a while, then back to whatever is planned. The same as flick() in
        engine.py: SUNDOWN's look, but never darker or redder than one can see by; on VACATION full white."""
        now = self.hw.now()
        own = (100, "full", now - HOLD + FLIP)
        if not self.away:
            level, rgb = self.sun.at(self.evening(now)).get(0, OFF)
            rgb = (255, max(rgb[1], 120), max(rgb[2], 34)) if level else (255, 150, 62)
            own = (max(60, level), "%02x%02x%02x" % rgb, now - HOLD + FLICK)
        print(self.lamps[i]["name"], "was switched on at the wall")
        for k, l in enumerate(self.lamps):
            if l.get("room") == self.lamps[i].get("room"):
                self.own[k] = own
                self.timer.pop(k, None)
                self.breath.discard(k)
                self.told.pop(k, None)
                self.fails.pop(k, None)
                self.fresh.add(k)
                self.picked.add(k)
        self.taps += 1

    def watch(self):
        """Asks one lamp after the other if it is there. One that was silent and is back, while others answered all the
        time, had its power cut: somebody used the wall switch."""
        up = self.hw.uptime()
        for mac, on, beat in self.hw.news():
            i = next((i for i in self.wiz if self.lamps[i]["mac"] == mac), None)
            if i is None:
                continue
            n, self.open[i] = self.open.get(i, 0) - 1, 0       # the last question was answered
            lit = on and i in self.told and not self.told[i][0][0]      # we switched it off, but it came back lit
            if (beat or n >= SILENT or n >= 2 and lit) and up - self.blind > 180 and up > 60:
                self.flipped(i)
        if self.wiz:
            i = self.wiz[self.turn % len(self.wiz)]
            self.turn += 1
            if self.turn % len(self.wiz) == 0 and all([self.open.get(k, 0) >= 3 for k in self.wiz]):
                self.blind = up
            if up - self.blind < 180:
                self.open[i] = min(self.open.get(i, 0), 3)
            self.open[i] = self.open.get(i, 0) + 1
            self.hw.ask(self.lamps[i]["mac"], self.open[i] > 3 and self.open[i] % 4 == 0)

    async def pause(self, s):
        for _ in range(round(s * 10)):
            if self.on and not self.free and not self.pc_here():
                self.watch()
            else:
                self.open = {}
            word, up = self.hw.heard_pc(), self.hw.uptime()
            if word and word.startswith(b"tonight "):
                key, _, text = word[8:].partition(b" ")
                x = self.moved(text.decode()) if key == (self.conf.get("key") or " ").encode() else None      # only from our PC
                if x:
                    self.untold = False        # the PC answers with what it made of ours
                if x and x != self.tonight:
                    self.tonight = x
                    write("tonight.txt", text.decode())
            if word and word.startswith(b"wiz "):
                p = word.split()
                if len(p) == 4 and p[3] == (self.conf.get("key") or " ").encode() and p[1] + p[2] and p[2].isdigit():
                    if int(p[2]) > self.free_t:
                        self.set_free(p[1] == b"1", int(p[2]))
                    elif int(p[2]) < self.free_t:
                        self.hw.tell_pc("wiz %d %d" % (self.free, self.free_t))
            if word == b"strobocop" and not self.free and not self.pc_here() and (self.away or self.timer or any([o[1] != "keep" for o in self.own.values()])):
                self.took = True               # the PC was just switched on: VACATION and rooms set by hand go on
            if word == b"yours keep" and self.took and self.pc is not None and not self.away:
                for i in range(len(self.lamps)):               # STROBOCOP showed a scene: the other rooms stay as they are
                    self.own.setdefault(i, (0, "keep", self.hw.now()))
            if word in (b"yours", b"yours keep") and self.took or word == b"bye":
                if self.pc is not None:        # the lamps are ours now: all of them at once
                    self.lent = True
                    self.fresh = set(range(len(self.lamps)))
                    self.taps += 1
                self.pc = None
            elif word in (b"strobocop", b"mine"):
                if self.untold:
                    self.tell_tonight()
                self.took = self.took and word == b"strobocop"
                if word == b"mine" and self.away:      # somebody is at the PC and wants the lamps: VACATION is over
                    self.away = False
                    self.hw.remove("away.flag")
                self.step_back()
                if up - self.news > 60:
                    self.news = up
                    self.hw.tell_pc("here")    # the PC looks if it has something new for us
            if self.took and (word == b"strobocop" or up - self.said > 10):
                self.said = up
                self.hw.tell_pc("take")
            if self.fresh:
                await self.hw.sleep(0.01)      # never without a breath: the page and the PC need their turn
                break
            if self.hw.pressed():
                self.toggle()
                self.show()
            await self.hw.sleep(0.1)

    async def preview(self, secs=90):
        """Every lamp once (is it in reach?), then the first evening of the plan squeezed into secs."""
        print("\nTesting", len(self.lamps), "lamps, one after the other:")
        bad = []
        for i, l in enumerate(self.lamps):
            ok = await self.tell(i, (60, WARM)) or await self.tell(i, (60, WARM))
            print("  ", l["name"], "OK" if ok else "NOT REACHED")
            if ok:
                await self.tell(i, OFF)
            else:
                bad.append(l["name"])
        name = "plan.txt" if self.away else "sundown.txt"
        with open(name) as f:
            first = int(f.readline().split()[0])
        end = first + 12 * 3600
        print("One evening in", secs, "s:")
        t0 = self.hw.uptime()
        plan = Plan(name)
        shown = {}
        while True:
            k = (self.hw.uptime() - t0) / secs
            if k >= 1:
                break
            want = plan.at(int(first + (end - first) * k))
            for i in range(len(self.lamps)):
                lv = want.get(i if self.away else 0, OFF)
                if self.lamps[i]["name"] not in bad and shown.get(i, OFF) != lv:
                    shown[i] = lv
                    await self.tell(i, shown[i])
                    break
            await self.hw.sleep(0.2)
        for i in shown:
            await self.tell(i, OFF)
        print("PREVIEW DONE.", "Not reached: " + ", ".join(bad) if bad else "All lamps answered.")
        return bad


def crashed(now):
    """The third crash within an hour: the version before comes back. main.py only does that in a new version's first minute."""
    t = [int(x) for x in (read("crashes.txt", "") or "").split() if x.lstrip("-").isdigit() and abs(now - int(x)) < 3600] + [int(now)]
    old = [n for n in os.listdir() if n.endswith(".old")]
    if len(t) >= 3 and old:
        for n in old:
            os.rename(n, n[:-4])
        t = []
    write("crashes.txt", " ".join([str(x) for x in t]))


def main():
    from hardware import Hardware
    hw = None
    try:
        conf = json.loads(read("conf.json"))
        hw = Hardware(conf)
        asyncio.run(Player(conf, hw).run())
    except KeyboardInterrupt:                  # the PC talks to it over USB
        raise
    except Exception as ex:
        import sys
        import machine
        sys.print_exception(ex)
        write("error.txt", "%s: %s" % (type(ex).__name__, ex))
        crashed(time.time())
        time.sleep(10)
        machine.reset()


def preview():
    from hardware import Hardware
    conf = json.loads(read("conf.json"))
    asyncio.run(Player(conf, Hardware(conf, watchdog=False)).preview())
