from .sim import SimDriver
from .govee_ble import GoveeBleDriver


def make_driver(cfg):
    kind = cfg.get("driver", "sim")
    if kind == "govee_ble":
        return GoveeBleDriver(cfg["fixtures"])
    return SimDriver(cfg["fixtures"])
