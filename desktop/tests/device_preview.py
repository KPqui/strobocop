"""Runs in the real MicroPython: the preview and the button, on pretend lamps. Usage: device_preview.py <device folder>"""
import asyncio
import sys

sys.path.insert(0, sys.argv[1])
import player as P

T0 = 1800000000
open("away.flag", "w").close()
open("sundown.txt", "w").close()
with open("plan.txt", "w") as f:
    for h, i, lv in ((0, 0, 60), (1, 1, 70), (3, 0, 0), (6, 0, 50), (8, 1, 0), (10, 0, 0)):
        f.write("%d %d %d\n" % (T0 + h * 3600, i, lv))


class Hw:
    t, press = 0, 0
    log = []

    def now(self):
        return T0 + self.t

    def uptime(self):
        return self.t

    async def sleep(self, s):
        self.t += s

    async def govee(self, lamp, pk):
        self.t += 3
        if lamp["name"] == "gone":
            raise OSError("x")
        self.log.append((lamp["name"], pk[-1][2] if len(pk) > 1 else 0))
        return True

    def news(self):
        return []

    def ask(self, mac, all=False):
        pass

    def pressed(self):
        self.press -= 1
        return self.press == 0

    def heard_pc(self):
        return None

    def led(self, x):
        self.shown = x

    def remove(self, n):
        import os
        os.remove(n)


conf = {"made": T0, "lamps": [{"name": n, "kind": "govee"} for n in ("a", "b", "gone")]}
hw = Hw()
p = P.Player(conf, hw)
assert asyncio.run(p.preview()) == ["gone"]
assert hw.log[-12:].count(("a", 60)) and ("b", 70) in hw.log and ("a", 50) in hw.log
last = dict(hw.log)
assert last == {"a": 0, "b": 0} and hw.t < 200          # everything off again, in reasonable time
hw.press = 3
asyncio.run(p.pause(1))
assert not p.on and hw.shown == "off" and not P.Player(conf, hw).on      # switched off, also after a restart
hw.press = 3
asyncio.run(p.pause(1))
assert p.on and P.Player(conf, hw).on
print("PREVIEW OK")
