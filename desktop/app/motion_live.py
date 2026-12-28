"""LIGHT FOLLOWS ME (experiment on PLAY): rooms nobody is in go dark, whatever is on, and come back when somebody walks in.

The WiZ lamps notice people themselves (SpaceSense, switched on per room in the WiZ app) and tell it on UDP 38900 to whoever
registered. Safe by design: a room only ever goes dark after its lamps noticed somebody since the switch was turned on, a
restart turns it off, and nothing about who was where is saved or logged."""
import asyncio
import json
import sys
import time
from pathlib import Path

from drivers.wiz import PORT, lan_broadcasts, lan_ip, lan_socket, norm_mac

sys.path.insert(0, str(Path(__file__).resolve().parent / "device"))
from motion import Flow, from_wiz  # noqa: E402

LAMP_PORT = 38900
REGISTER = 15                          # s: the lamps forget who wants their news


class Live(asyncio.DatagramProtocol):
    def __init__(self):
        self.on, self.flow, self.tr, self.task, self.error = False, None, None, None, None

    async def start(self, fixtures):
        await self.stop()
        self.names = {norm_mac(f["mac"]): (f["id"], f.get("room") or "music") for f in fixtures if f.get("mac")}
        self.rooms = sorted({f.get("room") or "music" for f in fixtures})
        self.flow, self.pushed, self.error, self.on = Flow(self.rooms, None), [], None, True
        try:
            self.tr, _ = await asyncio.get_running_loop().create_datagram_endpoint(lambda: self, local_addr=("0.0.0.0", LAMP_PORT))
        except OSError as ex:
            self.error, self.on = f"Port {LAMP_PORT} is taken by another program.", False
            print("light follows me:", ex)
            return
        self.task = asyncio.create_task(self.register())

    async def stop(self):
        self.on = False
        if self.task:
            self.task.cancel()
        if self.tr:
            self.tr.close()
            await asyncio.sleep(0.01)      # the port is only free a moment later
        self.task = self.tr = None

    async def register(self):
        def say():
            me = lan_ip()
            msg = json.dumps({"method": "registration", "params": {"phoneIp": me, "register": True, "phoneMac": "aabbccddeeff"}}).encode()
            try:
                with lan_socket() as so:
                    for bc in lan_broadcasts():
                        so.sendto(msg, (bc, PORT))
            except OSError:
                pass                       # no network right now
        while True:
            await asyncio.to_thread(say)
            await asyncio.sleep(REGISTER)

    def datagram_received(self, data, addr):
        try:
            msg = json.loads(data)
            p = msg.get("params") or {}
            fid, room = self.names[norm_mac(p.get("mac"))]
        except (ValueError, AttributeError, KeyError, TypeError):
            return
        somebody = from_wiz(p) if msg.get("method") == "syncPilot" else None
        if somebody is None or not somebody and self.flow.seen[room] is None:      # "intl" alone can mean other things too
            return
        self.flow.event(room, somebody, time.monotonic())
        self.pushed.append(fid)            # the lamp has just changed its light by itself: ours has to be said again

    def dark(self):
        """The rooms that go dark now."""
        if not self.on:
            return set()
        lit = self.flow.lit(time.monotonic())
        return {r for r in self.rooms if self.flow.seen[r] is not None and r not in lit}

    def state(self):
        if not self.on:
            return {"on": False, "error": self.error}
        now, dark = time.monotonic(), self.dark()
        return {"on": True, "rooms": {r: "waiting" if s is None else "empty" if r in dark else "moving" if now - s < 20 else "quiet"
                                      for r, s in self.flow.seen.items()}}
