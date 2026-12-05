"""
STROBOCOP bulb setup: finds your Govee bulbs over Bluetooth (sensors are skipped), tests each one,
asks you what you saw, and writes DATA/fixtures.json so STROBOCOP drives the real lamps.

Run from the folder with Strobocop.bat:
    app\\.venv\\Scripts\\python.exe app\\ble_probe.py
Close the Govee app on your phone first (it can hold the connection).
"""
import asyncio
import json
import re
import sys
from pathlib import Path

from bleak import BleakClient, BleakScanner

CHAR = "00010203-0405-0607-0809-0a0b0c0d2b11"
DATA = Path(__file__).resolve().parent.parent / "DATA"
BULB = re.compile(r"(H60[0-9A-F]{2}|H61[0-9A-F]{2}|H70[0-9A-F]{2})", re.I)   # lights; sensors are H5xxx


def packet(*data):
    b = bytearray(data) + bytearray(19 - len(data))
    x = 0
    for v in b:
        x ^= v
    return bytes(b + bytearray([x]))


POWER = lambda on: packet(0x33, 0x01, 0x01 if on else 0x00)
BRIGHT = packet(0x33, 0x04, 0xFF)
# One distinct colour per command variant: the colour you see tells which variant the bulb understands.
VARIANTS = [
    ("A", "RED", lambda r, g, b: packet(0x33, 0x05, 0x02, r, g, b), (255, 0, 0)),
    ("B", "GREEN", lambda r, g, b: packet(0x33, 0x05, 0x0D, r, g, b), (0, 255, 0)),
    ("C", "BLUE", lambda r, g, b: packet(0x33, 0x05, 0x15, 0x01, r, g, b, 0, 0, 0, 0, 0, 0xFF, 0xFF), (0, 0, 255)),
]
WARM = {"A": (255, 140, 40), "B": (255, 140, 40), "C": (255, 140, 40)}


async def blink(c, times=3):
    for _ in range(times):
        await c.write_gatt_char(CHAR, POWER(False)); await asyncio.sleep(0.5)
        await c.write_gatt_char(CHAR, POWER(True)); await asyncio.sleep(0.5)


async def test(dev, model):
    print(f"\n=== {model}  [{dev.address}]")
    async with BleakClient(dev, timeout=20) as c:
        print("  This lamp now BLINKS 3 times, so you know which one it is.")
        await c.write_gatt_char(CHAR, POWER(True))
        await c.write_gatt_char(CHAR, BRIGHT)
        await blink(c)
        print("  Now watching colours: it may turn RED, then GREEN, then BLUE (3 s each).")
        for letter, name, fn, rgb in VARIANTS:
            # switch off and on between tries, so a colour that does not change is easy to spot
            await c.write_gatt_char(CHAR, POWER(False)); await asyncio.sleep(0.8)
            await c.write_gatt_char(CHAR, POWER(True))
            await c.write_gatt_char(CHAR, fn(*rgb))
            print(f"    try {letter}: {name}")
            await asyncio.sleep(3)
    seen = input("  Which colours did you see? (e.g. red green, or none): ").lower()
    works = [l for l, n, _, _ in VARIANTS if n.lower() in seen]
    name = input("  Name for this lamp (e.g. Fensterbrett): ").strip() or model
    return {"name": name, "model": model, "address": dev.address, "color_cmd": works[0] if works else "", "works": works}


async def main():
    print("Scanning 10 s for Govee bulbs (sensors are ignored)...")
    found = await BleakScanner.discover(timeout=10)
    bulbs = []
    for d in found:
        m = BULB.search(d.name or "")
        if m and ("govee" in d.name.lower() or "ihoment" in d.name.lower() or d.name.upper().startswith("GV")):
            bulbs.append((d, m.group(1).upper()))
    if not bulbs:
        print("No Govee bulbs found. Is Bluetooth on, are the lamps powered, and is the Govee app closed?")
        return
    for d, m in bulbs:
        print(" found:", m, d.address)
    results = []
    for d, m in bulbs:
        try:
            results.append(await test(d, m))
        except Exception as e:
            print(f"  FAILED: {e!r}  (skipped)")
    ok = [r for r in results if r["color_cmd"]]
    print("\nResult:")
    for r in results:
        print(f"  {r['name']:<16} {r['model']}  {r['address']}  works: {', '.join(r['works']) or 'nothing'}")
    if not ok:
        print("\nNo lamp changed colour. Send this window to Claude; fixtures.json was not changed.")
        return
    DATA.mkdir(exist_ok=True)
    fixtures = []
    for i, r in enumerate(ok):
        fid = re.sub(r"[^a-z0-9]+", "_", r["name"].lower()).strip("_") or f"lamp{i + 1}"
        fixtures.append({"id": fid, "name": r["name"], "model": r["model"], "address": r["address"], "color_cmd": r["color_cmd"]})
    by_model = {}
    for f in fixtures:
        by_model.setdefault(f["model"], []).append(f["id"])
    groups, letters = {}, "AB"
    for (model, ids), letter in zip(sorted(by_model.items()), letters):
        groups[letter] = {"name": model, "fixtures": ids}
    groups["C"] = {"name": "ALL", "fixtures": [f["id"] for f in fixtures]}
    cfg = {"driver": "govee_ble", "fixtures": fixtures, "groups": groups}
    (DATA / "fixtures.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    print(f"\nSaved {len(fixtures)} lamp(s) to {DATA / 'fixtures.json'}.")
    print("Start Strobocop.bat again: it now drives the real lamps. Send this window to Claude too.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    finally:
        if sys.stdin.isatty():
            input("\nPress Enter to close.")
