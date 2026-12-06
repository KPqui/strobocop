"""
Govee bulbs over Bluetooth, straight from the PC (no app, no cloud, no Wi-Fi).

Protocol: 20-byte packets written to one GATT characteristic, last byte = XOR of the first 19.
It is reverse-engineered, so the colour command differs per model: ble_probe.py finds which
variant ("A", "B" or "C") each bulb accepts and stores it in DATA/fixtures.json as "color_cmd".

Brightness is sent with the bulb's own brightness command, and the colour at full strength.
Dimming by sending darker RGB values makes Govee bulbs shift hue and flicker.
"""
import asyncio

CHAR = "00010203-0405-0607-0809-0a0b0c0d2b11"
KEEPALIVE = 2.0       # seconds; Govee drops idle connections
GAP = 0.025           # at most 40 packets a second per bulb; only the newest value is ever sent
OFF_BELOW = 0.005     # under the bulb's dimmest step (~0.4%) = lamp off, so fades go all the way down first


def packet(*data):
    b = bytearray(data) + bytearray(19 - len(data))
    x = 0
    for v in b:
        x ^= v
    return bytes(b + bytearray([x]))


def power(on):
    return packet(0x33, 0x01, 0x01 if on else 0x00)


def brightness(pct):
    return packet(0x33, 0x04, max(1, min(255, round(pct * 2.55))))


def colour(variant, r, g, b):
    if variant == "A":
        return packet(0x33, 0x05, 0x02, r, g, b)
    if variant == "C":
        return packet(0x33, 0x05, 0x15, 0x01, r, g, b, 0, 0, 0, 0, 0, 0xFF, 0xFF)
    return packet(0x33, 0x05, 0x0D, r, g, b)


def split(rgb):
    """(r, g, b) 0..255 -> (full-strength colour, brightness %)"""
    m = max(rgb)
    if m <= 0:
        return (0, 0, 0), 0
    return tuple(round(c * 255 / m) for c in rgb), m / 255 * 100


class _Bulb:
    def __init__(self, fx):
        self.fx = fx
        self.want = None
        self.fast = False
        self.changed = asyncio.Event()
        self.sent_count = 0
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
                    self.status = "online"
                    sent_col, sent_bri, sent_fast, is_on = None, None, None, None
                    last = 0.0
                    loop = asyncio.get_running_loop()
                    while c.is_connected:
                        # wake as soon as a new value arrives (no fixed polling delay)
                        try:
                            await asyncio.wait_for(self.changed.wait(), timeout=KEEPALIVE / 2)
                        except asyncio.TimeoutError:
                            pass
                        self.changed.clear()
                        pkts = []
                        if self.want is not None:
                            col, bri = split(self.want)
                            on = bri / 100 >= OFF_BELOW
                            if on != is_on:
                                pkts.append(power(on))
                                is_on = on
                                sent_col = sent_bri = sent_fast = None
                            if on and self.fast:
                                # FAST: one packet per change, brightness baked into the colour
                                rgb = tuple(int(v) for v in self.want)
                                if sent_fast != rgb:
                                    if sent_bri != 100:
                                        pkts.append(brightness(100))
                                        sent_bri = 100
                                    pkts.append(colour(self.fx.get("color_cmd", "B"), *rgb))
                                    sent_fast, sent_col = rgb, None
                            elif on:
                                if sent_col is None or sum(abs(a - b) for a, b in zip(col, sent_col)) >= 2:
                                    pkts.append(colour(self.fx.get("color_cmd", "B"), *col))
                                    sent_col, sent_fast = col, None
                                lvl = max(1, min(255, round(bri * 2.55)))    # finest step the bulb takes
                                if sent_bri is None or lvl != round(sent_bri * 2.55):
                                    pkts.append(brightness(bri))
                                    sent_bri = bri
                        if not pkts and loop.time() - last > KEEPALIVE:
                            pkts.append(packet(0xAA, 0x01))
                        for p in pkts:
                            await c.write_gatt_char(CHAR, p, response=False)
                            last = loop.time()
                            self.sent_count += 1
                            await asyncio.sleep(GAP)
            except Exception as ex:  # out of range, bulb off, phone app holding it...
                self.status = "retrying: " + type(ex).__name__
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

    async def send(self, frame, fast=False):
        for fid, rgb in frame.items():
            b = self.bulbs.get(fid)
            if b is None:
                continue
            rgb = tuple(round(v, 1) for v in rgb)     # keep fractions: slow dim fades step finer
            if rgb != b.want or fast != b.fast:
                b.want, b.fast = rgb, fast
                b.changed.set()

    async def stop(self):
        for t in self.tasks:
            t.cancel()
