"""Runs in the real MicroPython: hardware.py with the real aioble library on a pretend Bluetooth chip (about 25 s).

    micropython device_radio.py ../app/device <folder that holds aioble from micropython-lib>
"""

import asyncio
import sys
import time

sys.path[:0] = [sys.argv[1], sys.argv[2]]


class Mod:
    pass


class UUID:
    def __init__(self, x):
        self.x = x.x if isinstance(x, UUID) else x

    def __eq__(self, o):
        return isinstance(o, UUID) and self.x == o.x


LAMP, GOT, CONNECTS = {"type": 1, "there": True}, [], []


class BLE:
    def __init__(self):
        self.cb = None

    def active(self, *a):
        return True

    def config(self, *a, **k):
        return 0

    def irq(self, f):
        self.cb = f

    def gap_connect(self, kind, addr=None, *a):
        if kind is None:
            return
        CONNECTS.append(kind)
        if LAMP["there"] and kind == LAMP["type"]:
            self.cb(7, (1, kind, addr))

    def gattc_discover_services(self, c, u=None):
        self.cb(9, (c, 1, 9, u))
        self.cb(10, (c, 0))

    def gattc_discover_characteristics(self, c, a, b, u=None):
        self.cb(11, (c, 3, 4, 0x0E, u))
        self.cb(12, (c, 0))

    def gattc_write(self, c, h, data, mode=0):
        GOT.append(bytes(data))

    def gap_disconnect(self, c):
        self.cb(8, (c, 1, b"123456"))
        return True


_ble = BLE()
bt = Mod()
bt.BLE, bt.UUID = (lambda: _ble), UUID
bt.FLAG_READ, bt.FLAG_WRITE, bt.FLAG_NOTIFY, bt.FLAG_WRITE_NO_RESPONSE, bt.FLAG_INDICATE = 2, 8, 16, 4, 32
sys.modules["bluetooth"] = bt
m = Mod()
m.WDT = lambda timeout: None
sys.modules["machine"] = m
import player as P
from hardware import Hardware

hw = Hardware({"lamps": [], "pins": {}})
lamp = {"name": "x", "address": "AA:BB:CC:00:00:01", "color_cmd": "B"}


async def go():
    t = time.ticks_ms()
    assert await hw.govee(lamp, P.govee_packets(lamp, (40, P.WARM))) is True
    assert GOT == P.govee_packets(lamp, (40, P.WARM)) and CONNECTS == [0, 1]
    CONNECTS.clear()
    assert await hw.govee(lamp, P.govee_packets(lamp, P.OFF)) is True
    assert CONNECTS == [1] and GOT[-1] == P.packet(0x33, 1, 0)          # remembers which kind of address it has
    LAMP["there"] = False
    assert await hw.govee(lamp, P.govee_packets(lamp, P.OFF)) is False      # out of reach: gives up, never hangs
    assert time.ticks_diff(time.ticks_ms(), t) < 40000

    class WLAN:                                                         # Wi-Fi: already connected
        def __init__(self, x): pass
        def active(self, *a): return True
        def isconnected(self): return True
    net = Mod()
    net.WLAN, net.STA_IF = WLAN, 0
    sys.modules["network"] = net
    hw.conf["wifi"] = {"ssid": "x", "key": "y"}
    import socket
    real, asyncio.start_server = asyncio.start_server, None

    async def broken(*a):
        raise OSError("in use")
    asyncio.start_server = broken
    await hw.serve(None)                                                # no page: the lamps go on
    assert hw.ear is None
    asyncio.start_server = real
    await hw.serve(None)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    to = socket.getaddrinfo("127.0.0.1", 38777)[0][-1]
    heard = [hw.heard_pc()]
    for msg in (b"something", b"strobocop"):
        s.sendto(msg, to)
        await asyncio.sleep_ms(50)
        heard.append(hw.heard_pc())
    assert heard == [None, None, b"strobocop"] and not hw.heard_pc()          # the PC's sign, and only that
    pc = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    pc.bind(socket.getaddrinfo("127.0.0.1", 38778)[0][-1])
    hw.pc_ip, hw.conf["key"] = "127.0.0.1", "KEY"
    hw.tell_pc("take")
    assert pc.recv(50) == b"take KEY"
    print("RADIO OK")

asyncio.run(go())
