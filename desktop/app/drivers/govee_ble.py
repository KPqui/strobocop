"""
Govee bulbs over Bluetooth, straight from the PC (no app, no cloud, no Wi-Fi).

Protocol: 20-byte packets written to one GATT characteristic, last byte = XOR of the first 19.
It is reverse-engineered, so the colour command differs per model: tools/ble_probe.py finds
which variant ("A", "B" or "C") each bulb accepts; put it in fixtures.json as "color_cmd".
"""
import asyncio

CHAR = "00010203-0405-0607-0809-0a0b0c0d2b11"
KEEPALIVE = 2.0       # seconds; Govee drops idle connections
MAX_RATE = 25         # packets per second per bulb, more just queues up


def packet(*data):
    b = bytearray(data) + bytearray(19 - len(data))
    x = 0
    for v in b:
        x ^= v
    return bytes(b + bytearray([x]))


def power(on):
    return packet(0x33, 0x01, 0x01 if on else 0x00)


def brightness(pct):
    return packet(0x33, 0x04, max(1, min(255, int(pct * 2.55))))


def colour(variant, r, g, b):
    if variant == "A":
        return packet(0x33, 0x05, 0x02, r, g, b)
    if variant == "C":
        return packet(0x33, 0x05, 0x15, 0x01, r, g, b, 0, 0, 0, 0, 0, 0xFF, 0xFF)
    return packet(0x33, 0x05, 0x0D, r, g, b)


class _Bulb:
    def __init__(self, fx):
        self.fx = fx
        self.client = None
        self.want = None
        self.sent = None
        self.status = "offline"

    async def run(self):
        from bleak import BleakClient
        addr = self.fx.get("address")
        if not addr:
            self.status = "no address"
            return
        while True:
            try:
                self.status = "connecting"
                async with BleakClient(addr, timeout=15) as c:
                    self.client, self.status = c, "online"
                    await c.write_gatt_char(CHAR, power(True), response=False)
                    await c.write_gatt_char(CHAR, brightness(100), response=False)
                    last = 0.0
                    loop = asyncio.get_running_loop()
                    while c.is_connected:
                        now = loop.time()
                        if self.want is not None and self.want != self.sent:
                            await c.write_gatt_char(CHAR, colour(self.fx.get("color_cmd", "B"), *self.want), response=False)
                            self.sent, last = self.want, now
                        elif now - last > KEEPALIVE:
                            await c.write_gatt_char(CHAR, packet(0xAA, 0x01), response=False)
                            last = now
                        await asyncio.sleep(1 / MAX_RATE)
            except Exception as ex:  # out of range, bulb off, phone app holding it...
                self.status = "retrying: " + type(ex).__name__
            self.client, self.sent = None, None
            await asyncio.sleep(3)


class GoveeBleDriver:
    name = "govee_ble"

    def __init__(self, fixtures):
        self.bulbs = {f["id"]: _Bulb(f) for f in fixtures}
        self.tasks = []

    @property
    def status(self):
        return {k: b.status for k, b in self.bulbs.items()}

    async def start(self):
        self.tasks = [asyncio.create_task(b.run()) for b in self.bulbs.values()]

    async def send(self, frame):
        for fid, rgb in frame.items():
            if fid in self.bulbs:
                self.bulbs[fid].want = tuple(int(v) for v in rgb)

    async def stop(self):
        for t in self.tasks:
            t.cancel()
