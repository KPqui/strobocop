"""
Philips Smart LED / WiZ bulbs over your own Wi-Fi, straight from the PC (no app, no cloud).

Protocol: small JSON messages over UDP to port 38899 of each bulb (same as pywizlight / Home Assistant):
  {"method":"setPilot","params":{"r":255,"g":0,"b":0,"dimming":80}}   colour + brightness (10-100 %)
  {"method":"setPilot","params":{"state":false}}                     off
  {"method":"getPilot","params":{}}                                   asks; the answer carries the bulb's mac
The WiZ app needs Settings > Security > "Allow local communication" switched on.

Bulbs are found by their mac (stored in DATA/fixtures.json), so a new IP from the router doesn't matter:
the driver asks the whole home network every 20 s while a bulb doesn't answer.
Every setPilot gets an answer; its round trip is shown as the lamp's status and latency.
"""
import asyncio
import collections
import json
import os
import socket
import subprocess
import time

PORT = 38899
CAP = 20.0            # messages a second per bulb at most (only the newest value is ever sent)
MIN_DIM = 10          # the bulbs take dimming 10-100; darker = dimming 10 with a darker colour
AWAKE = 0.04          # a tiny "how are you" every 40 ms to every bulb that got nothing else: test 2026-12-19 whether
                      # this keeps the bulbs' Wi-Fi from napping between router beacons (answers took 110-200 ms)
SILENT_S = 60         # no bulb answered for this long: open the socket again (the PC may have a new address)
OFF_BELOW = 0.5       # brightest channel (0-255) under this = off (or the dimmest glow while keep_on)


_ADAPTERS = None


