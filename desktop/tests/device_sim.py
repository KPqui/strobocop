"""Runs in the real MicroPython (Linux build): the player for a week, in fast time, with power cuts and lost lamps."""
import asyncio
import builtins
import gc
import json
import random
import sys

sys.path.insert(0, sys.argv[1])
import player as P


def fresh_open(*a):              # the Linux build closes a file number twice when it cleans up: clean up before opening
    gc.collect()
    return builtins.open(*a)


P.open = fresh_open

random.seed(int(sys.argv[2]))
P.write("trial.txt", "0")
WIFI, BATTERY = sys.argv[3] == "wifi", sys.argv[4] == "battery"
conf = json.loads(open("conf.json").read())
AWAY = P.read("away.flag") is not None
START, END = conf["made"], int(sys.argv[5])
N = len(conf["lamps"])


class PowerCut(Exception):
    pass


W = {"t": START, "lamp": [40] * N, "writes": [0] * N, "cut": None, "gone": {}}      # the world: true time, what each lamp shows


class Hw:
    def __init__(self):
        self.err, self.boot = START - 86400 * 9000 - W["t"], W["t"]     # after power on the chip's clock is nonsense

    def now(self):
        return int(W["t"] + self.err)

    def uptime(self):
        return W["t"] - self.boot

    def set_time(self, t):
        self.err = t - W["t"]

    def rtc_time(self):
        return int(W["t"]) if BATTERY else None

    def set_rtc(self, t):
        pass

    async def wifi_time(self):
        await self.sleep(5)
        return int(W["t"]) if WIFI and random.random() < 0.7 else None

    async def sleep(self, s):
        W["t"] += s
        if W["cut"] and W["t"] >= W["cut"][0]:
            raise PowerCut
        if W["t"] >= END:
            raise EOFError

    async def govee(self, lamp, pk):
        await self.sleep(3)
        i = [l["name"] for l in conf["lamps"]].index(lamp["name"])
        W["writes"][i] += len(pk)
        a, b = W["gone"].get(i, (0, 0))
        if a <= W["t"] < b:
            await self.sleep(16)
            raise OSError("lost")
        for p in pk:
            x = 0
            for v in p:
                x ^= v
            assert x == 0 and len(p) == 20
            if p[1] == 1:
                W["on"] = p[2]
                if not p[2]:
                    W["lamp"][i] = 0
            if p[1] == 4:
                W["lamp"][i] = p[2]
        return True

    async def wiz(self, jobs):
        await self.sleep(1)
        done = set()
        for i, l in enumerate(conf["lamps"]):
            if l.get("mac") in jobs:
                W["writes"][i] += 1
                a, b = W["gone"].get(i, (0, 0))
                if not a <= W["t"] < b:
                    params = jobs[l["mac"]]
                    W["lamp"][i] = params if params["state"] else 0
                    done.add(l["mac"])
        return done

    def online(self):
        return True

    def feed(self):
        pass

    async def serve(self, handler):
        pass

    def heard_pc(self):
        return None

    def news(self):
        return []

    def ask(self, mac, all=False):
        pass

    def pressed(self):
        return False

    def led(self, x):
        pass

    def remove(self, n):
        pass


truth = P.Plan("plan.txt" if AWAY else "sundown.txt")
stat = {"wrong": 0, "all": 0, "worst": 0, "dayon": 0}
bad_since = [None] * N


def shows(lamp, light):
    if not light[0]:
        return 0
    return P.wiz_params(lamp, light) if lamp["kind"] == "wiz" else P.govee_packets(lamp, light)[-1][2]


class Player(P.Player):
    async def pause(self, s):
        await self.hw.sleep(s)
        want = truth.at(int(W["t"]))
        for i in range(N):
            stat["all"] += s
            a, b = W["gone"].get(i, (0, 0))
            if a <= W["t"] < b + 700:
                bad_since[i] = None
                continue
            if W["lamp"][i] != shows(conf["lamps"][i], want.get(i if AWAY else 0, P.OFF)):
                bad_since[i] = bad_since[i] or W["t"]
                stat["wrong"] += s
                stat["worst"] = max(stat["worst"], W["t"] - bad_since[i])
                h = (W["t"] % 86400) / 3600
                if W["lamp"][i] and 9 < h < 13:
                    stat["dayon"] += s
            else:
                bad_since[i] = None


cuts = 0
while W["t"] < END:
    W["cut"] = (W["t"] + random.uniform(4, 40) * 3600,)
    for i in range(N):                              # some lamps drop out for an hour or two
        a = W["t"] + random.uniform(1, 40) * 3600
        W["gone"][i] = (a, a + random.uniform(600, 7200))
    try:
        asyncio.run(Player(conf, Hw()).run())
    except PowerCut:
        cuts += 1
        W["t"] += random.uniform(5, 3 * 3600)          # power is back; every bulb comes on by itself at 40 %
        W["lamp"] = [40] * N
        bad_since = [None] * N
    except EOFError:
        break
print(json.dumps({"cuts": cuts, "wrong_pct": 100 * stat["wrong"] / stat["all"], "worst_min": stat["worst"] / 60,
                  "day_on_min": stat["dayon"] / 60, "per_lamp_day": max(W["writes"]) / ((END - START) / 86400),
                  "end": W["lamp"], "on": [bool(x) for x in W["lamp"]]}))
