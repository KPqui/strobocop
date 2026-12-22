"""VACATION without the PC: runs on an ESP32 with MicroPython.

The PC works out every evening in advance (setup_device.py, with the plan of vacation.py) and writes them here:
  plan.txt   "<unix time> <lamp number> <level 0-100>" per line, sorted; level 0 = off. After the last line: all off.
  conf.json  lamps, Wi-Fi, pins (private, never in the repo)
This file only plays it back, slowly: it connects to one lamp, tells it its light, and lets it go again.
"""
import asyncio
import json
import time

CHAR = "00010203-0405-0607-0809-0a0b0c0d2b11"
SERVICE = "00010203-0405-0607-0809-0a0b0c0d1910"
WARM = (255, 160, 80)
REFRESH = 1800            # s: every lamp is told its light again this often (a lamp forgets it in a power cut)
RETRY = (60, 120, 300, 600)   # s until a lamp that didn't answer is tried again
EPOCH = 946684800 if time.gmtime(0)[0] == 2000 else 0      # ESP32 counts from 2000, the plan from 1970
WDT_MS = 120000           # the chip restarts itself if the loop hangs this long


def packet(*data):
    b = bytearray(data) + bytearray(19 - len(data))
    x = 0
    for v in b:
        x ^= v
    return bytes(b) + bytes([x])


def govee_packets(lamp, level):
    """The same commands as drivers/govee_ble.py: power, colour at full strength, brightness."""
    if not level:
        return [packet(0x33, 0x01, 0)]
    v, (r, g, b) = lamp.get("color_cmd") or "B", WARM
    col = (packet(0x33, 0x05, 0x02, r, g, b) if v == "A"
           else packet(0x33, 0x05, 0x15, 0x01, r, g, b, 0, 0, 0, 0, 0, 0xFF, 0xFF) if v == "C"
           else packet(0x33, 0x05, 0x0D, r, g, b))
    scale = lamp.get("bri_scale") or (100 if v == "B" else 255)
    return [packet(0x33, 0x01, 1), col, packet(0x33, 0x04, max(1, min(scale, round(level * scale / 100))))]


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
    """plan.txt read line by line, so weeks of evenings need no memory. The file is only open while it is read."""
    def __init__(self, name="plan.txt"):
        self.name = name
        self.t = None

    def at(self, t):
        """{lamp number: level} at unix time t."""
        if self.t is None or t < self.t:       # first use, or the clock was set back: from the start
            self.state, self.pos, self.next = {}, 0, 0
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
                    a, i, lv = [int(x) for x in line.split()]
                except ValueError:             # a damaged line costs one change, not the evening
                    a = None
                if a is not None:
                    if a > t:
                        self.next = a
                        return self.state
                    self.state[i] = lv
                self.pos += len(line)


class Player:
    def __init__(self, conf, hw):
        self.conf, self.hw = conf, hw
        self.lamps = conf["lamps"]
        self.plan = Plan()
        self.told = {}                         # lamp number -> (level, when)
        self.fails = {}                        # lamp number -> (count, when)
        self.on = read("off.flag") is None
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

    def due(self, now):
        """The lamps to talk to now, longest waiting first: [(lamp number, level)]."""
        want, out = self.plan.at(now), []
        for i in range(len(self.lamps)):
            lv = want.get(i, 0)
            n, t = self.fails.get(i, (0, 0))
            if n and 0 <= now - t < RETRY[min(n, len(RETRY)) - 1]:
                continue
            told = self.told.get(i)
            if told is None or told[0] != lv or not 0 <= now - told[1] < REFRESH:
                out.append((told[1] if told else 0, i, lv))
        return [(i, lv) for _, i, lv in sorted(out)]

    async def tell(self, i, level):
        lamp = self.lamps[i]
        try:
            ok = await (self.hw.wiz(lamp, level) if lamp["kind"] == "wiz" else self.hw.govee(lamp, govee_packets(lamp, level)))
        except Exception as ex:                # not in reach, radio error: next lamp, try again later
            print(lamp["name"], "not reached:", type(ex).__name__, ex)
            ok = False
        now = self.hw.now()
        if ok:
            self.told[i] = (level, now)
            self.fails.pop(i, None)
        else:
            self.fails[i] = (self.fails.get(i, (0, 0))[0] + 1, now)
        return ok

    def toggle(self):
        """The button: off = this device leaves the lamps alone (somebody is home)."""
        self.on = not self.on
        if self.on:
            self.hw.remove("off.flag")
            self.told, self.fails = {}, {}
        else:
            write("off.flag", "1")

    def show(self):
        self.hw.led("off" if not self.on else "clock" if self.clock == "saved" else "lamp" if self.fails else "ok")

    async def run(self):
        self.start_time()
        asked = saved = -1e9
        while True:
            self.hw.feed()
            up = self.hw.uptime()
            if up - asked > (86400 if self.clock == "wifi" else 600):
                asked = up
                await self.ask_time()
                self.hw.feed()
            if up - saved > 900:
                saved = up
                write("time.txt", str(self.hw.now()))
            if self.on:
                for i, lv in self.due(self.hw.now()):
                    if not self.on:
                        break
                    await self.tell(i, lv)
                    self.hw.feed()
                    self.show()
                    await self.pause(2)
            self.show()
            await self.pause(5)

    async def pause(self, s):
        for _ in range(s * 10):
            if self.hw.pressed():
                self.toggle()
                self.show()
            await self.hw.sleep(0.1)

    async def preview(self, secs=90):
        """Every lamp once (is it in reach?), then the first evening of the plan squeezed into secs."""
        print("\nTesting", len(self.lamps), "lamps, one after the other:")
        bad = []
        for i, l in enumerate(self.lamps):
            ok = await self.tell(i, 60) or await self.tell(i, 60)
            print("  ", l["name"], "OK" if ok else "NOT REACHED")
            if ok:
                await self.tell(i, 0)
            else:
                bad.append(l["name"])
        with open(self.plan.name) as f:
            first = int(f.readline().split()[0])
        end = first + 9 * 3600
        print("One evening in", secs, "s:")
        t0 = self.hw.uptime()
        plan = Plan()
        shown = {}
        while True:
            k = (self.hw.uptime() - t0) / secs
            if k >= 1:
                break
            want = plan.at(int(first + (end - first) * k))
            for i in range(len(self.lamps)):
                if self.lamps[i]["name"] not in bad and shown.get(i, 0) != want.get(i, 0):
                    shown[i] = want.get(i, 0)
                    await self.tell(i, shown[i])
                    break
            await self.hw.sleep(0.2)
        for i in shown:
            await self.tell(i, 0)
        print("PREVIEW DONE.", "Not reached: " + ", ".join(bad) if bad else "All lamps answered.")
        return bad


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
        time.sleep(10)
        machine.reset()


def preview():
    from hardware import Hardware
    conf = json.loads(read("conf.json"))
    asyncio.run(Player(conf, Hardware(conf, watchdog=False)).preview())
