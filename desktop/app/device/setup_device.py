"""Puts the stand-alone SUNDOWN and VACATION player on an ESP32 over USB. Start it with SetupDevice.bat.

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
from device import export, update  # noqa: E402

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


def refuse_sensor_board(port):
    """The sensor board is the same model and would be erased. Its program says what it is, also while it can't answer."""
    print("Looking at what is on the device now ...")
    tmp = Path(tempfile.mkdtemp())
    try:
        tool("esptool", "--port", port, "--baud", "460800", "--after", "no_reset", "read_flash", "0x10000", "0x100000", tmp / "now.bin")
        if b"flowerphile-bridge" in (tmp / "now.bin").read_bytes():
            stop("This is the sensor board, not the one for the lamps. It was not changed. "
                 "Press its RESET button once, then connect the other one.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def find_port(wait=0):
    from serial.tools import list_ports
    while True:
        ports = [p for p in list_ports.comports() if p.vid in USB]
        if ports or wait <= 0:
            break
        time.sleep(1)
        wait -= 1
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
    print("\nWi-Fi gives the device the right time and the page for your phone" + (", and reaches your WiZ lamps." if needed else "."),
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
    if model == "atoms3-lite":                                  # its USB is in the chip itself: no automatic way in and out
        input("\nHold the small RESET button on the side for about 2 seconds, until a green light shows inside. Let go, press Enter: ")
    port = find_port(15)
    chip = chip_of(tool("esptool", "--port", port, "--after", "no_reset", "chip_id"))
    if not chip:
        stop("This is not an ESP32 with Bluetooth that this program knows. The device was not changed.")
    refuse_sensor_board(port)
    away = choose("What should it do from now on? You can change it later on the phone page.",
                  ["SUNDOWN every evening", "VACATION: lights as if somebody is home"]) == 1
    if not yes(f"Found {chip} on {port}. Everything on the device will be ERASED and replaced. Go on?"):
        stop("Nothing was changed.")
    print("\nWorking out a year of evenings ...")
    today = datetime.date.today()
    parts = update.files(fixtures, state)                       # before anything is erased: a problem here must cost nothing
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
        tool("esptool", "--port", port, "--baud", "460800", "write_flash", "--erase-all", offset, tmp / "fw.bin")
        time.sleep(4)
        if chip != "ESP32":
            input("\nPress the RESET button once, briefly. Then press Enter: ")
            time.sleep(4)
            port = find_port(30)                                # it can come back under another number
        now = time.time()
        for f, data in parts.items():
            (tmp / f).write_bytes(data)
        old = load("device.json")                               # same link again: saved icons keep working
        conf = export.conf(fixtures, model, wifi, now, old.get("key"), old.get("secret"))
        (DATA / "device.json").write_text(json.dumps({k: conf[k] for k in ("key", "secret")}))
        (tmp / "fp.txt").write_text(update.fingerprint(fixtures, state))
        (tmp / "conf.json").write_text(json.dumps(conf))
        (tmp / "away.flag").write_text("1")
        quit_strobocop()
        mp = ("mpremote", "connect", port)
        print("Copying the evenings and settings ...")
        tool(*mp, "mip", "install", "aioble")
        for f in [tmp / f for f in (*parts, "conf.json", "fp.txt", *(["away.flag"] if away else []))]:
            tool(*mp, "fs", "cp", f, ":" + f.name, timeout=900)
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
    print(f"\nREADY until {today + datetime.timedelta(days=update.DAYS - 1)}. From now on STROBOCOP keeps it up to date over Wi-Fi: "
          "new versions, lamps and SUNDOWN changes. You don't need this setup again." if good
          else "\nIt is installed, but do NOT rely on it: use the lamp makers' own apps for now.")
    print("Plug the device into a USB charger in the middle of the flat, close to the Bluetooth lamps.\n"
          "It steps back while STROBOCOP runs on this PC. Keep the Govee app closed: a lamp only listens to one at a time.")
    if wifi:
        import segno
        link = f"http://strobocop.local/?k={conf['key']}"
        print("\nLight control for phones in your Wi-Fi, also with the PC off. Scan it, then add it to the home screen:\n")
        segno.make(link, error="m").terminal(compact=True)
        print("\n" + link)


if __name__ == "__main__":
    main()