def adapters():
    """[(ipv4, kind, description)] of this PC: kind 'wired', 'wifi' or 'other' (Windows only; elsewhere [])."""
    global _ADAPTERS
    if _ADAPTERS is not None:
        return _ADAPTERS
    _ADAPTERS = []
    if os.name != "nt":
        return _ADAPTERS
    ps = ("Get-NetIPAddress -AddressFamily IPv4 | ForEach-Object { $a = Get-NetAdapter -InterfaceIndex $_.InterfaceIndex "
          "-ErrorAction SilentlyContinue; if ($a -and $a.Status -eq 'Up') { $_.IPAddress + '|' + $a.PhysicalMediaType + '|' + $a.InterfaceDescription } }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=8,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except Exception:
        return _ADAPTERS
    for line in out.splitlines():
        parts = line.strip().split("|", 2)
        if len(parts) != 3:
            continue
        ip, media, desc = parts
        d = desc.lower()
        if any(w in d for w in ("proton", "wireguard", "wintun", "tap-", "vpn", "virtual", "hyper-v", "loopback")):
            kind = "other"
        elif "802.3" in media:
            kind = "wired"
        elif "802.11" in media or "wireless" in d or "wi-fi" in d or "wlan" in d:
            kind = "wifi"
        else:
            kind = "other"
        _ADAPTERS.append((ip, kind, desc))
    return _ADAPTERS


def lan_ip():
    """This PC's home-network address: the LAN cable first if it is plugged in, then Wi-Fi (192.168.x first).
    Sockets are bound to it: with a VPN (Proton) on, Windows sends messages to a single bulb into the VPN tunnel
    otherwise, where they get lost (broadcasts still went out, so bulbs were found but didn't react)."""
    home = lambda ip: ip.startswith("192.168.") or (ip.split(".")[0] == "172" and 16 <= int(ip.split(".")[1]) <= 31)
    for want in ("wired", "wifi"):
        for ip, kind, _ in adapters():
            if kind == want and home(ip):
                return ip
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.178.1", 9))
        ips.add(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    hs = sorted(ip for ip in ips if ip.startswith("192.168.")) + sorted(ip for ip in ips if home(ip) and not ip.startswith("192.168."))
    return (hs + ["0.0.0.0"])[0]


def lan_socket():
    so = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    so.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        so.bind((lan_ip(), 0))
    except OSError:
        so.bind(("0.0.0.0", 0))
    return so


def lan_broadcasts():
    """Broadcast addresses of this PC's home networks (a VPN adapter is skipped, it would swallow them)."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.178.1", 9))
        ips.add(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    out = []
    for ip in ips:
        a = ip.split(".")
        if ip.startswith("192.168.") or (a[0] == "172" and 16 <= int(a[1]) <= 31):
            out.append(".".join(a[:3] + ["255"]))
    return sorted(set(out)) + ["255.255.255.255"]


DEEP = 0.06           # KP 2026-12-20: wants "daaark deep, barely lighting"; levels below this stay at dimming 10
LIFT = 0.6            # level -> bulb dimming: shows were made for Govee bulbs, which look brighter at low levels;
                      # WiZ RGB light is dim at low dimming, so dark levels are lifted (perceptual curve)


def pilot(rgb, keep_on, tint=0.0, white=0.0):
    """(r, g, b) 0..255 -> setPilot params. Colour at full strength + the bulb's own dimming, like the Govee path.
    The part all three colours share goes to the bulb's white LEDs (cool + warm) (much brighter than mixed RGB white)."""
    m = max(rgb)
    if m < OFF_BELOW:
        if not keep_on:
            return {"state": False}
        return {"state": True, "r": 1, "g": 1, "b": 1, "dimming": MIN_DIM}
    x = m / 255
    col = [c * 255 / m for c in rgb]
    if x < DEEP:                            # the deep end: dimming 10 with an ever darker colour, so the bottom
        col = [c * (x / DEEP) ** 1.5 for c in col]   # 6 % of every level control is a smooth barely-there glow
        pct = MIN_DIM
    else:
        pct = MIN_DIM + (100 - MIN_DIM) * ((x - DEEP) / (1 - DEEP)) ** LIFT
    w = min(col)
    col = [round(c - w) for c in col]
    p = {"state": True, "r": col[0], "g": col[1], "b": col[2], "dimming": max(MIN_DIM, min(100, round(pct)))}
    if w >= 1:
        # warm colours (SUNDOWN, candle tones) use only the warm-white LED: the cool one made them yellowish and
        # less cosy (KP 2026-12-19). Cool / neutral whites (strobes) add the cool LED as the colour gets bluer.
        cool = min(1.0, rgb[2] / max(1e-6, rgb[0])) ** 2
        p["w"] = round(w)
        if tint > 0 and cool < 0.5:
            # WARM TINT (per lamp): part of the warm-white LED's light goes to red/amber instead. Only light that
            # uses the white LED (warm tones, whites) changes: a bulb whose warm white is yellower than the others
            # (KP's E27s next to the E14 candles) gets copper, saturated colours stay exactly as they were.
            x = w * tint * (1 - 2 * cool)
            p["w"] = round(w - x)
            p["r"] = min(255, p["r"] + round(x))
            p["g"] = min(255, p["g"] + round(x * 0.42))
        if cool * w >= 1:
            p["c"] = round(w * cool)
    if white > 0:                           # MASTER above its comfort spot: warm white joins in, then cool white too
        p["w"] = round(p.get("w", 0) + (255 - p.get("w", 0)) * min(1.0, white * 1.5))
        p["c"] = round(p.get("c", 0) + (255 - p.get("c", 0)) * max(0.0, white * 1.5 - 0.5))
    if max(col) == 0 and "w" not in p:
        p.update(r=1, g=1, b=1)
    return p


def norm_mac(m):
    return "".join(ch for ch in str(m or "").lower() if ch in "0123456789abcdef")


OFF_S = 6.0          # a bulb silent this long, while others answered, had its power cut (they are asked 25 times a second);
LIT_S = 2.0          # this long is enough if it comes back lit although it was told off (WiZ bulbs light up when power returns)
BOOT_WAIT = 3.0     # s after start: a bulb isn't told anything before its own state was read (or this passed)


def from_pilot(res):
    """What a bulb shows now, from its getPilot answer, as the rgb STROBOCOP would send for it (inverse of pilot)."""
    if not res.get("state"):
        return (0.0, 0.0, 0.0)
    dim = max(MIN_DIM, min(100, float(res.get("dimming", 100))))
    if "r" in res or "g" in res or "b" in res:
        w, c = float(res.get("w", 0)), float(res.get("c", 0))
        col = [float(res.get(k, 0)) + w * f + c * g for k, f, g in (("r", 1.0, 0.85), ("g", 0.66, 0.9), ("b", 0.35, 1.0))]
    else:                                     # white by temperature or a WiZ scene: call it warm white
        tk = float(res.get("temp", 2700))
        col = [255.0, 170.0 + min(60.0, (tk - 2700) / 40), 90.0 + min(140.0, (tk - 2700) / 20)]
    mx = max(col) or 1.0
    m = 255 * (dim / 100) ** (1 / 0.6)
    return tuple(round(v / mx * m, 1) for v in col)


class _Proto(asyncio.DatagramProtocol):
    def __init__(self, drv):
        self.drv = drv

    def datagram_received(self, data, addr):
        try:
            msg = json.loads(data.decode("utf-8", "replace"))
        except ValueError:
            return
        self.drv.on_reply(msg, addr[0])


class _Bulb:
    def __init__(self, fx):
        self.fx = fx
        self.mac = norm_mac(fx.get("mac"))
        self.ip = fx.get("ip") or None
        self.want = None
        self.keep_on = False
        self.unlimited = False
        self.pending = collections.deque(maxlen=200)
        self.changed = asyncio.Event()
        self.sent_at = None          # monotonic time of the newest unanswered message
        self.last_reply = 0.0
        self.rtt = collections.deque(maxlen=200)
        self.status = "searching"
        self.sent_p = None           # what the bulb was last told
        self.last_t = 0.0
        self.due = False             # a newer value waits for this bulb's speed limit
        self.align_ms = 0.0          # extra delay so quicker bulbs wait for the slowest one (from answer times)
        self.n_sent = 0              # setPilot messages sent / answered since the last log line
        self.n_ans = 0
        self.ping_t = 0.0
        self.again = None            # (time, params): a hit is sent a second time 20 ms later (Wi-Fi loses some)
        self.seen = None             # what the bulb was showing when STROBOCOP started (from its first answer)

    def delay_ms(self):
        return min(400.0, max(0.0, float(self.fx.get("delay_ms") or 0) + self.align_ms))

    def take_due(self):
        now = time.perf_counter()
        while self.pending and self.pending[0][0] <= now:
            self.want = self.pending.popleft()[1]
        return self.pending[0][0] - now if self.pending else None


class WizDriver:
    name = "wiz"

    def __init__(self, fixtures):
        self.bulbs = {f["id"]: _Bulb(f) for f in fixtures}
        self.tr = None
        self.tasks = []
        self.log_t = time.perf_counter()
        self.work, self.work_white = set(), {}
        self.repeat = 2.0
        self.flipped = []            # bulbs just switched on at the wall
        self.heard, self.blind = 0.0, -1e9     # when any bulb answered; when none did for a moment (router, PC asleep)
        self.t0 = time.perf_counter()

    @property
    def status(self):
        return {k: b.status for k, b in self.bulbs.items()}

    def latency(self):
        out = {}
        for k, b in self.bulbs.items():
            if b.rtt:
                xs = sorted(b.rtt)
                out[k] = round(1000 * xs[len(xs) // 2])
        return out

    def hit_lag(self):
        return {}

    def seen(self):
        """Each bulb's state at start (read before anything was sent), so a restart can carry on from it."""
        return {k: b.seen for k, b in self.bulbs.items() if b.seen is not None}

    def say_again(self, fid):
        """The bulb changed its light by itself."""
        if fid in self.bulbs:
            self.bulbs[fid].sent_p = None

    async def start(self):
        self.t0, self.white = time.perf_counter(), 0.0
        self.heard = self.t0
        for b in self.bulbs.values():
            b.last_reply = 0.0       # what was before says nothing about now
        try:
            await self._open()
        except OSError as ex:                      # no network yet (after a power cut the router is slower): _find tries again
            print(time.strftime("%H:%M:%S"), "WiZ: no network yet:", ex, flush=True)
        self.tasks = [asyncio.create_task(self._find()), asyncio.create_task(self._tick())]

    async def _open(self):
        """(Re)open the socket on this PC's home-network address of right now."""
        global _ADAPTERS
        _ADAPTERS = None
        loop = asyncio.get_running_loop()
        sock = await asyncio.to_thread(lan_socket)       # asking Windows for its adapters takes a moment
        me = sock.getsockname()[0]
        kind = next((f"{k} ({d})" for ip, k, d in adapters() if ip == me), "")
        print(time.strftime("%H:%M:%S"), "WiZ: sending from", me, kind, flush=True)
        old = self.tr
        self.tr, _ = await loop.create_datagram_endpoint(lambda: _Proto(self), sock=sock)
        if old:
            old.close()

    def _out(self, ip, msg):
        if self.tr is None:
            return
        try:
            self.tr.sendto(json.dumps(msg, separators=(",", ":")).encode(), (ip, PORT))
        except OSError:
            pass

    def on_reply(self, msg, ip):
        res = msg.get("result") or {}
        mac = norm_mac(res.get("mac"))
        now = time.perf_counter()
        for b in self.bulbs.values():
            if (mac and b.mac == mac) or (not mac and b.ip == ip):
                if b.ip != ip:
                    print(time.strftime("%H:%M:%S"), b.fx.get("name", b.fx["id"]), "found at", ip, flush=True)
                b.ip = ip
                if now - self.heard > 1.5:
                    self.blind = now
                self.heard = now
                gap, lit = now - b.last_reply, res.get("state") is True and (b.sent_p or {}).get("state") is False
                if now - self.t0 > 60 and (gap > OFF_S or gap > LIT_S and lit) and now - self.blind > 180:
                    self.flipped.append(b.fx["id"])
                    b.sent_p = None                      # it shows its own light now: say ours again
                b.last_reply = now
                if b.seen is None and b.sent_p is None and msg.get("method") == "getPilot" and "state" in res:
                    b.seen = from_pilot(res)
                if msg.get("method") == "setPilot":
                    b.n_ans += 1
                if msg.get("method") == "setPilot" and b.sent_at is not None:
                    b.rtt.append(now - b.sent_at)
                    b.sent_at = None
                ms = self.latency().get(b.fx["id"])
                b.status = "online · wifi" + (f" · {ms} ms" if ms is not None else "") + (f" · +{b.align_ms:.0f} align" if b.align_ms >= 1 else "")
                if msg.get("error"):
                    b.status = "error: " + str(msg["error"].get("message", msg["error"]))[:40]

    async def _find(self):
        """Ask the home network for bulbs until every lamp has answered; then check every 20 s."""
        opened = time.perf_counter()
        while True:
            now = time.perf_counter()
            if self.bulbs and now - opened > SILENT_S and all(now - b.last_reply > SILENT_S for b in self.bulbs.values()):
                # every bulb silent for a minute: this PC may have a new address (router restarted, network came up
                # after STROBOCOP did), and a socket bound to the old one never hears anything again
                opened = now
                try:
                    await self._open()
                except OSError as ex:
                    print(time.strftime("%H:%M:%S"), "WiZ: no network:", ex, flush=True)
            lost = [b for b in self.bulbs.values() if now - b.last_reply > 6]
            for b in lost:
                if b.ip:
                    self._out(b.ip, {"method": "getPilot", "params": {}})
                if b.last_reply and now - b.last_reply > 6:
                    b.status = "no answer (Wi-Fi?)"
            if any(not b.ip or now - b.last_reply > 6 for b in self.bulbs.values()):
                for bc in lan_broadcasts():
                    self._out(bc, {"method": "getPilot", "params": {}})
            await asyncio.sleep(3 if lost else 20)

    def _push(self, b, now):
        """Send b.want if allowed now. Hits (big jumps) go out at once, in the same moment for every bulb;
        small steps of a fade at most max_hz a second. Called for all bulbs together, so they fire together."""
        if b.want is None or not b.ip:
            return
        if b.seen is None and now - self.t0 < BOOT_WAIT:
            return                               # first read what it shows, so a restart doesn't flash it
        if b.fx["id"] in self.work:              # WORK LIGHT: the bulb's own white, much better than mixed RGB
            ww = self.work_white
            p = {"state": True, "temp": int(max(2200, min(6500, float(ww.get("kelvin", 3600))))),
                 "dimming": int(max(MIN_DIM, min(100, float(ww.get("level", 100)))))}
        else:
            p = pilot(b.want, b.keep_on, float(b.fx.get("tint") or 0) / 100, self.white)
        big = False
        if p == b.sent_p:
            b.due = False
            if now - b.last_t < self.repeat:     # repeat the current value every 2 s: UDP can lose a message
                return
        else:
            o = b.sent_p or {}
            big = o.get("state") != p.get("state") or abs(o.get("dimming", 0) - p.get("dimming", 0)) >= 25 \
                or max(abs(o.get(k, 0) - p.get(k, 0)) for k in ("r", "g", "b")) >= 120
            hz = CAP if (b.unlimited or big) else min(CAP, float(b.fx.get("max_hz") or CAP))
            if now - b.last_t < 1.0 / max(0.5, hz):
                b.due = True
                return
        self._out(b.ip, {"method": "setPilot", "params": p})
        b.n_sent += 1
        if b.sent_at is None or now - b.sent_at > 1.0:   # an answer that never came doesn't count
            b.sent_at = now
        if p != b.sent_p and big:
            b.again = (now + 0.02, p)
        b.sent_p, b.last_t, b.due = p, now, False

    def _align(self):
        """Bulbs answer at different speeds (two chip types, Wi-Fi). Quicker ones wait half the difference of
        the typical answer time to the slowest, so hits land together. At most 40 ms."""
        med = {}
        for k, b in self.bulbs.items():
            if len(b.rtt) >= 5:
                xs = sorted(b.rtt)
                med[k] = xs[len(xs) // 2]
        if len(med) < 2:
            return
        top = max(med.values())
        for k, v in med.items():
            self.bulbs[k].align_ms = min(40.0, (top - v) * 1000 / 2)

    async def _tick(self):
        n = 0
        while True:
            await asyncio.sleep(0.005)
            now = time.perf_counter()
            for b in self.bulbs.values():
                if b.pending:
                    b.take_due()
                if b.again and now >= b.again[0]:
                    if b.again[1] == b.sent_p and b.ip:    # still the newest value: say it once more
                        self._out(b.ip, {"method": "setPilot", "params": b.again[1]})
                        b.n_sent += 1
                    b.again = None
                if b.due or b.want is not None:
                    self._push(b, now)
                if AWAKE and b.ip and now - b.last_t > AWAKE and now - b.ping_t > AWAKE:
                    self._out(b.ip, {"method": "getPilot", "params": {}})
                    b.ping_t = now
            n += 1
            if n % 400 == 0:
                self._align()
            if now - self.log_t > 30:
                self.log_t = now
                parts = []
                for k, b in self.bulbs.items():
                    if not b.n_sent:
                        continue
                    xs = sorted(b.rtt)
                    q = (lambda f: round(1000 * xs[min(len(xs) - 1, int(f * len(xs)))])) if xs else (lambda f: -1)
                    parts.append(f"{b.fx.get('name', k)}: {b.n_sent} sent, {100 * b.n_ans // b.n_sent}% answered, "
                                 f"answer {q(0.5)}/{q(0.9)}/{q(0.99)} ms, align +{b.align_ms:.0f}")
                    b.n_sent = b.n_ans = 0
                if parts:
                    print(time.strftime("%H:%M:%S"), "WiZ 30 s:", " | ".join(parts), flush=True)

    async def send(self, frame, fast=False, keep_on=False, unlimited=False, off=(), work=(), work_white=None, white=0.0):
        self.work, self.work_white, self.white = set(work or ()), work_white or {}, white
        for fid, rgb in frame.items():
            b = self.bulbs.get(fid)
            if b is None:
                continue
            rgb = tuple(round(v, 1) for v in rgb)
            b.keep_on = keep_on and fid not in off
            b.unlimited = unlimited
            dms = 0 if unlimited else b.delay_ms()
            if dms:
                if not b.pending or b.pending[-1][1] != rgb:
                    b.pending.append((time.perf_counter() + dms / 1000, rgb))
            elif rgb != b.want:
                b.pending.clear()
                b.want = rgb
        now = time.perf_counter()
        for b in self.bulbs.values():                # all bulbs in one go: hits leave together
            if b.pending:
                b.take_due()
            self._push(b, now)

    async def stop(self):
        for t in self.tasks:
            t.cancel()
        if self.tr:
            self.tr.close()
