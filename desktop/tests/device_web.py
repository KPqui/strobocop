"""Runs in the real MicroPython: the phone page over a real connection, on pretend lamps.
Usage: device_web.py <device folder> <port>. A file "pc" in the current folder = what the PC says; "told.txt" = what it is told."""
import asyncio
import json
import os
import sys
import time

sys.path.insert(0, sys.argv[1])
import player as P

SHOWN = {}


class Hw:
    def now(self):
        return int(time.time())

    def uptime(self):
        return time.ticks_ms() / 1000

    def set_time(self, t):
        pass

    def rtc_time(self):
        return int(time.time())

    def set_rtc(self, t):
        pass

    async def wifi_time(self):
        return int(time.time())

    async def serve(self, handler):
        await asyncio.start_server(handler, "127.0.0.1", int(sys.argv[2]))

    def heard_pc(self):
        x = P.read("pc")
        return x.encode() if x else None

    def tell_pc(self, word):
        P.write("told.txt", word)

    async def sleep(self, s):
        await asyncio.sleep_ms(int(s * 1000))

    async def govee(self, lamp, pk):
        await asyncio.sleep_ms(300)
        self.log(lamp, [list(p[:8]) for p in pk])
        return True

    async def wiz(self, jobs):
        await asyncio.sleep_ms(50)
        for l in p.lamps:
            if l.get("mac") in jobs:
                self.log(l, jobs[l["mac"]])
        return set(jobs)

    def log(self, lamp, x):
        SHOWN[lamp["name"]] = x
        with open("shown.json", "w") as f:
            f.write(json.dumps(SHOWN))

    def online(self):
        return True

    def restart(self):
        P.write("restarted", "1")

    def feed(self):
        pass

    def news(self):
        return []

    def ask(self, mac, all=False):
        pass

    def pressed(self):
        return False

    def led(self, x):
        pass

    def remove(self, n):
        try:
            os.remove(n)
        except OSError:
            pass


P.PC_GONE = 2
p = P.Player(json.loads(P.read("conf.json")), Hw())
asyncio.run(p.run())
