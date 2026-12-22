"""Puts the stand-alone VACATION player on an ESP32 over USB. Start it with SetupDevice.bat.

Steps: read the lamps, find the device, write MicroPython (from micropython.org), work out the evenings, copy everything,
play a 90 s preview on the real lamps. Private data (addresses, Wi-Fi) goes from this PC to the device and nowhere else.
"""
import datetime
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
DATA = APP.parent / "DATA"
sys.path[:0] = [str(APP), str(HERE)]
import export  # noqa: E402

USB = {0x303A: "Espressif / M5Stack", 0x10C4: "USB serial (CP210x)", 0x1A86: "USB serial (CH34x)", 0x0403: "USB serial (FTDI)"}
FIRMWARE = "https://micropython.org/resources/firmware/{}-20241129-v1.24.1.bin"
CHIPS = {"ESP32-S3": ("ESP32_GENERIC_S3", "0x0"), "ESP32-C3": ("ESP32_GENERIC_C3", "0x0"),
         "ESP32-C6": ("ESP32_GENERIC_C6", "0x0"), "ESP32": ("ESP32_GENERIC", "0x1000")}


def stop(text):
    print("\nSTOPPED:", text)
    sys.exit(1)


def yes(text):
    return input(f"\n{text} Type y and press Enter: ").strip().lower() in ("y", "yes", "j", "ja")


def choose(title, items):
    if len(items) == 1:
        return 0
    print("\n" + title)
    for i, x in enumerate(items, 1):
        print(f"  {i}  {x}")
    while True:
        a = input("Number: ").strip()
        if a.isdigit() and 1 <= int(a) <= len(items):
            return int(a) - 1


def tool(*args, check=True, show=False, timeout=300):
    r = subprocess.run([sys.executable, "-m", *map(str, args)], text=True, timeout=timeout, encoding="utf-8", errors="replace",
                       stdout=None if show else subprocess.PIPE, stderr=None if show else subprocess.STDOUT)
    if check and r.returncode:
        stop(f"{args[0]} did not work.\n{(r.stdout or '')[-800:]}")
    return r.stdout or ""


def chip_of(text):
    """The chip family from esptool's answer: "Chip is ESP32-S3 (QFN56)...", "ESP32-PICO-V3-02", "ESP32-D0WDQ6"."""
    m = re.search(r"Chip is (ESP32(?:-[SCHP]\d+)?)", text)
    if not m or m.group(1) not in CHIPS:
        return None
    return m.group(1)


def find_port():
    from serial.tools import list_ports
    ports = [p for p in list_ports.comports() if p.vid in USB]
    if not ports:
        stop("No device found. Plug it in with a USB cable that also carries data (some only charge), then start this again.")
    return ports[choose("Which one is the device?", [f"{p.device}  {USB[p.vid]}" for p in ports])].device


def wifi_profiles(folder):
    """{name: key} of the networks this PC knows, read from Windows' own export (the same in every language)."""
    if sys.platform != "win32":
        return {}
    subprocess.run(["netsh", "wlan", "export", "profile", "key=clear", f"folder={folder}"], capture_output=True)
    return read_profiles(folder)


def read_profiles(folder):
    out = {}
    for f in Path(folder).glob("*.xml"):
        try:
            tags = {e.tag.split("}")[-1]: e.text for e in ET.parse(f).iter() if e.text and e.text.strip()}
        except ET.ParseError:
            continue
        if tags.get("name") and tags.get("keyMaterial") and tags.get("protected") == "false":
            out[tags["name"]] = tags["keyMaterial"]
    return out


def ask_wifi(tmp, needed):
    print("\nWi-Fi gives the device the right time" + (" and reaches your WiZ lamps." if needed else "."),
          "It must be a 2.4 GHz network.\nThe password is stored on the device, readable for anyone who takes it.")
    known = wifi_profiles(tmp)
    names = sorted(known)
    k = choose("Which Wi-Fi?", names + ["another one, I type it", "no Wi-Fi"])
    if k < len(names):
        return {"ssid": names[k], "key": known[names[k]]}
    if k == len(names):
        return {"ssid": input("Wi-Fi name: ").strip(), "key": input("Password: ").strip()}
    return None


