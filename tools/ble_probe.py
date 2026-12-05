"""
Govee Bluetooth probe: finds your Govee bulbs nearby and tests whether
the PC can control them over Bluetooth (no app, no cloud, no Wi-Fi).

Setup (once, in a terminal):
    py -m pip install bleak
Run:
    py ble_probe.py
Watch the bulbs and note what each test step does.
"""
import asyncio
from bleak import BleakScanner, BleakClient

CHAR = "00010203-0405-0607-0809-0a0b0c0d2b11"  # Govee control characteristic


def packet(*data):
    b = bytearray(data) + bytearray(19 - len(data))
    x = 0
    for v in b:
        x ^= v
    return bytes(b + bytearray([x]))


POWER = lambda on: packet(0x33, 0x01, 0x01 if on else 0x00)
BRIGHT = lambda pct: packet(0x33, 0x04, max(1, min(255, int(pct * 2.55))))
# Govee models use different colour commands; we try the known variants.
COLOR_VARIANTS = {
    "A (0x02)": lambda r, g, b: packet(0x33, 0x05, 0x02, r, g, b),
    "B (0x0D)": lambda r, g, b: packet(0x33, 0x05, 0x0D, r, g, b),
    "C (0x15)": lambda r, g, b: packet(0x33, 0x05, 0x15, 0x01, r, g, b, 0, 0, 0, 0, 0, 0xFF, 0xFF),
}


async def test(dev):
    print(f"\n=== {dev.name}  [{dev.address}]")
    try:
        async with BleakClient(dev, timeout=15) as c:
            print("  connected")
            await c.write_gatt_char(CHAR, POWER(False)); print("  1. OFF"); await asyncio.sleep(2)
            await c.write_gatt_char(CHAR, POWER(True));  print("  2. ON");  await asyncio.sleep(2)
            await c.write_gatt_char(CHAR, BRIGHT(100))
            for name, fn in COLOR_VARIANTS.items():
                await c.write_gatt_char(CHAR, fn(255, 0, 0)); print(f"  3. colour {name}: RED?"); await asyncio.sleep(2)
                await c.write_gatt_char(CHAR, fn(0, 0, 255)); print(f"     colour {name}: BLUE?"); await asyncio.sleep(2)
            print("  done")
    except Exception as e:
        print(f"  FAILED: {e!r}")


async def main():
    print("Scanning 10 s for Govee bulbs...")
    found = await BleakScanner.discover(timeout=10)
    bulbs = [d for d in found if d.name and any(k in d.name for k in ("H600C", "H6008", "Govee", "ihoment"))]
    if not bulbs:
        print("No Govee bulbs found. Is Bluetooth on? Close the Govee app on your phone (it can hold the connection).")
        return
    for d in bulbs:
        print(" found:", d.name, d.address)
    for d in bulbs:
        await test(d)
    print("\nTell Claude which steps worked for H600C and for H6008.")


asyncio.run(main())
