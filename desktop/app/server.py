"""
STROBOCOP - local server.

Runs on this PC, talks to the bulbs and serves the control page to the PC browser and to your phone
on the home Wi-Fi. Other devices on the network need the pairing key (in the phone link) to control it.
"""
import asyncio
import json
import os
import secrets
import shutil
import socket
import sys
import time
import webbrowser
from pathlib import Path

from aiohttp import WSMsgType, web

APP = Path(__file__).resolve().parent
BASE = APP.parent
DATA = BASE / "DATA"
DATA.mkdir(parents=True, exist_ok=True)
PORT = 8808
VERSION = (APP / "VERSION").read_text().strip() if (APP / "VERSION").exists() else "dev"
FPS = 40

if sys.stdout is None or not sys.stdout.isatty():
    _log = open(DATA / "log.txt", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log

sys.path.insert(0, str(APP))
import engine as E  # noqa: E402
from audio import AudioInput, BeatDetector  # noqa: E402
from drivers import make_driver  # noqa: E402


def load_config():
    f = DATA / "fixtures.json"
    if not f.exists():
        shutil.copy(APP / "fixtures.example.json", f)
    return json.loads(f.read_text(encoding="utf-8"))


def load_state():
    f = DATA / "state.json"
    if f.exists():
        try:
            st = json.loads(f.read_text(encoding="utf-8"))
            base = E.default_state()
            base.update(st)
            for k in ("direct", "sleep"):
                base.setdefault(k, E.default_state()[k])
            for k, v in E.default_state()["sleep"].items():
                base["sleep"].setdefault(k, v)
            if [[x["colour"], x["intensity"]] for x in base["sleep"]["stops"]] == E.OLD_STOPS:
                base["sleep"]["stops"] = [dict(x) for x in E.SUNDOWN_STOPS]   # untouched old colours -> new ones
            base["direct"].setdefault("motion", E.default_state()["direct"]["motion"])
            for k, v in E.default_state()["direct"]["motion"].items():
                base["direct"]["motion"].setdefault(k, v)
            return base
        except Exception:
            pass
    return E.default_state()


def pairing_key():
    f = DATA / "key.txt"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(8))
    return f.read_text().strip()


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.0.1", 9))      # no packet is sent; this only picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


CFG = load_config()
ENGINE = E.Engine(CFG["fixtures"], CFG["groups"], load_state())
DRIVER = make_driver(CFG)
DET = BeatDetector(lambda bpm: ENGINE.on_beat(bpm))
AUDIO = AudioInput(DET)
KEY = pairing_key()
CLIENTS = set()
_dirty = {"t": 0.0}


def allowed(request):
    host = request.remote or ""
    if host in ("127.0.0.1", "::1"):
        return True
    return request.query.get("k") == KEY or request.cookies.get("sc_key") == KEY


def set_path(obj, path, value):
    for p in path[:-1]:
        obj = obj[p]
    obj[path[-1]] = value


async def index(request):
    if not allowed(request):
        return web.Response(status=403, text="Open the phone link shown in STROBOCOP on your PC.")
    resp = web.FileResponse(APP / "static" / "index.html")
    if request.query.get("k") == KEY:
        resp.set_cookie("sc_key", KEY, max_age=3600 * 24 * 365, samesite="Strict")
    return resp


async def quit_handler(request):
    if (request.remote or "") not in ("127.0.0.1", "::1"):
        raise web.HTTPForbidden()
    asyncio.get_running_loop().call_later(0.3, lambda: os._exit(0))
    return web.Response(text="bye")


def _port_busy():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        return s.connect_ex(("127.0.0.1", PORT)) == 0
    finally:
        s.close()


def stop_old_instance():
    """A second start replaces the running one (e.g. after setting up the lamps)."""
    import subprocess
    import urllib.request
    if not _port_busy():
        return
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/quit", timeout=2).read()
        time.sleep(1.5)
    except Exception:
        pass
    if not _port_busy() or os.name != "nt":
        return
    # an older STROBOCOP without /api/quit: end the Python process that holds our port, nothing else
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=10).stdout
        pids = {ln.split()[-1] for ln in out.splitlines() if f":{PORT} " in ln and "LISTENING" in ln}
        for pid in pids:
            info = subprocess.run(["tasklist", "/fi", f"PID eq {pid}", "/fo", "csv", "/nh"],
                                  capture_output=True, text=True, timeout=10).stdout.lower()
            if "python" in info:
                subprocess.run(["taskkill", "/pid", pid, "/f"], capture_output=True, timeout=10)
                print(f"stopped old STROBOCOP (pid {pid})")
        time.sleep(1.5)
    except Exception as ex:
        print("could not stop the old copy:", ex)


