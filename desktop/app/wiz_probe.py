"""
STROBOCOP: finds Philips Smart LED / WiZ bulbs in your home Wi-Fi, lets each one blink, asks its name,
and adds it to DATA/fixtures.json. Your other lamps stay as they are.
If you give a WiZ bulb the name of a Govee lamp you already have (e.g. "window left"), the WiZ bulb
takes over that lamp's place in the shows (groups, KEEP ON, LEVEL stay), and the Govee one is dropped.

Each lamp gets a room (music = the room the shows are designed for; corridor, kitchen, ...). Shows can copy
themselves into other rooms (PLAY > ROOMS), lamp by lamp by place: name kitchen lamps "kitchen window left" etc.

Needs in the WiZ app: Settings > Security > "Allow local communication" ON.
"""
import json
import re
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drivers.wiz import PORT, lan_broadcasts, lan_socket, norm_mac   # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "DATA"


def ask_all(sock, msg, secs=3.0):
    found = {}
    data = json.dumps(msg).encode()
    end = time.time() + secs
    for _ in range(3):
        for bc in lan_broadcasts():
            try:
                sock.sendto(data, (bc, PORT))
            except OSError:
                pass
        t = time.time() + 0.6
        while time.time() < min(t, end):
            try:
                raw, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            try:
                res = json.loads(raw).get("result") or {}
            except ValueError:
                continue
            if res.get("mac"):
                found[norm_mac(res["mac"])] = (addr[0], res)
    return found


def one(sock, ip, msg):
    sock.sendto(json.dumps(msg).encode(), (ip, PORT))
    try:
        raw, _ = sock.recvfrom(4096)
        return json.loads(raw)
    except (socket.timeout, ValueError):
        return {}


def blink(ip, stop):
    """Red/blue every half second until stop is set (own socket: the main one waits for answers)."""
    so = lan_socket()
    cols = ((255, 0, 0), (0, 0, 255))
    i = 0
    while not stop.is_set():
        c = cols[i % 2]
        try:
            so.sendto(json.dumps({"method": "setPilot", "params": {"state": True, "r": c[0], "g": c[1], "b": c[2], "dimming": 100}}).encode(), (ip, PORT))
        except OSError:
            pass
        i += 1
        stop.wait(0.5)
    so.close()


def main():
    sock = lan_socket()
    sock.settimeout(0.3)
    print("PC address in the home network:", sock.getsockname()[0])
    print("Looking for WiZ bulbs in your Wi-Fi ...")
    found = ask_all(sock, {"method": "getPilot", "params": {}})
    if not found:
        print("\nNo WiZ bulb answered. Check: bulbs on and in the WiZ app on your HOME Wi-Fi (not guest),")
        print("WiZ app > Settings > Security > 'Allow local communication' ON, and Proton VPN 'Allow LAN connections'.")
        return
    fpath = DATA / "fixtures.json"
    cfg = json.loads(fpath.read_text(encoding="utf-8")) if fpath.exists() else {"driver": "live", "fixtures": [], "groups": {}}
    known = {norm_mac(f.get("mac")): f for f in cfg["fixtures"] if f.get("mac")}
    for mac, (ip, res) in sorted(found.items(), key=lambda x: x[1][0]):
        f = known.get(mac)
        if f:
            print(f"  {ip}  {mac}  already set up as '{f.get('name')}' (kept)")
            continue
        sysc = one(sock, ip, {"method": "getSystemConfig", "params": {}}).get("result") or {}
        module = sysc.get("moduleName", "?")
        r = one(sock, ip, {"method": "setPilot", "params": {"state": True, "r": 255, "g": 0, "b": 0, "dimming": 100}})
        if not r:
            print("  !! The bulb did not answer the colour command at all.")
        elif r.get("error") or not (r.get("result") or {}).get("success", True):
            print("  !! The bulb refused the colour command:", json.dumps(r)[:200])
            print("     WiZ app > Settings > Security (or Privacy) > 'Allow local communication' must be ON.")
        else:
            print("  bulb accepted the colour command:", json.dumps(r)[:120])
        if not sysc:
            print("  !! This bulb answers the search but NOT a direct message from this PC. Usually the VPN:")
            print("     Proton > Settings > 'Allow LAN connections' ON (or pause the VPN for the setup), then run this again.")
        print(f"\n  NEW bulb {ip}  {mac}  ({module})  -> blinking red/blue until you type its name ...")
        stop = threading.Event()
        threading.Thread(target=blink, args=(ip, stop), daemon=True).start()
        names = ", ".join(f"'{x.get('name')}'" for x in cfg["fixtures"])
        print(f"  Your lamps now: {names or 'none'}")
        try:
            name = input("  Find the blinking lamp, then name it (same name as a Govee lamp = replace it; Enter = skip): ").strip()
        finally:
            stop.set()
            time.sleep(0.5)
            one(sock, ip, {"method": "setPilot", "params": {"state": True, "temp": 2700, "dimming": 60}})
        if not name:
            continue
        n = name.lower()
        guess = "kitchen" if any(w in n for w in ("kitchen", "küche", "kueche")) else \
            "corridor" if any(w in n for w in ("corridor", "hall", "flur")) else "music"
        rooms = sorted({x.get("room") or "music" for x in cfg["fixtures"]} | {"music", "corridor", "kitchen", "bedroom"})
        room = input(f"  Room ({' / '.join(rooms)}; Enter = {guess}): ").strip().lower() or guess
        if any(x.get("name", "").lower() == name.lower() and (x.get("room") or "music") == room and x.get("mac") for x in cfg["fixtures"]):
            print(f"  A lamp in {room} is already called '{name}'. Not added: run this again and give it another name.")
            continue
        old = next((x for x in cfg["fixtures"] if x.get("name", "").lower() == name.lower() and not x.get("mac")), None)
        new = {"driver": "wiz", "model": "WIZ", "mac": mac, "ip": ip, "module": module, "room": room}
        if old:
            for k in ("address", "color_cmd", "bri_scale", "delay_ms", "max_hz", "colour_hz", "gain"):
                old.pop(k, None)
            old.update(new)
            print(f"  '{old['name']}' is now this WiZ bulb (the Govee bulb is no longer used).")
        else:
            taken = {x["id"] for x in cfg["fixtures"]}
            fid = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "wiz"
            while fid in taken:
                fid += "_2"
            cfg["fixtures"].append({"id": fid, "name": name, **new})
            for g in cfg.setdefault("groups", {}).values():
                if g.get("name") in ("ALL", "WIZ"):
                    g.setdefault("fixtures", []).append(fid)
            print(f"  Added '{name}'.")
        if cfg.get("driver", "sim") == "sim":
            cfg["driver"] = "live"
        DATA.mkdir(exist_ok=True)
        fpath.write_text(json.dumps(cfg, indent=2), encoding="utf-8")   # saved after every lamp: closing early keeps them
    if cfg.get("driver", "sim") == "sim":
        cfg["driver"] = "live"
    DATA.mkdir(exist_ok=True)
    fpath.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    print(f"\nSaved {fpath}.")
    print("Quit STROBOCOP (tray icon > Quit) and start it again: it then drives the WiZ bulbs.")


if __name__ == "__main__":
    try:
        main()
    finally:
        if sys.stdin and sys.stdin.isatty():
            input("\nPress Enter to close.")
