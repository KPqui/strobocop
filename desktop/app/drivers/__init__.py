from .sim import SimDriver
from .govee_ble import GoveeBleDriver
from .wiz import WizDriver


def is_wiz(f):
    return f.get("driver") == "wiz" or str(f.get("model", "")).upper().startswith("WIZ")


class MultiDriver:
    """Govee (Bluetooth) and WiZ (Wi-Fi) lamps side by side: each lamp goes to its own driver."""
    name = "govee_ble+wiz"

    def __init__(self, parts):
        self.parts = parts

    @property
    def status(self):
        out = {}
        for d in self.parts:
            out.update(d.status)
        return out

    def latency(self):
        out = {}
        for d in self.parts:
            out.update(d.latency())
        return out

    def hit_lag(self):
        out = {}
        for d in self.parts:
            out.update(d.hit_lag() if hasattr(d, "hit_lag") else {})
        return out

    def seen(self):
        out = {}
        for d in self.parts:
            out.update(d.seen() if hasattr(d, "seen") else {})
        return out

    async def start(self):
        for d in self.parts:
            await d.start()

    async def send(self, frame, **kw):
        for d in self.parts:
            await d.send({k: v for k, v in frame.items() if k in d.bulbs}, **kw)

    async def stop(self):
        for d in self.parts:
            await d.stop()


def make_driver(cfg):
    kind = cfg.get("driver", "sim")
    fx = cfg["fixtures"]
    if kind == "sim":
        return SimDriver(fx)
    wiz = [f for f in fx if is_wiz(f)]
    gov = [f for f in fx if not is_wiz(f)]
    parts = ([GoveeBleDriver(gov)] if gov else []) + ([WizDriver(wiz)] if wiz else [])
    if len(parts) == 1:
        return parts[0]
    return MultiDriver(parts) if parts else SimDriver(fx)