def quit_strobocop():
    """The lamps take one Bluetooth connection at a time, so STROBOCOP has to let go of them."""
    try:
        port = int((DATA / "port.txt").read_text())
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/quit", timeout=3).read()
        print("STROBOCOP was closed, so the device can reach the lamps.")
        time.sleep(3)
    except (OSError, ValueError):
        pass


def load(name):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def main():
    fixtures, state = load("fixtures.json").get("fixtures", []), load("state.json")
    lamps, left_out = export.lamps(fixtures)
    if not lamps:
        stop("No real lamps are set up in STROBOCOP on this PC.")
    print("Lamps:", ", ".join(l["name"] for l in lamps))
    if left_out:
        print("NOT possible (no address known):", ", ".join(left_out))
    keys = list(export.MODELS)
    model = keys[choose("Which device is it?", [export.MODELS[k]["name"] for k in keys])]
    port = find_port()
    chip = chip_of(tool("esptool", "--port", port, "chip_id"))
    if not chip:
        stop("This is not an ESP32 with Bluetooth that this program knows. The device was not changed.")
    n = input("\nFor how many evenings, starting today? (Enter = 14): ").strip()
    days = max(1, min(60, int(n))) if n.isdigit() else 14
    if not yes(f"Found {chip} on {port}. Everything on the device will be ERASED and replaced. Go on?"):
        stop("Nothing was changed.")
    tmp = Path(tempfile.mkdtemp())
    try:
        wifi = ask_wifi(tmp, any(l["kind"] == "wiz" for l in lamps))
        name, offset = CHIPS[chip]
        print("\nDownloading MicroPython from micropython.org ...")
        try:
            urllib.request.urlretrieve(FIRMWARE.format(name), tmp / "fw.bin")
        except OSError as ex:
            stop(f"Download failed ({ex}). The device was not changed.")
        print("Writing it to the device (about a minute) ...")
        tool("esptool", "--port", port, "erase_flash")
        tool("esptool", "--port", port, "--baud", "460800", "write_flash", offset, tmp / "fw.bin")
        time.sleep(4)
        now = time.time()
        plan = export.plan_lines(fixtures, state, datetime.date.today(), days)
        (tmp / "plan.txt").write_text("\n".join(plan) + "\n", newline="\n")
        (tmp / "conf.json").write_text(json.dumps(export.conf(fixtures, model, wifi, now)))
        quit_strobocop()
        mp = ("mpremote", "connect", port)
        print("Copying the evenings and settings ...")
        tool(*mp, "mip", "install", "aioble")
        for f in (HERE / "player.py", HERE / "hardware.py", tmp / "plan.txt", tmp / "conf.json"):
            tool(*mp, "fs", "cp", f, ":" + f.name)
        tool(*mp, "exec", f"import machine,time; g=time.gmtime({int(time.time())}-(946684800 if time.gmtime(0)[0]==2000 else 0)); "
                          "machine.RTC().datetime((g[0],g[1],g[2],g[6],g[3],g[4],g[5],0)); "
                          f"open('time.txt','w').write('{int(time.time())}')")
        print("\nPREVIEW on the real lamps. Watch them.")
        tool(*mp, "exec", "import player; player.preview()", show=True, timeout=900)
        good = yes("Did the lamps do that?")
        # main.py goes on last: only now does the device start by itself
        tool(*mp, "fs", "cp", HERE / "main.py", ":main.py")
        tool(*mp, "reset")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)              # holds the Wi-Fi password
    print(f"\nREADY: {days} evenings, the last one starts {datetime.date.today() + datetime.timedelta(days=days - 1)}." if good
          else "\nIt is installed, but do NOT rely on it: use the lamp makers' own apps for now.")
    print("Plug the device into a USB charger in the middle of the flat, close to the Bluetooth lamps.\n"
          "Keep STROBOCOP and the Govee app closed while the device runs: a lamp only listens to one at a time.")


if __name__ == "__main__":
    main()
