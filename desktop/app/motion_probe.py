"""WALKING TEST for motion light: writes down for a few minutes what the WiZ lamps notice while somebody walks around.

Before: SpaceSense on in the WiZ app for the rooms to test (with an action for "motion" and for "no motion": without
actions the lamps say nothing). STROBOCOP closed. Afterwards SpaceSense off again.
Every line of DATA/motion_test.csv: seconds, lamp, where it came from (src), on/off, Wi-Fi strength. "YOU" = the room typed in.
"""
import csv
import json
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drivers.wiz import PORT, lan_broadcasts, lan_socket, norm_mac  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "DATA"
PUSH = 38900                          # the lamps send their news here once we have registered


def row(data, names, t):
    """One line for the file from what a lamp sent, or None."""
    try:
        msg = json.loads(data)
        p = msg.get("params") or msg.get("result") or {}
        lamp = names.get(norm_mac(p.get("mac")))
    except (ValueError, AttributeError):
        return None
    if not lamp or msg.get("method") not in ("syncPilot", "getPilot"):
        return None
    return [round(t, 2), lamp, p.get("src", "") if msg["method"] == "syncPilot" else "", int(bool(p.get("state"))), p.get("rssi", "")]


def main():
    fx = json.loads((DATA / "fixtures.json").read_text(encoding="utf-8"))["fixtures"]
    names = {norm_mac(f["mac"]): f.get("name", f["id"]) for f in fx if f.get("mac")}
    rooms = sorted({f.get("room") or "music" for f in fx})
    if not names:
        print("No WiZ lamps are set up.")
        return
    ear = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ear.bind(("0.0.0.0", PUSH))
    ear.settimeout(0.2)
    ask = lan_socket()
    ask.settimeout(0)
    me, t0, lines, stop = ask.getsockname()[0], time.monotonic(), [], threading.Event()
    hello = json.dumps({"method": "registration", "params": {"phoneIp": me, "register": True, "phoneMac": "aabbccddeeff"}}).encode()
    poll = json.dumps({"method": "getPilot", "params": {}}).encode()

    def listen():
        n = 0
        while not stop.is_set():
            for so in (ear, ask):
                try:
                    while True:
                        r = row(so.recvfrom(4096)[0], names, time.monotonic() - t0)
                        if r:
                            lines.append(r)
                except OSError:
                    pass
            if time.monotonic() - t0 > n:                      # Wi-Fi strength once a second, registration every 15 s
                for bc in lan_broadcasts():
                    try:
                        if n % 15 == 0:
                            ask.sendto(hello, (bc, PORT))
                        ask.sendto(poll, (bc, PORT))
                    except OSError:
                        pass
                n += 1
    threading.Thread(target=listen, daemon=True).start()
    print("Recording. Walk from room to room, sit still for a few minutes in between.")
    print("Each time you ENTER a room, type its first letter and press Enter:", ", ".join(rooms) + ".  q = finished")
    while True:
        a = input("> ").strip().lower()
        if a == "q":
            break
        r = next((r for r in rooms if a and r.startswith(a)), None)
        if r:
            lines.append([round(time.monotonic() - t0, 2), "YOU", r, "", ""])
            print("  ", r, "· news from the lamps so far:", sum(x[2] in ("wfsens", "intl") for x in lines))
    stop.set()
    time.sleep(0.4)
    with open(DATA / "motion_test.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["t", "lamp", "src", "on", "rssi"]] + sorted(lines, key=lambda x: x[0]))
    print(f"\nSaved {len(lines)} lines in {DATA / 'motion_test.csv'}. It holds lamp names and times, nothing else.")


if __name__ == "__main__":
    main()
