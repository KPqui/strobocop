"""Everything that touches the chip: Bluetooth, Wi-Fi, clock, button, LED, watchdog. Used by player.py on the ESP32."""
import asyncio
import json
import os
import time

import machine

from player import CHAR, EPOCH, SERVICE, WDT_MS

PC_PORT = 38777           # STROBOCOP on the PC says "strobocop" here every 10 s (device_hello in server.py)
WIZ_PORT, LAMP_PORT = 38899, 38900      # where the lamps listen, and where they send news when they get power
EAR_PORT = 38778          # and hears us here
PACE_MS = 150             # between two commands to a bulb: slow on purpose, Govee flags bulbs that get too many
COLOURS = {"ok": (0, 12, 0), "lamp": (14, 6, 0), "clock": (0, 0, 16), "off": (0, 0, 0)}   # green, orange, blue, dark


class Hardware:
    def __init__(self, conf, watchdog=True):
        self.conf, p = conf, conf.get("pins") or {}
        if p.get("hold") is not None:          # some battery models switch themselves off unless this pin stays high
            machine.Pin(p["hold"], machine.Pin.OUT, value=1)
        self.button = machine.Pin(p["button"], machine.Pin.IN) if p.get("button") is not None else None
        self.low = 0
        self.np = self.pin = None
        if p.get("neopixel") is not None:
            import neopixel
            self.np = neopixel.NeoPixel(machine.Pin(p["neopixel"]), 1)
        elif p.get("led") is not None:
            self.pin = machine.Pin(p["led"], machine.Pin.OUT)
        self.i2c = None
        if p.get("rtc"):
            self.i2c = machine.I2C(0, sda=machine.Pin(p["rtc"][0]), scl=machine.Pin(p["rtc"][1]), freq=100000)
        self.addr_type = {}
        self.wiz_ip = {}
        self.ear = self.eye = None
        self.pc_ip = None
        self.wdt = machine.WDT(timeout=WDT_MS) if watchdog else None

    # ---- time
    def now(self):
        return time.time() + EPOCH

    def uptime(self):
        t = time.ticks_ms()                    # wraps after days: count the differences
        self._acc = getattr(self, "_acc", 0) + time.ticks_diff(t, getattr(self, "_last", t))
        self._last = t
        return self._acc / 1000

    def set_time(self, t):
        g = time.gmtime(int(t) - EPOCH)
        machine.RTC().datetime((g[0], g[1], g[2], g[6], g[3], g[4], g[5], 0))

    def rtc_time(self):
        """BM8563 battery clock (UTC), None if there is none or it says its time is not reliable."""
        if not self.i2c:
            return None
        try:
            d = self.i2c.readfrom_mem(0x51, 2, 7)
        except OSError:
            return None
        if d[0] & 0x80:
            return None
        b = lambda v: (v >> 4) * 10 + (v & 15)
        return time.mktime((2000 + b(d[6]), b(d[5] & 0x1F), b(d[3] & 0x3F), b(d[2] & 0x3F), b(d[1] & 0x7F), b(d[0] & 0x7F), 0, 0)) + EPOCH

    def set_rtc(self, t):
        if not self.i2c:
            return
        g = time.gmtime(int(t) - EPOCH)
        c = lambda v: (v // 10 << 4) | v % 10
        try:
            self.i2c.writeto_mem(0x51, 2, bytes([c(g[5]), c(g[4]), c(g[3]), c(g[2]), g[6], c(g[1]), c(g[0] - 2000)]))
        except OSError:
            pass

    async def wifi(self):
        w = self.conf.get("wifi")
        if not w:
            return False
        import network
        sta = network.WLAN(network.STA_IF)
        if not sta.active():
            network.hostname("strobocop")      # http://strobocop.local
            sta.active(True)
        if sta.isconnected():
            return True
        try:
            sta.disconnect()
            sta.connect(w["ssid"], w["key"])
        except OSError:
            return False
        for _ in range(40):
            if sta.isconnected():
                return True
            await asyncio.sleep_ms(500)
        return False

    async def wifi_time(self):
        if not await self.wifi():
            return None
        import ntptime
        ntptime.timeout = 5
        t = None
        for host in ("pool.ntp.org", "time.google.com"):
            try:
                ntptime.host = host
                t = ntptime.time() + EPOCH
                break
            except (OSError, OverflowError):
                pass
        return t

    async def serve(self, handler):
        """The page for phones, and an ear for the PC. Without Wi-Fi there is neither."""
        if not self.conf.get("wifi"):
            return
        await self.wifi()
        import socket
        try:
            await asyncio.start_server(handler, "0.0.0.0", 80)
            self.ear = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.ear.setblocking(False)
            self.ear.bind(socket.getaddrinfo("0.0.0.0", PC_PORT)[0][-1])
        except OSError as ex:                  # the evenings matter more than the page
            print("no phone page:", ex)
        try:
            self.eye = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.eye.setblocking(False)
            try:
                self.eye.setsockopt(socket.SOL_SOCKET, 0x20, 1)      # SO_BROADCAST
            except OSError:
                pass
            self.eye.bind(socket.getaddrinfo("0.0.0.0", LAMP_PORT)[0][-1])
        except OSError as ex:
            self.eye = None
            print("no wall switches:", ex)

    def ask(self, mac, all=False):
        """Is this lamp there? all = ask everybody, it may have a new address."""
        ip = "255.255.255.255" if all else self.wiz_ip.get(mac)
        if self.eye and ip:
            import socket
            try:
                self.eye.sendto(b'{"method":"getPilot","params":{}}', socket.getaddrinfo(ip, WIZ_PORT)[0][-1])
            except OSError:
                pass

    def news(self):
        """[(mac, lit, just powered on)] of the lamps that said something since the last time."""
        out = []
        while self.eye and len(out) < 20:
            try:
                data, _ = self.eye.recvfrom(1024)
            except OSError:
                break
            try:
                m = json.loads(data)
                p = m.get("result") or m.get("params") or {}
                out.append((p["mac"].lower(), bool(p.get("state")), m.get("method") == "firstBeat"))
            except (ValueError, KeyError, AttributeError, TypeError):
                pass
        return out

    def heard_pc(self):
        """What STROBOCOP on the PC says: "strobocop" = it has the lamps, "yours" = we may ("keep": it was
        no SUNDOWN), "mine" = it took them back,
        "bye" = it quits, "tonight <key> ..." = a bedtime moved for tonight (see Player.moved)."""
        try:                                   # anyone in the home Wi-Fi could say this; it only makes us step back
            word, addr = self.ear.recvfrom(160) if self.ear else (b"", None)
        except OSError:
            return None
        if word == b"strobocop":
            self.pc_ip = addr[0]
        return word if word in (b"strobocop", b"yours", b"yours keep", b"mine", b"bye") or word.startswith((b"tonight ", b"wiz ")) else None

    def tell_pc(self, word):
        if self.ear and self.pc_ip:
            import socket
            try:
                self.ear.sendto(("%s %s" % (word, self.conf["key"])).encode(), socket.getaddrinfo(self.pc_ip, EAR_PORT)[0][-1])
            except OSError:
                pass

    # ---- lamps
    async def govee(self, lamp, packets):
        import aioble
        import bluetooth
        i, first = lamp["address"], self.addr_type.get(lamp["address"], 0)
        for kind in (first, 1 - first):        # public or random address: the lamp only answers to its own kind
            try:
                con = await aioble.Device(kind, i).connect(timeout_ms=8000)
            except (asyncio.TimeoutError, OSError):
                continue
            self.addr_type[i] = kind
            try:
                srv = await con.service(bluetooth.UUID(SERVICE), timeout_ms=5000)
                ch = await srv.characteristic(bluetooth.UUID(CHAR), timeout_ms=5000) if srv else None
                if ch is None:
                    return False
                for p in packets:
                    await ch.write(p, response=False)
                    await asyncio.sleep_ms(PACE_MS)
                return True
            finally:
                try:
                    await con.disconnect(timeout_ms=3000)
                except (asyncio.TimeoutError, OSError, aioble.DeviceDisconnectedError):
                    pass
        return False

    async def shines(self, macs):
        """What these lamps show right now: {mac: their answer to getPilot}, for those that answer within half a second."""
        out = {}
        if not await self.wifi():
            return out
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setblocking(False)
            try:
                s.setsockopt(socket.SOL_SOCKET, 0x20, 1)      # SO_BROADCAST
            except OSError:
                pass
            s.bind(("0.0.0.0", 0))
            for ip in ["255.255.255.255"] + [self.wiz_ip[m] for m in macs if m in self.wiz_ip]:
                try:
                    s.sendto(b'{"method":"getPilot","params":{}}', (ip, 38899))
                except OSError:
                    pass
            for _ in range(25):
                await asyncio.sleep_ms(20)
                while True:
                    try:
                        data = s.recvfrom(1024)[0]
                    except OSError:
                        break
                    try:
                        p = json.loads(data)["result"]
                        if p["mac"].lower() in macs:
                            out[p["mac"].lower()] = p
                    except (ValueError, KeyError, TypeError, AttributeError):
                        pass
                if len(out) == len(macs):
                    break
            return out
        finally:
            s.close()

    def flick(self, jobs):
        """A step of a movement: {mac: params}, said once to the lamps whose address is known."""
        import socket
        try:                                   # an own socket: the answers must not crowd out the wall-switch news
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        except OSError:
            return
        try:
            for mac, params in jobs.items():
                if mac in self.wiz_ip:
                    s.sendto(json.dumps({"method": "setPilot", "params": params}).encode(),
                             socket.getaddrinfo(self.wiz_ip[mac], WIZ_PORT)[0][-1])
        except OSError:                        # the radio is busy: the next step comes in a moment
            pass
        finally:
            s.close()

    async def wiz(self, jobs):
        """All WiZ lamps in one go: jobs = {mac: params}, returns the macs that answered. Lamps are found by their mac
        with one broadcast for all of them; a lamp that stays silent is asked again, then searched again."""
        done = set()
        if not await self.wifi():
            return done
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setblocking(False)
            try:
                s.setsockopt(socket.SOL_SOCKET, 0x20, 1)      # SO_BROADCAST; some builds allow it without asking
            except OSError:
                pass
            s.bind(("0.0.0.0", 0))

            def say(ip, method, params):
                try:
                    s.sendto(json.dumps({"method": method, "params": params}).encode(), (ip, 38899))
                except OSError:                               # the radio is busy for a moment: the next round says it again
                    pass
            for turn, wait in enumerate((15, 25, 50, 75)):    # x 20 ms
                left = [m for m in jobs if m not in done]
                if turn == 2:
                    for m in left:
                        self.wiz_ip.pop(m, None)              # maybe a new address from the router
                if [m for m in left if m not in self.wiz_ip]:
                    say("255.255.255.255", "getPilot", {})
                for m in left:
                    if m in self.wiz_ip:
                        say(self.wiz_ip[m], "setPilot", jobs[m])
                for _ in range(wait):
                    await asyncio.sleep_ms(20)
                    while True:
                        try:
                            data, frm = s.recvfrom(1024)
                        except OSError:
                            break
                        try:
                            res = json.loads(data)
                        except ValueError:
                            continue
                        if res.get("method") == "setPilot":
                            done.update([m for m in jobs if self.wiz_ip.get(m) == frm[0]])
                            continue
                        m = (res.get("result") or {}).get("mac", "").lower()
                        if m and self.wiz_ip.get(m) != frm[0]:
                            self.wiz_ip[m] = frm[0]
                            if m in jobs:
                                say(frm[0], "setPilot", jobs[m])
                    if len(done) == len(jobs):
                        return done
            return done
        finally:
            s.close()

    # ---- the rest
    def online(self):
        import network
        return network.WLAN(network.STA_IF).isconnected()

    def restart(self):
        machine.reset()

    async def sleep(self, s):
        await asyncio.sleep_ms(int(s * 1000))

    def feed(self):
        if self.wdt:
            self.wdt.feed()

    def pressed(self):
        if self.button is None:
            return False
        self.low = 0 if self.button.value() else self.low + 1
        return self.low == 5                   # held for half a second: some pins show short ghost presses with Wi-Fi on

    def led(self, what):
        if self.np:
            self.np[0] = COLOURS[what]
            self.np.write()
        elif self.pin:
            self.pin.value(what != "off")

    def remove(self, name):
        try:
            os.remove(name)
        except OSError:
            pass