async def ws_handler(request):
    if not allowed(request):
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    CLIENTS.add(ws)
    await ws.send_json({"type": "hello", "version": VERSION, "state": ENGINE.state, "config": CFG,
                        "phone_url": f"http://{lan_ip()}:{PORT}/?k={KEY}", "lists": {
                            "fx": E.FX, "motions": E.MOTIONS, "beat_divs": E.BEAT_DIVS, "beat_labels": E.BEAT_LABELS, "triggers": E.TRIGGERS, "sync": E.SYNC, "ease": E.EASE, "colours": E.COLOURS}})
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            m = json.loads(msg.data)
            op = m.get("op")
            if op == "set":
                set_path(ENGINE.state, m["path"], m["value"])
                if m["path"][0] not in ("sleep",):
                    ENGINE.state["sleep"]["asleep"] = False    # touching the lights after bedtime wakes them
                _dirty["t"] = time.monotonic()
                await broadcast({"type": "state", "state": ENGINE.state}, skip=ws)
            elif op == "hit":
                ENGINE.hit(m["name"])
            elif op == "bed_now":
                ENGINE.state["blackout"] = False
                ENGINE.bed_now(m.get("minutes"))
            elif op == "tap":
                ENGINE.on_beat(downbeat=True)
            elif op == "cancel_fade":
                ENGINE.cancel_fade()
            elif op == "source":
                AUDIO.set_source(m["value"])
            elif op == "phone_bass":
                DET.feed_bass(float(m["value"]))
    finally:
        CLIENTS.discard(ws)
    return ws


async def broadcast(obj, skip=None):
    for c in list(CLIENTS):
        if c is not skip and not c.closed:
            try:
                await c.send_json(obj)
            except Exception:
                CLIENTS.discard(c)


def _hm(h):
    h %= 24
    return "%02d:%02d" % (int(h), int(round(h % 1 * 60)) % 60)


def sleep_info():
    sl = ENGINE.state["sleep"]
    t = E.sundown_times(sl)
    phase, w, u = E.sundown_phase(sl)
    f = ENGINE.fade
    return {"u": u, "phase": phase, "weight": round(w, 3), "auto": bool(sl.get("auto")),
            "start": _hm(t["start"]), "sunset": _hm(t["sunset"]), "dark": _hm(t["dark"]), "bedtime": sl["bedtime"],
            "fade_left": max(0, int(f[1] - (time.monotonic() - f[0]))) if f else 0,
            "asleep": bool(ENGINE.state["sleep"].get("asleep"))}


async def show_loop(app):
    n = 0
    while True:
        frame = ENGINE.frame()
        st = ENGINE.state
        await DRIVER.send(frame, fast=bool(st.get("snappy")) or st["mode"] == "rave" or ENGINE.testing())
        n += 1
        if n % 2 == 0 and CLIENTS:      # UI gets 20 updates a second
            await broadcast({"type": "frame",
                             "rgb": {k: "#%02x%02x%02x" % tuple(int(round(c)) for c in v) for k, v in frame.items()},
                             "step": ENGINE.step, "bpm": ENGINE.state["rave"]["bpm"], "level": DET.level,
                             "source": AUDIO.source, "audio_error": AUDIO.error, "status": DRIVER.status,
                             "blackout": ENGINE.state["blackout"], "sleep": sleep_info()})
        if _dirty["t"] and time.monotonic() - _dirty["t"] > 1:
            (DATA / "state.json").write_text(json.dumps(ENGINE.state, indent=1), encoding="utf-8")
            _dirty["t"] = 0
        await asyncio.sleep(1 / FPS)


async def on_start(app):
    await DRIVER.start()
    app["loop"] = asyncio.create_task(show_loop(app))


async def on_stop(app):
    app["loop"].cancel()
    AUDIO.stop()
    await DRIVER.stop()


def main():
    stop_old_instance()
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/api/quit", quit_handler)
    app.on_startup.append(on_start)
    app.on_cleanup.append(on_stop)
    if "--no-browser" not in sys.argv:
        webbrowser.open(f"http://127.0.0.1:{PORT}/")
    print(f"STROBOCOP {VERSION} on port {PORT}, driver={DRIVER.name}")
    web.run_app(app, host="0.0.0.0", port=PORT, print=None)


if __name__ == "__main__":
    main()
