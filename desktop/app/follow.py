"""FOLLOW MODE: Crate Boy plays a recorded set on this PC and STROBOCOP lights it, by Crate Boy's play clock.

Contract v1 (Crate Boy, local only, http://127.0.0.1:8818):
  GET  /api/play/clock   {v, state stopped|playing|paused|test, set, audio, map, pos_s, at_ms, rate, lights, lead_ms, seq}
  POST /api/play/lights  {v, app, version, bulbs, connected, map_ok, status}   every ~2 s ("hello")
  POST /api/play/lead    {lead_ms}                                            when the lead is changed here
Position now = pos_s + (now_ms - at_ms) / 1000 while playing (same PC, same wall clock).
A cue for time t fires at t - lead_ms. Nothing is ever written into Crate Boy's or SO808's folders: the map is
only read. STROBOCOP doesn't need its window open for this: it runs from the tray.
"""
import asyncio
import json
import time

import aiohttp

URL = "http://127.0.0.1:8818"
POLL = 0.25
HELLO = 2.0


class Follower:
    def __init__(self):
        self.clock = None          # last clock answer
        self.ok = False            # Crate Boy answered recently
        self.status = "idle"
        self.map_key = None        # (path, mtime) of the loaded map
        self.seq = None
        self.err = None
        self.active = False        # we own the lamps for Crate Boy right now

    def pos(self, c=None):
        """Position in the set (s) now, from the clock sample."""
        c = c or self.clock
        p = float(c.get("pos_s") or 0)
        if c.get("state") in ("playing", "test"):
            p += (time.time() * 1000 - float(c.get("at_ms") or 0)) / 1000 * float(c.get("rate") or 1.0)
        return p

    async def run(self, on_clock, hello_info):
        """on_clock(clock or None) is called after every poll; hello_info() gives the hello body."""
        last_hello = 0.0
        to = aiohttp.ClientTimeout(total=0.6)
        async with aiohttp.ClientSession(timeout=to) as s:
            while True:
                try:
                    async with s.get(URL + "/api/play/clock") as r:
                        c = await r.json(content_type=None) if r.status == 200 else None
                    if c is not None and int(c.get("v", 0)) != 1:
                        c = None
                    self.clock, self.ok, self.err = c, c is not None, None
                except Exception as ex:          # Crate Boy not running (or not PLAY-ready): nothing to follow
                    self.clock, self.ok, self.err = None, False, type(ex).__name__
                try:
                    on_clock(self.clock)
                except Exception as ex:
                    self.err = f"{type(ex).__name__}: {ex}"
                    print(time.strftime("%H:%M:%S"), "FOLLOW error:", self.err, flush=True)
                now = time.monotonic()
                if self.ok and now - last_hello > HELLO:
                    last_hello = now
                    try:
                        async with s.post(URL + "/api/play/lights", data=json.dumps(hello_info()),
                                          headers={"Content-Type": "application/json"}) as r:
                            await r.read()
                    except Exception:
                        pass
                await asyncio.sleep(POLL if self.ok else 2.0)

    async def post_lead(self, lead_ms):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=1.0)) as s:
                async with s.post(URL + "/api/play/lead", data=json.dumps({"v": 1, "lead_ms": int(lead_ms)}),
                                  headers={"Content-Type": "application/json"}) as r:
                    await r.read()
        except Exception:
            pass
