"""
Govee bulbs over Bluetooth, straight from the PC (no app, no cloud, no Wi-Fi).

Protocol: 20-byte packets written to one GATT characteristic, last byte = XOR of the first 19.
It is reverse-engineered, so the colour command differs per model: ble_probe.py finds which
variant ("A", "B" or "C") each bulb accepts and stores it in DATA/fixtures.json as "color_cmd".

Brightness is sent with the bulb's own brightness command, and the colour at full strength.
Dimming by sending darker RGB values makes Govee bulbs shift hue and flicker.

Timing: each write waits for the bulb's acknowledgement, so commands never pile up in the
Bluetooth queue (a pile-up is what made lamps lag by different, changing amounts). Only the
newest value is sent. The PC also asks Windows for its fastest Bluetooth timing, and faster
bulbs wait for the slowest one, so all lamps change together.
"""
import asyncio
import collections
import time

CHAR = "00010203-0405-0607-0809-0a0b0c0d2b11"
KEEPALIVE = 2.0       # seconds; Govee drops idle connections
GAP = 0.025           # at most 40 packets a second per bulb; only the newest value is ever sent
OFF_BELOW = 0.005     # under the bulb's dimmest step = lamp off, so fades go all the way down first
LOW_BRI = 20          # brightness setting used for dim light in FAST mode (finer steps near black)
CAP = 8.0             # packets a second per bulb on average (Govee flagged a bulb for "high-frequency access")
BURST = 4.0           # a few may go out at once (a hit after a quiet moment), then the average applies
# Govee warned KP on 2026-12-11 07:07 UTC about the bulb "Fensterbrett" and watches it for 72 h: until then that
# bulb (by name; if no lamp is called that, the quick E14 lamps, which send the most) gets very few packets
QUIET_UNTIL = 1797232020         # 2026-12-14 07:07 UTC
QUIET_CAP = 2.0
PACE = 0.045          # seconds between packets to one bulb: about what a Govee bulb keeps up with


def packet(*data):
    b = bytearray(data) + bytearray(19 - len(data))
    x = 0
    for v in b:
        x ^= v
    return bytes(b + bytearray([x]))


def power(on):
    return packet(0x33, 0x01, 0x01 if on else 0x00)


def bri_scale(fx):
    """Bulbs that take colour command B (0x0D) count brightness 0-100, older ones 0-255.
    Sending >100 to a 0-100 bulb gives random-looking results."""
    return int(fx.get("bri_scale") or (100 if fx.get("color_cmd", "B") == "B" else 255))


def bri_byte(pct, scale):
    return max(1, min(scale, round(pct / 100 * scale)))


def brightness(pct, scale=100):
    return packet(0x33, 0x04, bri_byte(pct, scale))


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


RTT = {}              # bulb id -> average acknowledgement time in seconds (shared, for alignment)


def _speed_up(client):
    """Ask Windows 11 for short Bluetooth connection intervals (default is slower). Silently skipped elsewhere."""
    try:
        from winrt.windows.devices.bluetooth import BluetoothLEPreferredConnectionParameters as P
        client._backend._requester.request_preferred_connection_parameters(P.throughput_optimized)
        return True
    except Exception:
        return False


def _link_interval(client):
    """The Bluetooth connection interval Windows actually agreed with this bulb, in ms (None if unknown).
    A command waits up to one interval for its radio slot, so this is the part of the delay that can
    differ after every reconnect (7.5 ms fast link vs 30-50 ms default)."""
    try:
        cp = client._backend._requester.get_connection_parameters()
        return round(cp.connection_interval * 1.25, 2)
    except Exception:
        return None


class _Bulb:
    def delay_ms(self):
        dms = self.fx.get("delay_ms")
        if dms is None:
            dms = {"H600C": 150}.get(self.fx.get("model"), 0)   # measured: E14 reacts ~150 ms before E27
        return min(400.0, max(0.0, float(dms)))

    def offer(self, rgb, fast, due):
        """A new value for this lamp. A hit (a jump up to bright) is latched until it has gone out: a short flash
        that came and went during one packet pause was dropped before, so hits were missed or came a beat late."""
        if self.latched:
            self.after = (rgb, fast, due)       # goes out right after the hit
            return
        if max(rgb) - self.sent_max > 100 and max(rgb) > 150:
            self.latched = True
        self.want, self.fast, self.want_t = rgb, fast, due

    def take_due(self):
        """Newest delayed value whose time has come; returns seconds until the next one (or None)."""
        now = time.monotonic()
        while self.pending and self.pending[0][0] <= now:
            due, rgb, fast = self.pending.popleft()
            self.offer(rgb, fast, due)
        return self.pending[0][0] - now if self.pending else None

    def __init__(self, fx):
        self.fx = fx
        self.want = None
        self.latched = False      # a hit that hasn't gone out yet
        self.after = None         # what follows it
        self.sent_max = 0.0       # brightest channel of what the lamp shows now
        self.want_t = 0.0         # when the newest value was due: hits are measured from here to the radio
        self.hit_lags = collections.deque(maxlen=40)   # seconds from "due" to written, for hits
        self.fast_link = False
        self.fast = False
        self.unlimited = False    # LAMP TEST: no speed limit, so the test shows what the bulb really does
        self.keep_on = False      # RAVE: never switch off between hits (power-on is slow), go to the dimmest step instead
        self.align = True
        self.resp = False         # H6008 refuses acknowledged writes: all bulbs use the same unacknowledged path
        self.scale = bri_scale(fx)
        self.changed = asyncio.Event()
        self.pending = collections.deque(maxlen=200)   # (due time, rgb, fast) waiting for this lamp's delay
        self.sent_count = 0
        self.status = "offline"
        self.quiet = False        # see QUIET_UNTIL
        self.link_ms = None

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
                    fast_link = self.fast_link = _speed_up(c)
                    await asyncio.sleep(1.0)                  # let Windows settle the new link timing
                    self.link_ms = _link_interval(c)
                    self.status = "online" + (" · fast link" if fast_link else "") + (f" · {self.link_ms:g} ms link" if self.link_ms else "")
                    print(time.strftime("%H:%M:%S"), self.fx.get("name", self.fx["id"]), "connected:", self.status, flush=True)
                    con_t, sent0 = time.monotonic(), self.sent_count
                    sent_col, sent_bri, sent_fast, is_on = None, None, None, None
                    last = 0.0
                    batch_t = 0.0
                    big_t = 0.0
                    sent_last = None
                    loop = asyncio.get_running_loop()
                    tokens, tok_t = BURST, loop.time()
                    while c.is_connected:
                        # wake as soon as a new value arrives (no fixed polling delay)
                        nxt = self.take_due()
                        try:
                            await asyncio.wait_for(self.changed.wait(), timeout=min(KEEPALIVE / 2, nxt) if nxt is not None else KEEPALIVE / 2)
                        except asyncio.TimeoutError:
                            pass
                        self.changed.clear()
                        self.take_due()
                        # never more updates than this bulb can show (LAMP SPEED); whatever is newest after the wait is sent
                        hz = float(self.fx.get("max_hz") or {"H600C": 8, "H6008": 0.5}.get(self.fx.get("model"), 4))
                        step = 0.8 / max(0.5, hz)
                        if hz < 2:
                            # slow bulbs crossfade on their own (~0.5-0.8 s): a new target every ~0.45 s makes them
                            # glide along a moving look instead of sitting on one value for 1.6 s. Hard hits can't
                            # get faster than the bulb anyway, they just glide more.
                            step = min(step, 0.45)
                        # small steps of a slow curve may go out more often: the bulb's own ~1 s crossfade
                        # glides between them, so slow looks move smoothly even on lamps that can't do hits
                        w = self.want
                        small_step = 0.07 if self.fx.get("model") == "H600C" else 0.25
                        big = not (w is not None and sent_last is not None and max(abs(a - b) for a, b in zip(w, sent_last)) <= 40)
                        if not big:
                            # the E14 has no crossfade of its own: small steps go out as fast as it takes them,
                            # so slow curves look smooth instead of blocky
                            gap = min(step, small_step) - (loop.time() - batch_t)
                        else:
                            # a hit: it only has to wait for the last HIT (small curve steps in between don't use up
                            # the hit budget), and just a moment after the last small step. Without this a hit that
                            # comes during a moving look went out up to a whole step late (E27: 1.6 s).
                            # The PACE pause after every packet already spaces packets out, so a hit doesn't wait
                            # for the small-step rhythm either: that wait (0-70 ms) made hits in a moving show land
                            # later than the hits of the sync check, by a different amount each time.
                            gap = step - (loop.time() - big_t)
                        # budget: on average CAP packets a second. Small curve steps wait for it; hits only when
                        # the budget is really empty (they are what you see on the beat)
                        quiet = self.quiet and time.time() < QUIET_UNTIL
                        cap = QUIET_CAP if quiet else CAP
                        tokens = min(BURST, tokens + (loop.time() - tok_t) * cap)
                        tok_t = loop.time()
                        need = (1.0 if quiet else -BURST) if big else 2.0   # hits may borrow; the small steps after them pay it back
                        if tokens < need and not self.unlimited:
                            gap = max(gap, (need - tokens) / cap)
                        if gap > 0 and batch_t and not self.unlimited:
                            if big:
                                await asyncio.sleep(gap)
                                self.changed.clear()
                            else:
                                # a small step waits for its turn, but a hit that arrives meanwhile goes right away
                                end = loop.time() + gap
                                while loop.time() < end:
                                    try:
                                        await asyncio.wait_for(self.changed.wait(), end - loop.time())
                                    except asyncio.TimeoutError:
                                        break
                                    self.changed.clear()
                                    self.take_due()
                                    w2 = self.want
                                    if self.latched or (w2 is not None and sent_last is not None
                                                        and max(abs(a - b) for a, b in zip(w2, sent_last)) > 40):
                                        big = True
                                        break
                        self.take_due()
                        pkts = []
                        if self.want is not None:
                            col, bri = split(self.want)
                            on = bri / 100 >= OFF_BELOW or (self.keep_on and is_on is True)
                            if on != is_on:
                                pkts.append(power(on))
                                is_on = on
                                sent_col = sent_bri = sent_fast = None
                            if on and self.fast:
                                # FAST: one packet per change, brightness baked into the colour.
                                # Dim light (under ~15 %) runs on a low brightness setting with the colour
                                # scaled up, so a fade into the dark moves in steps 5x finer instead of
                                # visible jumps of 1/255 of full light.
                                m = max(self.want)
                                # black is black at any brightness setting: in the dark the bulb is put back on full
                                # brightness, so a hit out of black is always ONE packet (same delay every time)
                                low = 0 < m < (0.18 if sent_bri == LOW_BRI else 0.15) * 255
                                bt = LOW_BRI if low else 100
                                k = 100 / bt
                                rgb = tuple(min(255, int(round(v * k))) for v in self.want)
                                if sent_fast != rgb or sent_bri != bt:
                                    cp = colour(self.fx.get("color_cmd", "B"), *rgb)
                                    if sent_bri != bt:
                                        bp = brightness(bt, self.scale)
                                        # order so the switch can only dip for a moment, never flash
                                        # (a hit from the dark goes brightness-first: it lands at once)
                                        jump = sent_last is None or m - max(sent_last) > 40
                                        pkts += [bp, cp] if sent_bri is None or bt < sent_bri or jump else [cp, bp]
                                        sent_bri = bt
                                    else:
                                        pkts.append(cp)
                                    sent_fast, sent_col = rgb, None
                            elif on:
                                if bri > 0 and (sent_col is None or sum(abs(a - b) for a, b in zip(col, sent_col)) >= 2):
                                    pkts.append(colour(self.fx.get("color_cmd", "B"), *col))
                                    sent_col, sent_fast = col, None
                                lvl = bri_byte(bri, self.scale)              # finest step the bulb takes
                                if sent_bri is None or lvl != bri_byte(sent_bri, self.scale):
                                    pkts.append(brightness(bri, self.scale))
                                    sent_bri = bri
                        if not pkts and loop.time() - last > KEEPALIVE:
                            pkts.append(packet(0xAA, 0x01))
                        if pkts and self.align and RTT:
                            # faster bulbs wait for the slowest so every lamp changes at the same moment
                            mine = RTT.get(self.fx["id"], 0)
                            lag = (max(RTT.values()) - mine) / 2
                            if 0.003 < lag < 0.2:
                                await asyncio.sleep(lag)
                        if pkts and pkts[-1][1] != 0x01 or (pkts and pkts[0][0] == 0x33):
                            batch_t = loop.time()        # a real change went out (not just a keepalive)
                            if big:
                                big_t = batch_t
                            sent_last = tuple(self.want) if self.want is not None else None
                        if pkts and pkts[0][0] == 0x33:
                            tokens -= len(pkts)
                        hit = big and self.want is not None and max(self.want) > 100 and pkts and pkts[0][0] == 0x33
                        due_t, col_t, sending = self.want_t, None, self.want
                        for p in pkts:
                            t0 = time.perf_counter()
                            if p[1] in (0x04, 0x05) and col_t is None:
                                col_t = time.monotonic()      # the first light packet: the change starts here
                            if self.resp:
                                try:
                                    await c.write_gatt_char(CHAR, p, response=True)
                                except Exception as ex:
                                    if not c.is_connected:
                                        raise
                                    self.resp = False        # this bulb only takes unacknowledged writes
                                    print(self.fx["id"], "no acknowledged writes:", ex)
                                    await c.write_gatt_char(CHAR, p, response=False)
                                else:
                                    dt = time.perf_counter() - t0
                                    RTT[self.fx["id"]] = 0.8 * RTT.get(self.fx["id"], dt) + 0.2 * dt
                            else:
                                await c.write_gatt_char(CHAR, p, response=False)
                                await asyncio.sleep(PACE)     # no acknowledgement: pace by hand so nothing queues up
                            last = loop.time()
                            self.sent_count += 1
                        if hit and due_t and col_t:
                            self.hit_lags.append(col_t - due_t)
                        if pkts and pkts[0][0] == 0x33 and sending is not None:
                            self.sent_max = max(sending)
                        # (a new hit may have arrived during the packet pauses: only the one just sent is released)
                        if self.latched and pkts and pkts[0][0] == 0x33 and sending is self.want:
                            self.latched = False              # the hit is out: what came after it is next
                            if self.after:
                                rgb, fast, due = self.after
                                self.after = None
                                self.offer(rgb, fast, due)
                                self.changed.set()
                # the loop ends when the link drops by itself: say so (the E27s kept dropping during shows)
                dur = time.monotonic() - con_t
                print(time.strftime("%H:%M:%S"), self.fx.get("name", self.fx["id"]), "link dropped after %.0f s, %.1f packets/s" % (dur, (self.sent_count - sent0) / max(1.0, dur)), flush=True)
            except Exception as ex:  # out of range, bulb off, phone app holding it...
                self.status = "retrying: " + type(ex).__name__
                print(time.strftime("%H:%M:%S"), self.fx.get("name", self.fx["id"]), "error:", type(ex).__name__, str(ex)[:120], flush=True)
                RTT.pop(self.fx["id"], None)
            await asyncio.sleep(3)


class GoveeBleDriver:
    name = "govee_ble"

    def __init__(self, fixtures):
        self.bulbs = {f["id"]: _Bulb(f) for f in fixtures}
        named = [b for b in self.bulbs.values() if "fenster" in (b.fx.get("name", "") + " " + b.fx["id"]).lower()]
        behind = ("behind", "back", "rear", "hinten", "wall", "wand")
        for b in named or [b for b in self.bulbs.values() if b.fx.get("model") == "H600C"
                           and not any(w in (b.fx.get("name", "") + " " + b.fx["id"]).lower() for w in behind)]:
            b.quiet = True
        self.tasks = []

    @property
    def status(self):
        return {k: b.status for k, b in self.bulbs.items()}

    async def start(self):
        self.tasks = [asyncio.create_task(b.run()) for b in self.bulbs.values()]

    def hit_lag(self):
        """Per bulb: how long a hit waits in the PC before it goes to the radio (median, worst of the last 40), ms."""
        out = {}
        for k, b in self.bulbs.items():
            xs = sorted(b.hit_lags)
            if xs:
                out[k] = {"med": round(1000 * xs[len(xs) // 2]), "max": round(1000 * xs[-1]), "n": len(xs), "fast_link": b.fast_link,
                          "link_ms": b.link_ms}
        return out

    def latency(self):
        return {k: round(v * 1000) for k, v in RTT.items()}

    async def send(self, frame, fast=False, keep_on=False, unlimited=False, off=(), work=(), work_white=None, white=0.0):
        for fid, rgb in frame.items():
            b = self.bulbs.get(fid)
            if b is None:
                continue
            rgb = tuple(round(v, 1) for v in rgb)     # keep fractions: slow dim fades step finer
            b.keep_on = keep_on and fid not in off     # ON/OFF: a lamp switched off really gets the power-off command
            b.unlimited = unlimited
            dms = 0 if unlimited else b.delay_ms()
            if dms:
                # LAMP DELAY: the value goes out this much later, without slowing how often the bulb is updated
                if not b.pending or b.pending[-1][1:] != (rgb, fast):
                    b.pending.append((time.monotonic() + dms / 1000, rgb, fast))
                    b.changed.set()
            elif rgb != b.want or fast != b.fast:
                b.pending.clear()
                b.offer(rgb, fast, time.monotonic())
                b.changed.set()

    async def stop(self):
        for t in self.tasks:
            t.cancel()
        if self.tasks:                             # wait until the bulbs are let go: they take one connection at a time
            await asyncio.wait(self.tasks, timeout=8)
