"""
STROBOCOP - local server.

Runs on this PC, talks to the bulbs and serves the control page to the PC browser and to your phone
on the home Wi-Fi. Other devices on the network need the pairing key (in the phone link) to control it.
"""
import asyncio
import hashlib
import json
import math
import os
import secrets
import shutil
import collections
import copy
import socket
import subprocess
import urllib.parse
import urllib.request
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

from aiohttp import WSMsgType, web

APP = Path(__file__).resolve().parent
BASE = APP.parent
DATA = BASE / "DATA"
DATA.mkdir(parents=True, exist_ok=True)
PORT = 8848   # chosen at start (choose_port): never a port another app holds (SO808 = 8808, Crate Boy...)
VERSION = (APP / "VERSION").read_text().strip() if (APP / "VERSION").exists() else "dev"
FPS = 40


def supervise():
    """Keep STROBOCOP running unattended: the app runs as a child process, and if that crashes it is
    started again (after 5 s, up to 5 min if it keeps crashing). A normal quit ends both."""
    wait, args = 5, sys.argv[1:]
    while True:
        t = time.time()
        code = subprocess.call([sys.executable, str(Path(__file__).resolve()), "--child"] + args)
        if code == 0:
            return
        if time.time() - t > 600:
            wait = 5
        with open(DATA / "log.txt", "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} STROBOCOP stopped (code {code}), starting again in {wait} s\n")
        time.sleep(wait)
        wait = min(300, wait * 2)
        if "--background" not in args:
            args = args + ["--background"]              # no new window pops up


if __name__ == "__main__" and "--child" not in sys.argv:
    try:
        supervise()
    except KeyboardInterrupt:
        pass
    sys.exit(0)

if sys.stdout is None or not sys.stdout.isatty():
    _log = open(DATA / "log.txt", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log

sys.path.insert(0, str(APP))
import effects as FXE  # noqa: E402
import motion_live  # noqa: E402
import motion_probe  # noqa: E402
import newyear  # noqa: E402
import engine as E  # noqa: E402
import phrase  # noqa: E402
import choreo
import setshow  # noqa: E402
import album  # noqa: E402
import albumshow  # noqa: E402
import ears  # noqa: E402
from audio import AudioInput, BeatDetector, list_inputs  # noqa: E402
from drivers import make_driver  # noqa: E402
from tick import nap  # noqa: E402


def write_safe(f, obj):
    """Write a settings file so that a crash or power cut in the middle can't destroy it: the new version is
    written next to it and swapped in as a whole."""
    tmp = f.with_name(f.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(obj, indent=1))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, f)


def keep_copy(bak, obj):
    """The last good copy. Failing to write it must not count as damaged settings."""
    try:
        write_safe(bak, obj)
    except OSError as ex:
        print(f"SETTINGS: could not write {bak.name}: {ex}")


def load_config():
    f = DATA / "fixtures.json"
    if not f.exists():
        shutil.copy(APP / "fixtures.example.json", f)
    bak = DATA / "fixtures.json.bak"
    try:
        cfg = json.loads(f.read_text(encoding="utf-8"))
        cfg["fixtures"], cfg["groups"]                    # both must be there
    except (ValueError, KeyError, TypeError) as ex:
        if not bak.exists():
            raise
        print(f"LAMPS: fixtures.json was damaged ({ex}), using the last good copy")
        shutil.copy(bak, f)
        cfg = json.loads(f.read_text(encoding="utf-8"))
    else:
        keep_copy(bak, cfg)
    before = json.dumps(cfg)
    if json.dumps(same_model(cfg)) != before:             # in the file too: the M5Stack setup reads the lamps from there
        try:
            write_safe(f, cfg)
        except OSError as ex:
            print(f"SETTINGS: could not write {f.name}: {ex}")
    return order_by_place(cfg)


CALIBRATION = ("gain", "tint")     # per-lamp colour fixes that belong to the bulb model, not to the place


def same_model(cfg):
    """A newly added lamp gets the calibration its siblings (same bulb module) already have: KP's E27s all needed
    green at 50 % to match the E14 candles, and 4 new bedroom E27s came in without it and looked yellow (2026-12-22).
    Also every room gets its own group in DIRECT, like MUSIC ROOM and KITCHEN."""
    fx = cfg.get("fixtures", [])
    for key in CALIBRATION:
        for f in fx:
            if key in f or not f.get("module"):
                continue
            vals = [json.dumps(g[key]) for g in fx if g is not f and g.get("module") == f["module"] and key in g]
            if vals:
                f[key] = json.loads(max(set(vals), key=vals.count))
                print(f"LAMPS: {f.get('name', f['id'])} takes {key} {f[key]} from the other {f['module']} lamps", flush=True)
    groups = cfg.setdefault("groups", {})
    rooms = {}
    for f in fx:
        rooms.setdefault(f.get("room") or "music", []).append(f["id"])
    have = [sorted(g.get("fixtures", [])) for g in groups.values()]
    for r, ids in rooms.items():
        if len(rooms) > 1 and sorted(ids) not in have:
            k = next(c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if c not in groups)
            groups[k] = {"name": ("MUSIC ROOM" if r == "music" else r.upper()), "fixtures": ids}
    return cfg


def move_in_groups(cfg, fid, room):
    """A lamp moved to another room leaves that room's group and joins the new one."""
    name = lambda r: "MUSIC ROOM" if r == "music" else r.upper()
    old = next((f.get("room") or "music" for f in cfg.get("fixtures", []) if f["id"] == fid), None)
    if old is None or old == room:
        return
    for g in cfg.get("groups", {}).values():
        ids = g.setdefault("fixtures", [])
        if g.get("name") == name(old) and fid in ids:
            ids.remove(fid)
        elif g.get("name") == name(room) and fid not in ids:
            ids.append(fid)


def order_by_place(cfg):
    """Lamps named left / middle / right are shown and chased in that order, whatever order they were added in.
    A group that still lists the lamps in the order they were added gets the same order."""
    def place(f):
        n = (f.get("name", "") + " " + f.get("id", "")).lower()
        if any(w in n for w in ("behind", "back", "rear", "hinten", "wall", "wand", "corridor", "hall", "flur")):
            return 3 if "right" in n else 3.2 if "left" in n else 3.1   # behind: round the room, right side first
        return 0 if "left" in n else 2 if "right" in n else 1 if any(w in n for w in ("middle", "centre", "center", "mid", "main")) else None
    fx = cfg.get("fixtures", [])
    room = lambda f: (f.get("room") or "music")
    if all(place(f) is not None for f in fx if room(f) == "music"):
        added = [f["id"] for f in fx]
        fx.sort(key=lambda f: (room(f) != "music", room(f), 1.5 if place(f) is None else place(f)))
        new = [f["id"] for f in fx]
        for g in cfg.get("groups", {}).values():
            ids = g.get("fixtures", [])
            if ids == [i for i in added if i in ids]:
                g["fixtures"] = [i for i in new if i in ids]
    return cfg


def save_state():
    write_safe(DATA / "state.json", ENGINE.state)
    keep_copy(DATA / "state.json.bak", ENGINE.state)      # one after the other: a power cut can only hit one of them


def load_state():
    """The saved settings; if the file is damaged, the last good copy (state.json.bak) instead of factory settings."""
    main, bak = DATA / "state.json", DATA / "state.json.bak"
    for f in (main, bak):
        if not f.exists():
            continue
        try:
            st = json.loads(f.read_text(encoding="utf-8"))
            base = E.default_state()
            base.update(st)
            if "master_global" not in st:            # 0.40: one MASTER instead of one per page
                base["master"] = 100
                for k in ("rave", "set"):
                    if isinstance(base.get(k), dict):
                        base[k].pop("master", None)
            for k in ("direct", "sleep"):
                base.setdefault(k, E.default_state()[k])
            rv, drv = base.setdefault("rave", {}), E.default_state()["rave"]
            if any(p.get("name") == "MIAMI" for p in rv.get("palettes", [])):
                rv["palettes"], rv["palette"] = drv["palettes"], 0    # old bright palettes -> dark club set
            if any("fx" in ly for ly in rv.get("layers", [])) or not rv.get("layers"):
                rv["layers"] = drv["layers"]        # old layer format: start from the new default look
            for k, v in drv.items():
                rv.setdefault(k, v)
            base.setdefault("audio", {"device": None, "channel": None, "sensitivity": 50})
            ny = base.get("newyear")
            if ny and time.localtime(ny.get("at", 0))[1:3] != (1, 1):      # 0.62 armed it for the next midnight
                ny["at"] = newyear.next_new_year()
            if not rv.get("dark_checked"):          # measured on film: colour black is the darkest that works -> new default
                rv["dark"], rv["dark_checked"] = "BLACK", True
            have = {pp.get("name") for pp in rv.get("palettes", [])}
            for pp in drv["palettes"]:                # new palettes in an update are added at the end (indices stay)
                if pp["name"] not in have:
                    rv["palettes"].append(copy.deepcopy(pp))
            if not rv.get("auto_tempo_checked"):    # 0.8.4: tempo and beat are found automatically -> back to AUTO
                rv["bpm_lock"], rv["auto_tempo_checked"] = False, True
            for k, v in E.default_state()["sleep"].items():
                base["sleep"].setdefault(k, v)
            try:
                if [[x["colour"], x["intensity"]] for x in base["sleep"]["stops"]] == E.OLD_STOPS:
                    base["sleep"]["stops"] = [dict(x) for x in E.SUNDOWN_STOPS]   # untouched old colours -> new ones
                E.sundown_level(base["sleep"], time.localtime())
                E.sleep_colour(base["sleep"], 0.5)
            except Exception as ex:                 # a broken SUNDOWN must not cost all other settings (VACATION)
                print(f"SETTINGS: SUNDOWN was damaged ({type(ex).__name__}: {ex}), back to its factory curve")
                base["sleep"] = dict(E.default_state()["sleep"], auto=True)
            base["direct"].setdefault("motion", E.default_state()["direct"]["motion"])
            for k, v in E.default_state()["direct"]["motion"].items():
                base["direct"]["motion"].setdefault(k, v)
            if f == main:
                keep_copy(bak, st)                  # this one loads: keep it as the last good copy
            else:
                print("SETTINGS: state.json was damaged, using the last good copy")
            return base
        except Exception as ex:
            print(f"SETTINGS: could not read {f.name}: {type(ex).__name__}: {ex}")
            if f == main:
                try:
                    shutil.copy(f, DATA / "state.damaged.json")   # kept for a look, never overwritten silently
                except OSError:
                    pass
    st = E.default_state()
    st["audio"] = {"device": None, "channel": None, "sensitivity": 50}
    return st


def pairing_key():
    f = DATA / "key.txt"
    if not f.exists() or not f.read_text(errors="ignore").strip("\0 \r\n"):   # empty = everybody would be let in
        f.write_text(secrets.token_urlsafe(8))
    return f.read_text().strip()


def lan_ips():
    """This PC's addresses in the home network, best first. A VPN (Proton) adds its own adapter (10.x) and
    takes the default route, so asking the route table gave the VPN address, which the phone can't reach.
    Home routers (FRITZ!Box 192.168.178.x) use 192.168.x, so those come first, then 172.16-31.x, then 10.x."""
    found = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.178.1", 9))    # FRITZ!Box: no packet is sent; this only picks an interface
        found.append(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()

    def rank(ip):
        a = [int(x) for x in ip.split(".")]
        if a[0] == 127 or a[0] == 169:
            return 9
        if a[0] == 192 and a[1] == 168:
            return 0
        if a[0] == 172 and 16 <= a[1] <= 31:
            return 1
        if a[0] == 10:
            return 2
        return 5
    from drivers.wiz import lan_ip as best_lan     # the LAN cable first when it is plugged in
    b = best_lan()
    if b != "0.0.0.0":
        found.insert(0, b)
    out = sorted(dict.fromkeys(found), key=lambda ip: (ip != b, rank(ip)))
    return [ip for ip in out if rank(ip) < 9] or ["127.0.0.1"]


def lan_ip():
    return lan_ips()[0]


CFG = load_config()
PHRASE = phrase.PhraseFinder()
ENGINE = E.Engine(CFG["fixtures"], CFG["groups"], load_state())


def after_restart():
    """Start in a sensible state, also after a power cut: no BLACKOUT, SUNDOWN instead of a show,
    and a VACATION that can light the lamps."""
    st = ENGINE.state
    st["blackout"] = False
    if st.get("mode") == "rave":
        st["mode"] = "mood"
    if (st.get("vacation") or {}).get("on") and not ENGINE.lightable():
        ENGINE.make_lightable()


after_restart()
DRIVER = make_driver(CFG)
KICKS = collections.deque(maxlen=32)          # filled by the audio thread, applied in the show loop
DET = BeatDetector(lambda bpm, t: KICKS.append((bpm, t)))
PHASES = collections.deque(maxlen=4)
DET.on_phase = PHASES.append
AUDIO = AudioInput(DET)
KEY = pairing_key()
MAIN_LOOP = {}         # the server's event loop (the tray icon's Quit runs in another thread)
CLIENTS = set()
LOCAL = set()          # websockets of windows on the PC itself (they play the set's audio); the rest are remotes
_dirty = {"t": 0.0}


def allowed(request):
    host = request.remote or ""
    if host in ("127.0.0.1", "::1"):
        return True
    return request.query.get("k") == KEY or request.cookies.get("sc_key") == KEY


@web.middleware
async def no_strangers(request, handler):
    """This PC needs no key, so a website open in its browser must not get in: not under its own name (Origin), not
    under a name it points at this PC (Host), not through pictures, frames or forms (Sec-Fetch-Site)."""
    try:
        name = urllib.parse.urlsplit("//" + request.host).hostname or ""
    except ValueError:
        name = ""
    h = request.headers
    here = name in ("localhost", "127.0.0.1", "::1") or name.endswith(".localhost")
    # the one door for another app on this PC (a page opened from disk has no origin of its own). follow() checks the key
    # itself, so that its "no" can be read there too: an old link must not look like STROBOCOP being off
    if request.path == "/follow" and request.method == "GET" and here:
        return await handler(request)
    if ((request.remote or "") in ("127.0.0.1", "::1") and not here
            or h.get("Origin", f"http://{request.host}") != f"http://{request.host}"
            or h.get("Sec-Fetch-Site") == "cross-site" and not (request.path == "/" and h.get("Sec-Fetch-Dest") == "document")):
        raise web.HTTPForbidden()
    return await handler(request)


def set_path(obj, path, value):
    for p in path[:-1]:
        obj = obj[p]
    obj[path[-1]] = value


async def index(request):
    if not allowed(request):
        return web.Response(status=403, text="Open the phone link shown in STROBOCOP on your PC.")
    if (request.remote or "") not in ("127.0.0.1", "::1") and not {"all", "view"} & set(request.query) and "#pc=" in phone_link():
        raise web.HTTPFound(phone_link(), headers={"Cache-Control": "no-store"})     # an older link or icon on a phone
    resp = web.FileResponse(APP / "static" / "index.html", headers={"Cache-Control": "no-store"})   # never show an old page after an update
    if request.query.get("k") == KEY:
        resp.set_cookie("sc_key", KEY, max_age=3600 * 24 * 365, samesite="Strict")
    return resp


ICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" fill="#0A0C0F"/>
<rect x="8" y="14" width="48" height="38" fill="#3A4552"/><rect x="12" y="18" width="40" height="30" fill="#11151A"/>
<rect x="14" y="27" width="36" height="8" fill="#FF2E88"/><rect x="18" y="29" width="10" height="4" fill="#35E0FF"/>
<rect x="26" y="4" width="12" height="10" fill="#3A4552"/><rect x="30" y="0" width="4" height="6" fill="#FFB000"/></svg>"""


async def icon(request):
    return web.Response(text=ICON, content_type="image/svg+xml")


def set_root():
    """SO808 Track-ID folder (has IN and OUT). Setting in SET MODE; default = the usual install."""
    r = (ENGINE.state.get("set") or {}).get("root")
    return Path(r) if r else Path.home() / "Desktop" / "Claudia" / "Track ID Tool" / "SO808"


def set_nights():
    """Every night with a strobocop.json: OUT/<type>/<stem>_trackid/strobocop.json, audio in IN/<type>/<stem>.*
    Only single night folders are read (never Track-ID's own settings or login files)."""
    out = []
    root = set_root()
    try:
        for kind_dir in sorted((root / "OUT").iterdir()):
            if not kind_dir.is_dir() or kind_dir.name.startswith("."):
                continue
            for nd in sorted(kind_dir.iterdir()):
                f = nd / "strobocop.json"
                if nd.is_dir() and nd.name.endswith("_trackid") and f.exists():
                    stem = nd.name[:-len("_trackid")]
                    audio = next((p for ext in (".mp3", ".m4a", ".wav", ".flac")
                                  for p in [root / "IN" / kind_dir.name / (stem + ext)] if p.exists()), None)
                    out.append({"id": f"{kind_dir.name}/{stem}", "name": stem, "kind": kind_dir.name,
                                "map": f"{kind_dir.name}/{nd.name}/strobocop.json",
                                "audio": str(audio.relative_to(root)) if audio else None})
    except OSError:
        pass
    for nd in sorted((DATA / "albums").glob("*")):          # ALBUM SHOW (album.py): absolute paths, outside Track-ID
        if (nd / "strobocop.json").exists() and (nd / "album.wav").exists():
            out.append({"id": f"album/{nd.name}", "name": nd.name, "kind": "album",
                        "map": str(nd / "strobocop.json"), "audio": str(nd / "album.wav")})
    return out


CRATE_PORT = 8818      # Crate Boy on this PC: it knows a set's track names best (stick, recognised, the partner's list)


def crate_names(set_name):
    """[{n, start, name}] of a set from Crate Boy if it runs on this PC, else None. Names for the SET page only."""
    try:
        url = f"http://127.0.0.1:{CRATE_PORT}/api/play/full?set={urllib.parse.quote(set_name)}"
        with urllib.request.urlopen(url, timeout=2) as r:
            rows = sorted(json.load(r)["rows"], key=lambda x: float(x["t"]))
        out = []
        for k, x in enumerate(rows):
            parts = [str(x.get(f) or "").strip() for f in ("artist", "title")]
            out.append({"n": k + 1, "start": float(x["t"]), "name": " - ".join(p for p in parts if p and p != "ID") or "ID"})
        return out or None
    except Exception:                       # not running, an older version, anything odd: Track-ID's names stay
        return None


def load_night(night, story):
    """The choreography and the light score of one night or album."""
    path = set_root() / "OUT" / night["map"]                 # an album's absolute path replaces the Track-ID folder
    ch = choreo.Choreo(choreo.load(path), story=story)
    return ch, make_show(ch, path.parent)


def make_show(ch, folder):
    pals = ENGINE.state["rave"].get("palettes", [])
    if not ch.n.get("album"):
        return setshow.Score(ch, pals)
    try:
        design = json.loads((Path(folder) / "lightshow.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        design = None                                        # no or a broken file: plain red embers
    return albumshow.AlbumScore(ch, pals, design)


async def add_album(ws, folder):
    """SET page, on the PC: analyse a folder of audio files there (nothing leaves the PC)."""
    loop = asyncio.get_running_loop()

    async def say(text):
        if not ws.closed:
            await ws.send_json({"type": "toast", "text": text})
    try:
        out = await asyncio.to_thread(album.build, str(folder or "").strip().strip('"'), DATA / "albums",
                                      lambda text: asyncio.run_coroutine_threadsafe(say(text), loop))
        await ws.send_json({"type": "set_list", "root": str(set_root()), "nights": set_nights()})
        night = json.loads((out / "strobocop.json").read_text(encoding="utf-8"))
        parts = len(night["tracks"])
        also = f' (also "{out.name} singles")' if (out.with_name(out.name + " singles") / "album.wav").exists() else ""
        await say(f"READY: {out.name}{also}, {parts} part{'s' if parts > 1 else ''}. Pick it in the list and press LOAD. {night.get('note', '')}")
    except Exception as ex:
        logt(f"ALBUM: {type(ex).__name__}: {ex}")
        await say(f"Could not read that folder: {ex}")


async def set_audio(request):
    if not allowed(request):
        return web.Response(status=403)
    night = next((x for x in set_nights() if x["id"] == request.query.get("id")), None)
    if not night or not night.get("audio"):
        return web.Response(status=404)
    return web.FileResponse(set_root() / night["audio"])     # supports seeking (range requests)


def follow_key():
    """Opens /follow and nothing else: safe to paste into another app, unlike the key that can work the lamps."""
    return hashlib.sha256(f"follow {KEY}".encode()).hexdigest()[:24]


async def follow(request):
    """Another app on this PC runs along with a set or album: where it is, and with &data=1 what was heard in it and
    its colours. Read only; no titles, no audio; only when switched on, only from this PC."""
    if (not ENGINE.state.get("follow_on") or request.query.get("k") != follow_key()
            or (request.remote or "") not in ("127.0.0.1", "::1")):
        return web.Response(status=403, headers={"Access-Control-Allow-Origin": "*"})
    st, out = getattr(ENGINE, "set", None), {"app": "strobocop", "show": None}
    if st:
        ch = st["choreo"]
        out.update(show=hashlib.sha256(f"{st['night']['id']} {id(ch)}".encode()).hexdigest()[:12], duration=ch.dur,
                   t=round(ENGINE.set_pos(time.perf_counter()), 3), playing=bool(st.get("playing")))
        if request.query.get("data"):
            out.update({k: ch.n.get(k) for k in ("beats", "sections", "stops", "kicks", "ears", "energy")})
            hexes = lambda cols: ["#%02x%02x%02x" % tuple(c) for c in cols]
            design = getattr(st.get("show"), "design", None)
            out["tracks"] = [dict({"start": tr["start"], "end": tr["end"]}, **(
                {"colours": hexes(design[i]["rgb"]), "to": hexes(design[i]["to"]), "floor": design[i]["floor"],
                 "ceil": design[i]["ceil"]} if design else {})) for i, tr in enumerate(ch.tracks)]
    return web.json_response(out, headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"})


async def manifest(request):
    """Phone: "Add to Home Screen" turns the page into an app icon that opens full screen.
    It always loads the page from this PC, so the phone is updated whenever STROBOCOP is."""
    if not allowed(request):
        return web.Response(status=403)
    return web.json_response({
        "name": "STROBOCOP", "short_name": "STROBOCOP", "start_url": f"/?k={KEY}&all=1", "scope": "/",     # all=1: the icon opens this page, not the box's
        "display": "standalone", "background_color": "#07090B", "theme_color": "#07090B", "orientation": "any",
        "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"},
                  {"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml"}],
        # long-press the app icon: QUICK LIGHT shortcuts (each can be dragged onto the home screen on its own)
        "shortcuts": [{"name": "Rooms on / off", "short_name": "Rooms", "url": f"/q?k={KEY}",
                       "icons": [{"src": "/icon-192.png", "sizes": "192x192"}]}] + [{"name": lbl, "short_name": lbl.split(" ")[0] + " " + w, "url": quick_url(r, l, w, sec),
                       "icons": [{"src": "/icon-192.png", "sizes": "192x192"}]} for lbl, r, l, w, sec in QUICK_LINKS]},
        content_type="application/manifest+json", headers={"Cache-Control": "no-store"})


def quick_ids(room=None, lamp=None):
    """Lamps for a QUICK LIGHT: a room (kitchen, corridor, music) and/or a word of a lamp's name or id ("main")."""
    fx = ENGINE.fixtures
    if room:
        fx = [f for f in fx if str(f.get("room") or "music").lower() == room.lower()]
    if lamp:
        w = lamp.lower()
        fx = [f for f in fx if w in str(f.get("name", "")).lower() or w in f["id"].lower()]
    return [f["id"] for f in fx]


QUICK_LINKS = [            # (label, room, lamp, what, seconds): phone shortcuts and the buttons on the QUICK page
    ("Kitchen cooking", "kitchen", "", "cook", 3 * 3600),     # WORK LIGHT on the whole kitchen, tap again = off
    ("Kitchen glow", "kitchen", "main", "glow", 90),
    ("Kitchen light 10 min", "kitchen", "", "light", 600),
    ("Corridor glow", "corridor", "", "glow", 90),
    ("Corridor bright 10 min", "corridor", "", "bright", 600),
]
# the /q page itself (room on/off + these) is the first shortcut: "Rooms"


COOK_S = 3 * 3600


def cook_toggle(ids, on=None):
    """ROOM MOOD "Cook": WORK LIGHT on these lamps (bright, cooler white, out of every show) while the rest of the
    flat keeps its mood. Ends by itself after 3 h, so it can't burn all night (KP 2026-12-20: 2 taps to cook)."""
    w = ENGINE.state.setdefault("work", {"ids": [], "level": 100, "kelvin": 3600})
    cur = list(w.get("ids") or [])
    if on is None:
        on = not all(i in cur for i in ids)
    w["ids"] = sorted(set(cur) | set(ids)) if on else [i for i in cur if i not in ids]
    if on:
        w["until"] = time.time() + COOK_S
        ENGINE.state["lamp_off"] = [i for i in (ENGINE.state.get("lamp_off") or []) if i not in ids]
        ENGINE.state["power"] = True
    return on


def cook_expire():
    if ENGINE.state.get("boost") and time.time() > (ENGINE.state.get("boost_until") or 0):      # back to the comfort spot by itself
        ENGINE.state["boost"] = 0
        ENGINE.melt()
        _dirty["t"] = time.perf_counter()
        try:
            asyncio.get_running_loop().create_task(broadcast({"type": "state", "state": ENGINE.state}))
        except RuntimeError:
            pass
    w = ENGINE.state.get("work") or {}
    if w.get("ids") and w.get("until") and time.time() > w["until"]:
        w["ids"], w["until"] = [], None
        ENGINE.melt()
        _dirty["t"] = time.perf_counter()
        logt("ROOM MOOD: full light ended after 3 h")
        try:
            asyncio.get_running_loop().create_task(broadcast({"type": "state", "state": ENGINE.state}))
        except RuntimeError:
            pass
        return True
    return False


def quick_url(room, lamp, what, secs):
    return f"/q?k={KEY}&room={room}&lamp={lamp}&what={what}&s={secs}"


async def quick_page(request):
    """QUICK LIGHT for the phone: one tap on a home-screen shortcut turns a lamp on for a while, then it goes back.
    /q?room=kitchen&lamp=main&what=glow&s=90 does it at once and shows a small page with more buttons."""
    if not allowed(request):
        return web.Response(status=403, text="STROBOCOP: open the phone link from the PC once (key missing)")
    qy = request.query
    msg = ""
    rooms = []
    for f in ENGINE.fixtures:
        r = str(f.get("room") or "music")
        if r not in rooms:
            rooms.append(r)
    if qy.get("room_toggle") in rooms:
        r = qy["room_toggle"]
        ids = [f["id"] for f in ENGINE.fixtures if str(f.get("room") or "music") == r]
        offs = list(ENGINE.state.get("lamp_off") or [])
        on = any(i not in offs for i in ids)
        ENGINE.state["lamp_off"] = sorted(set(offs) | set(ids)) if on else [i for i in offs if i not in ids]
        if not on:
            ENGINE.state["power"] = True
        _dirty["t"] = time.perf_counter()
        await broadcast({"type": "state", "state": ENGINE.state})
        # back to the plain page, so a reload doesn't switch the room again
        raise web.HTTPFound(f"/q?k={KEY}&msg=" + urllib.parse.quote(f"{r.capitalize()} {'off' if on else 'on'}"))
    elif qy.get("msg"):
        msg = qy["msg"][:60]
    elif qy.get("off"):
        ENGINE.quick_off(quick_ids(qy.get("room"), qy.get("lamp")) or None)
        msg = "Back to normal"
    elif qy.get("what") == "cook":
        on = cook_toggle(quick_ids(qy.get("room"), qy.get("lamp")))
        _dirty["t"] = time.perf_counter()
        await broadcast({"type": "state", "state": ENGINE.state})
        raise web.HTTPFound(f"/q?k={KEY}&msg=" + urllib.parse.quote("Cooking light " + ("on (3 h)" if on else "off")))
    elif qy.get("what"):
        ids = quick_ids(qy.get("room"), qy.get("lamp"))
        try:
            secs = float(qy.get("s", 90))
        except ValueError:
            secs = 90
        if ids:
            ENGINE.quick_on(ids, qy["what"], secs)
            names = ", ".join(f.get("name", f["id"]) for f in ENGINE.fixtures if f["id"] in ids)
            msg = f"{names}: {qy['what']} for {int(secs // 60)} min {int(secs % 60)} s" if secs >= 60 else f"{names}: {qy['what']} for {int(secs)} s"
        else:
            msg = "No lamp matches"
    import html as _h
    offs = set(ENGINE.state.get("lamp_off") or [])
    rbtn = "".join(
        f'<a class="b r{" off" if all(f["id"] in offs for f in ENGINE.fixtures if str(f.get("room") or "music") == r) else ""}" '
        f'href="{_h.escape(f"/q?k={KEY}&room_toggle={r}")}">{_h.escape(r.capitalize())}: '
        f'{"OFF · tap to turn on" if all(f["id"] in offs for f in ENGINE.fixtures if str(f.get("room") or "music") == r) else "ON · tap to turn off"}</a>'
        for r in rooms)
    btn = "".join(f'<a class="b" href="{_h.escape(quick_url(r, l, w, sec))}">{_h.escape(lbl)}</a>' for lbl, r, l, w, sec in QUICK_LINKS)
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>STROBOCOP quick light</title><style>body{{margin:0;background:#07090B;color:#F2E6D0;font:16px system-ui,sans-serif;padding:20px}}
h1{{font-size:18px;letter-spacing:2px;color:#FF6A1E;margin:0 0 6px}}p{{color:#C8B898;margin:0 0 18px;min-height:22px}}
.b{{display:block;padding:20px;margin:0 0 12px;border-radius:14px;background:#1A1510;border:1px solid #5A4430;color:#F3D3A0;text-decoration:none;font-size:18px}}
.off{{background:#111;border-color:#333;color:#CCC}}.r{{background:#14201A;border-color:#2E6A44;color:#CFF5DA}}.r.off{{background:#111;border-color:#333;color:#999}}
h2{{font-size:13px;letter-spacing:2px;color:#8A7A60;margin:18px 0 8px}}</style></head><body><h1>QUICK LIGHT</h1><p>{_h.escape(msg)}</p>
<h2>ROOMS</h2>{rbtn}<h2>FOR A WHILE</h2>{btn}
<a class="b off" href="{_h.escape(f'/q?k={KEY}&off=1')}">All back to normal now</a></body></html>"""
    return web.Response(text=page, content_type="text/html", headers={"Cache-Control": "no-store"})


async def png_icon(request):
    return web.FileResponse(APP / "static" / f"icon-{request.match_info['size']}.png")


def board_url():
    """The M5Stack's page by number: many phones can't find strobocop.local. None until it was heard."""
    try:
        return f"http://{BOARD['ip']}/?k={json.loads((DATA / 'device.json').read_text())['key']}" if BOARD["ip"] else None
    except (OSError, ValueError, KeyError):
        return None


def phone_link():
    """What phones open: the M5Stack's page, which works with the PC off and knows the way to all controls here. Without
    an M5Stack in the last minutes: this page."""
    pc, board = f"http://{lan_ip()}:{PORT}/?k={KEY}", board_url() if time.perf_counter() - BOARD["seen"] < 150 else None
    return f"{board}#pc={urllib.parse.quote(pc + '&all=1', safe='')}" if board else pc


WALK = motion_probe.Walk()
FOLLOW_ME = motion_live.Live()


def follow_tick():
    """The wall switches and LIGHT FOLLOWS ME, once a loop: which rooms are dark. VACATION and tests are left alone."""
    st = ENGINE.state
    wiz = next((d for d in getattr(DRIVER, "parts", [DRIVER]) if hasattr(d, "say_again")), None)      # beside Bluetooth lamps too
    while wiz and wiz.flipped:
        ENGINE.flick(wiz.flipped.pop())
    ENGINE.follow_dark = set() if (st.get("vacation") or {}).get("on") or ENGINE.testing() or BOARD["has"] else FOLLOW_ME.dark()
    if wiz:
        wiz.repeat = 30.0 if FOLLOW_ME.on else 2.0             # talk less: the lamps may stop sensing after every command
        while FOLLOW_ME.on and FOLLOW_ME.pushed:
            wiz.say_again(FOLLOW_ME.pushed.pop())


async def walk_page(request):
    """Experiment: the walking test on the phone, see motion_probe.py."""
    if not allowed(request):
        return web.Response(status=403)
    return web.Response(text=motion_probe.PAGE, content_type="text/html", headers={"Cache-Control": "no-store"})


async def walk_state(request):
    if not allowed(request):
        return web.Response(status=403)
    q = request.query
    if request.method == "POST":
        if "start" in q:
            WALK.start(CFG["fixtures"])
        elif "stop" in q:
            WALK.stop()
        elif "room" in q:
            WALK.tap(q["room"])
    return web.json_response(WALK.state())


async def qr(request):
    """QR code of the phone link (?board=1: of the M5Stack's page), shown on the PC only."""
    if (request.remote or "") not in ("127.0.0.1", "::1"):
        return web.Response(status=403)
    url = board_url() if request.query.get("board") else phone_link()
    if not url:
        return web.Response(status=404)
    try:
        import io
        import segno
        buf = io.BytesIO()
        segno.make(url, error="m").save(buf, kind="svg", scale=6, border=2,
                                                                          dark="#07090B", light="#E8EEF2")
        return web.Response(body=buf.getvalue(), content_type="image/svg+xml")
    except Exception:
        return web.Response(status=404)


async def version_handler(request):
    return web.Response(text=VERSION)


async def fade_and_exit():
    """Quitting STROBOCOP: the lamps fade out (1.5 s) and are switched off before the app ends, instead of
    staying on whatever they showed last. The saved ON/OFF state is kept as it was.
    With the M5Stack there (it says so every minute) the lamps stay lit and go straight over to it."""
    if time.perf_counter() - BOARD["seen"] < 150:
        moved = board_tonight()
        try:
            if not BOARD["has"] and not free():
                await asyncio.wait_for(DRIVER.stop(), 9)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as so:
                for _ in range(3):                      # a lost message only costs the usual 45 s
                    so.sendto(moved, (BOARD["ip"], 38777))
                    so.sendto(b"bye", (BOARD["ip"], 38777))
                    await asyncio.sleep(0.1)
            save_state()
        except Exception as ex:
            print("handing over:", ex)
        logt("quit: the lamps went to the M5Stack")
        os._exit(0)
    if free():                      # the lamps are not ours: leave them as they are
        save_state()
        os._exit(0)
    keep = ENGINE.state.get("power", True)
    ENGINE.state["power"] = False
    await asyncio.sleep(2.6)
    ENGINE.state["power"] = keep
    try:
        save_state()
    except Exception:
        pass
    os._exit(0)


async def quit_handler(request):
    if (request.remote or "") not in ("127.0.0.1", "::1"):
        raise web.HTTPForbidden()
    if request.query.get("fade") == "1":
        asyncio.ensure_future(fade_and_exit())
    else:                                       # a new start stopping the old one: no fade, it takes over at once
        asyncio.get_running_loop().call_later(0.3, lambda: os._exit(0))
    return web.Response(text="bye")


def _is_strobocop(port):
    """Only ever stop a STROBOCOP: other apps (like SO808 on 8808) are left alone."""
    import urllib.request
    try:
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).read(4000).decode("utf-8", "ignore")
        return "<title>STROBOCOP</title>" in page
    except Exception:
        return False


def _saved_port():
    try:
        return int((DATA / "port.txt").read_text().strip())
    except (OSError, ValueError):
        return None


def _free(port):
    c = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    c.settimeout(0.3)
    try:
        if c.connect_ex(("127.0.0.1", port)) == 0:
            return False                        # some other app answers there
    finally:
        c.close()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def choose_port():
    """Keep the same port every start (the phone icon remembers it), but never take one another app uses."""
    global PORT
    env = os.environ.get("STROBOCOP_PORT")
    if env:
        PORT = int(env)
        return
    for p in [_saved_port(), 8848] + list(range(8849, 8900)):
        if p and _free(p):
            PORT = p
            try:
                (DATA / "port.txt").write_text(str(p))
            except OSError:
                pass
            return


def stop_old_instance():
    """STROBOCOP already running (in the background) with this version: just open its window (or, started at
    login, do nothing). An older version is replaced (also old copies on the old ports 8808 / 8818)."""
    global PORT
    import urllib.request
    for port in {p for p in (_saved_port(), 8848, 8818, 8808) if p}:
        if _is_strobocop(port):
            try:
                v = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/version", timeout=2).read().decode().strip()
            except Exception:
                v = ""
            if v == VERSION:
                if "--background" not in sys.argv and "--no-browser" not in sys.argv:
                    PORT = port
                    open_window()
                print(f"STROBOCOP {VERSION} already running on port {port}")
                sys.exit(0)
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/quit", timeout=2).read()
                print(f"stopped old STROBOCOP on port {port}")
                time.sleep(1.5)
            except Exception:
                pass


def groove_now():
    """What the loaded set's music does at the playing position (groove.py), for the SET page."""
    st = getattr(ENGINE, "set", None)
    sh = st and st.get("show")
    if not sh or not getattr(sh, "groove", None) or st["choreo"].n.get("album"):     # an album moves by its own design
        return None
    k, f = sh.groove.at(ENGINE.set_pos(time.perf_counter()))
    return {"kind": k, "half": bool(f.get("half"))}


FALLBACK_S = 600          # a RAVE show with no music this long hands the lamps back to SUNDOWN
FB = {"since": None, "dark": None}
VAC_DARK_S = 3600         # VACATION on but everything switched off (ALL OFF on the way out): undone after this long


def evening_over():
    """Bedtime came while a scene was following the evening: back to SUNDOWN, which is dark now and returns tomorrow."""
    st = ENGINE.state
    st["room_hold"] = {r: h if h.get("sundown") else {"n": "Sundown", "sundown": True} for r, h in (st.get("room_hold") or {}).items()}
    if st["mode"] == "direct" and st.get("home_scene"):
        st["mode"], st["home_scene"], st["sleep"]["auto"] = "mood", None, True
        ENGINE.direct_pick, ENGINE.hold, ENGINE.hold_mode = False, None, None
    _dirty["t"] = time.perf_counter()
    logt("bedtime: the scene went out, SUNDOWN again")
    try:
        asyncio.get_running_loop().create_task(broadcast({"type": "state", "state": ENGINE.state}))
    except RuntimeError:
        pass


def hand_back(mode, why):
    """Safety net: the lamps go back to SUNDOWN by themselves."""
    st = getattr(ENGINE, "set", None)
    if st and not st.get("playing"):
        st["parked"] = True
    ENGINE.state["mode"] = mode
    if mode == "mood" and ENGINE.level() < ENGINE.MASTER_FLOOR / 100:
        ENGINE.state["master"] = ENGINE.MASTER_FLOOR       # nobody chose this change: it must not end up in the dark
    ENGINE.direct_pick = False
    ENGINE.hold, ENGINE.hold_mode = None, None
    ENGINE.melt()
    FB["since"] = None
    _dirty["t"] = time.perf_counter()
    logt(f"FALLBACK: {why} -> {'SUNDOWN' if mode == 'mood' else mode.upper()}")
    try:
        asyncio.get_running_loop().create_task(broadcast({"type": "state", "state": ENGINE.state}))
    except RuntimeError:
        pass


def house_result():
    """COSY ROULETTE landed on a spot: its lamps stay on in a low red, every other lamp goes off."""
    if not getattr(ENGINE, "house_result", None):
        return
    (ids, r), ENGINE.house_result = ENGINE.house_result, None
    st = ENGINE.state
    st["lamp_off"] = [f["id"] for f in ENGINE.fixtures if f["id"] not in ids and f["id"] not in getattr(ENGINE, "held", ())]
    st["power"], st["blackout"] = True, False
    st["mode"], st["home_scene"] = "direct", "Cosy spot"
    ENGINE.hold, ENGINE.hold_mode = None, None
    st["direct"].setdefault("motion", {})["type"] = "STILL"
    st.setdefault("direct", {}).setdefault("assign", {}).update({i: {"type": "colour", "colour": "#%02x%02x%02x" % ENGINE.COSY_RED, "intensity": 50} for i in ids})
    ENGINE.direct_pick = True
    _dirty["t"] = time.perf_counter()
    ENGINE.house_last = (r, time.perf_counter())
    logt(f"COSY ROULETTE: {r}")
    try:
        asyncio.get_running_loop().create_task(broadcast({"type": "state", "state": ENGINE.state}))
    except RuntimeError:
        pass


def delay_max():
    """The flash comes on every beat: more than half a beat off looks like the next one, so nobody can hear his way
    back from there. That is the limit (and 250 ms, more than any of the lamps needs)."""
    return int(min(250, 30000 / max(60.0, float(ENGINE.state["rave"].get("bpm") or 120))))


def set_delay(ms):
    """LAMP DELAY of the running set, or of the live input, within its limits."""
    rv = ENGINE.state["rave"]
    ms = max(0, min(delay_max(), int(ms)))
    if getattr(ENGINE, "set", None):
        rv["latency_set"] = rv.setdefault("latency_set_by", {})[ENGINE.set["night"]["id"]] = ms
    else:
        rv["latency"] = ms
        if AUDIO.source:
            rv.setdefault("latency_by_source", {})[AUDIO.source] = ms


def get_delay():
    rv = ENGINE.state["rave"]
    return int(rv.get("latency_set", 120)) if getattr(ENGINE, "set", None) else int(rv.get("latency", 60))


SYNC_S = 180          # a sync check nobody answers ends by itself


def end_sync(why):
    """A sync check is over: it only borrowed the lamps, so they go back to what they did before."""
    if not getattr(ENGINE, "sync_on", False):
        return
    ENGINE.sync_on = False
    back, ENGINE.sync_back = getattr(ENGINE, "sync_back", None), None
    if back and ENGINE.state.get("mode") == "rave" and not ENGINE.set_playing():
        hand_back(back[0], why)
        ENGINE.direct_pick = back[1]                  # a picked colour stays picked


def fallback_check():
    """KP (2026-12-20): the lights must keep working without anyone fixing them. A RAVE left running (or waiting)
    with no set playing and no music heard for 10 minutes goes back to SUNDOWN. DIRECT / scenes are a choice: kept."""
    cook_expire()
    if getattr(ENGINE, "sync_on", False) and time.perf_counter() > getattr(ENGINE, "sync_until", 0):
        end_sync("sync check left open")
    if (ENGINE.state.get("vacation") or {}).get("on") and not ENGINE.lightable():
        FB["dark"] = FB["dark"] or time.perf_counter()
        if time.perf_counter() - FB["dark"] > VAC_DARK_S:
            ENGINE.make_lightable()
            _dirty["t"] = time.perf_counter()
            logt("VACATION: all lamps were switched off, back on so the flat looks lived in")
    else:
        FB["dark"] = None
    if ENGINE.state.get("mode") != "rave" or ENGINE.set_playing() or getattr(ENGINE, "sync_on", False) or ENGINE.testing():
        FB["since"] = None
        return
    now = time.perf_counter()
    if FB["since"] is None:
        FB["since"] = now
    heard = DET.sound_t if AUDIO.source and not AUDIO.error and DET.sound_t else 0
    if now - max(FB["since"], heard) > FALLBACK_S:
        hand_back("mood", "no music for 10 min")


def park_set():
    """A live RAVE choice (look, AUTO DJ, ROTATION, SHOW) while a set is paused: live RAVE gets the lamps back.
    The set stays loaded; pressing play on it takes over again."""
    st = getattr(ENGINE, "set", None)
    if st and not st.get("playing"):
        st["parked"] = True


async def ws_handler(request):
    if not allowed(request):
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    CLIENTS.add(ws)
    local = (request.remote or "") in ("127.0.0.1", "::1")   # the PC's own window; anything else (the phone) is a remote
    if local:
        LOCAL.add(ws)
    await ws.send_json({"type": "hello", "version": VERSION, "state": ENGINE.state, "config": CFG,
                        "follow": f"http://127.0.0.1:{PORT}/follow?k={follow_key()}" if local else None,
                        "phone_url": phone_link(), "lists": {
                            "motions": E.MOTIONS, "beat_divs": E.BEAT_DIVS, "beat_labels": E.BEAT_LABELS, "ease": E.EASE,
                            "forms": FXE.FORMS, "colour_modes": FXE.COLOUR_MODES, "dirs": FXE.DIRS, "spaces": FXE.SPACES,
                            "rates": FXE.RATES, "rate_labels": FXE.RATE_LABELS,
                            "colour_rates": FXE.COLOUR_RATES, "colour_rate_labels": FXE.COLOUR_RATE_LABELS,
                            "presets": FXE.PRESETS, "polys": list(FXE.POLYS), "palettes": FXE.PALETTES, "new_layer": FXE.layer()},
                        "source": AUDIO.source, "inputs": list_inputs(), "remote": not local})
    if getattr(ENGINE, "set", None) and not local:            # a phone joining: show the set the PC has loaded
        nt = ENGINE.set["night"]
        await ws.send_json({"type": "set_loaded", "night": nt, "summary": set_summary(), "keep": True,
                            "audio": "/set/audio?id=" + urllib.parse.quote(nt["id"]) if nt.get("audio") else None})
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            m = json.loads(msg.data)
            op = m.get("op")
            if op in LIGHT_OPS or op == "set" and m["path"][0] in LIGHT_PATHS:
                ENGINE.melting = None                        # picked by hand: no slow glide in the way
                if op == "set" and m["path"][0] in ("mode", "direct", "home_scene", "room_hold", "scene_evening"):
                    ENGINE.ev = None                         # a new pick: the evening counts for it afresh
                if BOARD["has"] and not free():
                    await board_back()
            if op == "free":
                await set_free(bool(m.get("on")))
                if not free() and BOARD["has"]:
                    await board_back()
            if op == "set":
                pth, val = m["path"], m["value"]
                if pth == ["mode"]:
                    ENGINE.direct_pick = False                               # SUNDOWN may take over again
                if pth == ["mode"] and val != ENGINE.state.get("mode"):
                    ENGINE.hold_mode, ENGINE.hold = val, dict(ENGINE.last)   # a new tab keeps the lights as they are
                elif pth[0] == "direct":
                    ENGINE.arm("direct")                                     # until you pick a colour / kelvin there
                    ENGINE.direct_pick = True                                # and a pick wins over SUNDOWN
                elif pth[0] == "sleep":
                    ENGINE.arm("mood")
                elif pth[:2] in (["rave", "auto"], ["rave", "rotate"]) and isinstance(val, dict) and val.get("on"):
                    ENGINE.arm("rave")                                       # or switch an auto mode on
                    park_set()
                elif pth[:2] == ["rave", "show"] and val:
                    ENGINE.arm("rave")                                       # or start a SHOW
                    park_set()
                elif pth[:2] == ["rave", "arrange"] and isinstance(val, dict) and val.get("on"):
                    ENGINE.arm("rave")
                    park_set()
                elif pth[:2] in (["rave", "palette"], ["rave", "preset"], ["rave", "layers"]):
                    ENGINE.arm("rave")                                       # a tapped colour or look is a choice too
                    park_set()
                if (pth[0] in ("mode", "direct", "home_scene")
                        or pth[:2] in (["rave", "palette"], ["rave", "preset"], ["rave", "layers"], ["rave", "show"])
                        or pth[:2] in (["rave", "auto"], ["rave", "rotate"]) and isinstance(val, dict) and val.get("on")):
                    ENGINE.fresh()
                if pth == ["direct", "assign"] or pth == ["mode"] and val != "direct":
                    ENGINE.state["direct"]["rotation"] = None               # a new colour or mode ends the rotation
                if pth == ["direct", "assign"]:
                    ENGINE.state["room_hold"] = {}                           # light picked for the flat: no room stays apart
                if pth not in (["master"], ["boost"]):
                    ENGINE.vac_prev = None                                   # a choice ends a running VACATION preview
                set_path(ENGINE.state, m["path"], m["value"])
                if pth == ["boost"]:
                    ENGINE.state["boost_until"] = time.time() + COOK_S
                if pth[0] == "vacation":
                    E.vacation.keep_awake(bool(ENGINE.state["vacation"].get("on")))
                if m["path"][0] not in ("sleep", "master", "boost", "pin"):
                    ENGINE.state["sleep"]["asleep"] = False    # touching the lights after bedtime wakes them
                _dirty["t"] = time.perf_counter()
                await broadcast({"type": "state", "state": ENGINE.state}, skip=ws)
            elif op == "hit":
                ENGINE.arm("rave")
                ENGINE.hit(m["name"])
            elif op == "bed_now":
                ENGINE.state["blackout"] = False
                ENGINE.bed_now(m.get("minutes"))
            elif op == "bed_shift":                   # LATER / EARLIER TONIGHT
                ENGINE.bed_shift(float(m.get("minutes") or 0), bool(m.get("reset")))
                if BOARD["out"] and BOARD["ip"]:
                    BOARD["out"].sendto(board_tonight(), (BOARD["ip"], 38777))
                _dirty["t"] = time.perf_counter()
                await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "follow_me":                   # PLAY page: light follows me (experiment)
                await (FOLLOW_ME.start(CFG["fixtures"]) if m.get("on") else FOLLOW_ME.stop())
            elif op == "house":                       # PLAY page: la-ola, spin crescendo, cosy roulette
                end_sync("house trick")
                ENGINE.frozen = None
                ENGINE.house_start(str(m.get("kind")))
            elif op == "cook":                        # ROOM MOOD "Cook" on HOME
                cook_toggle(quick_ids(m.get("room"), None), m.get("on"))
                _dirty["t"] = time.perf_counter()
                await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "quick":                       # QUICK LIGHT from the page
                if m.get("off"):
                    ENGINE.quick_off((m["ids"] if isinstance(m.get("ids"), list) else quick_ids(m.get("room"), m.get("lamp"))) or None)
                else:
                    ids = [i for i in m["ids"] if i in {f["id"] for f in ENGINE.fixtures}] if isinstance(m.get("ids"), list) \
                        else quick_ids(m.get("room"), m.get("lamp"))
                    ENGINE.quick_on(ids, m.get("what", "glow"), float(m.get("s", 90)))
            elif op == "go":                          # leave INTERMISSION
                ENGINE.go()
            elif op == "tap":
                ENGINE.tap()
                await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "rot_cue":                     # ROTATION: choose by hand what comes next (green)
                ro = ENGINE.state["rave"].setdefault("rotate", {})
                cue = dict(ro.get("cue") or {})
                if "look" in m:
                    cue["look"] = m["look"]
                if "palette" in m:
                    cue["palette"] = m["palette"]
                cue["manual"] = True
                ro["cue"] = cue
                _dirty["t"] = time.perf_counter()
                await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "preview":                     # SETUP: the current look drawn as one curve per lamp
                rv = ENGINE.state["rave"]
                span = float(m.get("beats") or 8)
                pal = ENGINE.palette()
                lamps = {f["id"]: [] for f in ENGINE.fixtures}
                cols = {f["id"]: [] for f in ENGINE.fixtures}
                for k in range(97):
                    bt = span * k / 96
                    best = {fid: (0.0, (0, 0, 0)) for fid in lamps}
                    for ly in rv["layers"]:
                        if not ly.get("on", True):
                            continue
                        for fid, (lvl, rgb) in FXE.layer_values(ly, ENGINE.group_ids(ly.get("group")), bt, pal, 0.0, ENGINE.lamp_angles()).items():
                            if fid in best and lvl >= best[fid][0]:
                                best[fid] = (lvl, rgb)
                    for fid, (lvl, rgb) in best.items():
                        lamps[fid].append(round(lvl, 3))
                        cols[fid].append("#%02x%02x%02x" % tuple(int(max(0, min(255, c))) for c in rgb))
                await ws.send_json({"type": "preview", "beats": span, "lamps": lamps, "colours": cols})
            elif op == "one":                         # PLAY: "this is the 1" (snaps to the nearest beat)
                ENGINE.mark_one(time.perf_counter() - float(m.get("ms_ago", 0)) / 1000)
            elif op == "nudge":                       # PLAY: lamp delay -/+ while playing
                set_delay(get_delay() + int(m.get("ms", 0)))
                _dirty["t"] = time.perf_counter()
                await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "sync":                        # SYNC TOOL on / off
                if not m.get("on"):
                    end_sync("sync check done")
                    continue
                if not getattr(ENGINE, "sync_on", False):
                    mode = ENGINE.state.get("mode")
                    ENGINE.sync_back = (mode, ENGINE.direct_pick) if mode != "rave" else None
                ENGINE.sync_on, ENGINE.sync_until = True, time.perf_counter() + SYNC_S
                ENGINE.sync_div = 4.0                     # a sync check always starts on the 1 of each bar
                if ENGINE.sync_on and not ENGINE.set_playing():
                    park_set()                            # a paused set held the lamps: the check runs live
                    if ENGINE.state.get("mode") != "rave":
                        ENGINE.state["mode"] = "rave"
                    ENGINE.arm("rave")
                    await broadcast({"type": "state", "state": ENGINE.state})
                # already synced before (this set / this input): start with fine 10 ms steps, so a check
                # only fine-tunes the saved delay instead of throwing it around
                rvs, st_ = ENGINE.state["rave"], getattr(ENGINE, "set", None)
                done = (st_["night"]["id"] in (rvs.get("latency_set_by") or {})) if st_ else (AUDIO.source in (rvs.get("latency_by_source") or {}))
                if ENGINE.sync_on and get_delay() > delay_max():      # saved beyond the limit (up to 0.47): start again
                    set_delay(120)
                    done = False
                    await broadcast({"type": "state", "state": ENGINE.state})
                ENGINE.sync_step, ENGINE.sync_dir = (10 if done else 40), 0
            elif op == "set_list":                    # SET MODE: nights Track-ID has mapped
                await ws.send_json({"type": "set_list", "root": str(set_root()), "nights": set_nights()})
            elif op == "album_add":
                if ws in LOCAL:                          # a folder on the PC: only the PC itself may name one
                    asyncio.create_task(add_album(ws, m.get("folder")))
            elif op == "set_root":
                ENGINE.state.setdefault("set", {})["root"] = str(m.get("root") or "").strip() or None
                _dirty["t"] = time.perf_counter()
                await ws.send_json({"type": "set_list", "root": str(set_root()), "nights": set_nights()})
            elif op == "set_load":
                try:
                    night = next(x for x in set_nights() if x["id"] == m.get("id"))
                    if night.get("kind") == "album" and album.unheard(set_root() / "OUT" / night["map"]):
                        await ws.send_json({"type": "toast", "text": "Listening to this album, once: up to a minute..."})
                        await asyncio.to_thread(album.add_missing, set_root() / "OUT" / night["map"])
                    ch, show = load_night(night, ENGINE.state.get("set", {}).get("story") or choreo.STORY_NAMES[0])
                    ENGINE.set = {"choreo": ch, "t": 0.0, "t_at": time.perf_counter(), "playing": False, "night": night,
                                  "show": show, "names": None if night.get("kind") == "album" else
                                  await asyncio.to_thread(crate_names, night["name"])}
                    if ENGINE.state.get("mode") != "rave":   # loading changes nothing yet: PLAY takes over the lamps
                        ENGINE.hold_mode, ENGINE.hold = "rave", dict(ENGINE.last)
                    ENGINE.state["mode"] = "rave"
                    ENGINE.state.setdefault("set", {})["night"] = night["id"]
                    rvl = ENGINE.state["rave"]               # each night keeps the delay it was synced to
                    if night["id"] in (rvl.get("latency_set_by") or {}):
                        rvl["latency_set"] = rvl["latency_set_by"][night["id"]]
                    _dirty["t"] = time.perf_counter()
                    await broadcast({"type": "set_loaded", "night": night, "summary": set_summary(),
                                     "audio": "/set/audio?id=" + urllib.parse.quote(night["id"]) if night.get("audio") else None})
                    await broadcast({"type": "state", "state": ENGINE.state})
                except Exception as ex:
                    await ws.send_json({"type": "set_loaded", "error": f"{type(ex).__name__}: {ex}"})
            elif op == "set_story":                   # pick one of the storylines: rebuild, keep the position
                name = m.get("story")
                if name in choreo.STORY_NAMES:
                    ENGINE.state.setdefault("set", {})["story"] = name
                    _dirty["t"] = time.perf_counter()
                    st = getattr(ENGINE, "set", None)
                    if st:
                        try:
                            ch = choreo.Choreo(st["choreo"].n, story=name)
                            st["choreo"], st["step"] = ch, None
                            st["show"] = make_show(ch, (set_root() / "OUT" / st["night"]["map"]).parent)
                            ENGINE.exec.pop("STROBE", None)
                            night = st["night"]
                            await broadcast({"type": "set_loaded", "night": night, "summary": set_summary(), "keep": True,
                                             "audio": "/set/audio?id=" + urllib.parse.quote(night["id"]) if night.get("audio") else None})
                        except Exception as ex:
                            await ws.send_json({"type": "set_loaded", "error": f"{type(ex).__name__}: {ex}"})
            elif op == "autostart":                   # START WITH WINDOWS on / off
                ENGINE.state.setdefault("app", {})["autostart"] = bool(m.get("on"))
                _dirty["t"] = time.perf_counter()
                sync_autostart()
                await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "vacation":                    # VACATION on/off and its settings
                vc = ENGINE.state.setdefault("vacation", {})
                for k in ("on", "tv", "morning"):
                    if k in m:
                        vc[k] = bool(m[k])
                if "lively" in m:
                    vc["lively"] = max(1, min(3, int(m["lively"])))
                if "bed_h" in m:
                    vc["bed_h"] = max(20.0, min(27.0, float(m["bed_h"])))
                if m.get("on"):
                    ENGINE.make_lightable()            # an "All off" from before must not keep the flat dark
                E.vacation.keep_awake(bool(vc.get("on")))
                _dirty["t"] = time.perf_counter()
                await broadcast({"type": "state", "state": ENGINE.state})
                await ws.send_json({"type": "vac_plan", **vac_summary()})
            elif op == "newyear":                     # PLAY: countdown to midnight / its preview / off
                finale = "fireworks" if m.get("finale") == "fireworks" else "sky"
                if m.get("preview"):
                    ENGINE.ny_preview = {"t0": time.perf_counter(), "finale": finale}
                elif m.get("on"):
                    ENGINE.state["newyear"] = {"at": newyear.next_new_year(), "finale": finale}
                else:
                    ENGINE.ny_preview, ENGINE.state["newyear"] = None, None
                    E.vacation.keep_awake(bool((ENGINE.state.get("vacation") or {}).get("on")))
                _dirty["t"] = time.perf_counter()
                await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "vac_preview":                 # a whole evening in 90 s
                ENGINE.vac_preview()
                await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "vac_plan":
                await ws.send_json({"type": "vac_plan", **vac_summary()})
            elif op == "sun_curve":                   # SUNDOWN graph: tonight's real curve, fade-in included
                await ws.send_json({"type": "sun_curve", **E.sundown_curve(ENGINE.state["sleep"])})
            elif op == "set_plan":                    # zoomed SET timeline: what every lamp shows, and the beat grid
                st = getattr(ENGINE, "set", None)
                if st and st.get("show"):
                    t0, t1 = float(m.get("t0", 0)), float(m.get("t1", 60))
                    pl = st["show"].plan(t0, t1, int(m.get("n", 600)), ENGINE.set_lamps(),
                                         flicker=bool(ENGINE.state.get("set", {}).get("flicker")), punch=ENGINE.set_punch())
                    pl["lamps"] = [f.get("name", f["id"]) for f in ENGINE.fixtures]
                    mst = ENGINE.level()
                    if mst < 0.999:                   # lanes show what MASTER lets through
                        pl["rows"] = [["#%02x%02x%02x" % tuple(int(int(h[i:i + 2], 16) * mst) for i in (1, 3, 5)) for h in r] for r in pl["rows"]]
                    await ws.send_json({"type": "set_plan", "req": m.get("req"), **pl})
            elif op == "set_punch":                   # PUNCH <-> FLOW per story
                st = getattr(ENGINE, "set", None)
                name = m.get("story") or (st["choreo"].story_name if st else None)
                if name:
                    ENGINE.state.setdefault("set", {}).setdefault("punch", {})[name] = max(0.0, min(1.0, float(m.get("v", 0.5))))
                    _dirty["t"] = time.perf_counter()
                    await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "set_flicker":                 # opt-in red/black flicker on the peaks (seizure risk: off by default)
                ENGINE.state.setdefault("set", {})["flicker"] = bool(m.get("on"))
                _dirty["t"] = time.perf_counter()
                await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "set_cmd":                     # the phone (remote): play / pause / seek the PC's player
                live = [c for c in LOCAL if not c.closed]
                st = getattr(ENGINE, "set", None) or {}
                own = [c for c in live if id(c) == st.get("owner")]
                for c in (own or live)[:1]:
                    await c.send_json({"type": "set_cmd", "cmd": m.get("cmd"), "t": m.get("t")})
                if not live:
                    await ws.send_json({"type": "toast", "text": "Open STROBOCOP on the PC: the set plays there"})
            elif op == "set_pos":                     # the page's player: where it is and whether it plays
                if ws not in LOCAL:
                    continue                          # a remote (phone) never plays or steers the set
                if getattr(ENGINE, "set", None):
                    now, t, playing = time.perf_counter(), float(m.get("t", 0)), bool(m.get("playing"))
                    st = ENGINE.set
                    # only the window that plays the set steers it: a second window (or the phone) on the
                    # SET page must not pause or move it
                    if st.get("owner") not in (None, id(ws)) and not playing and any(c is not None and id(c) == st["owner"] and not c.closed for c in CLIENTS):
                        continue
                    if playing:
                        st["owner"] = id(ws)
                    exp = ENGINE.set_pos(now)
                    if playing and st.get("playing") and abs(t - exp) < 0.06:
                        t = exp + 0.15 * (t - exp)             # small report jitter: glide, don't jump
                    st["t"], st["t_at"], st["playing"] = t, now, playing
                    if playing:
                        ENGINE.arm("rave")
                        st["parked"] = False             # playing the set takes the lamps back
            elif op == "set_park":                    # left the SET page while the set is paused
                if ws in LOCAL:                       # the phone changing pages never changes the lamps
                    park_set()
            elif op == "set_close":
                ENGINE.set = None
            elif op == "sync_div":                    # SYNC TOOL: flash every 1/8, beat, 2 beats or bar
                ENGINE.sync_div = float(m.get("div", 1)) if float(m.get("div", 1)) in (0.5, 1, 2, 4) else 1.0
            elif op == "sync_answer":                 # early / late: move the delay, halve the step when the answer flips
                d = {"early": -1, "late": 1}.get(m.get("ans"), 0)
                ENGINE.sync_until = time.perf_counter() + SYNC_S
                if d:
                    st = getattr(ENGINE, "sync_step", 40)
                    if getattr(ENGINE, "sync_dir", 0) and d != ENGINE.sync_dir:
                        st = max(5, st // 2)
                    ENGINE.sync_step, ENGINE.sync_dir = st, d
                    set_delay(get_delay() + d * st)
                elif m.get("ans") == "again":
                    set_delay(120)
                    ENGINE.sync_step, ENGINE.sync_dir = 40, 0
                else:
                    end_sync("sync check done")
                _dirty["t"] = time.perf_counter()
                await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "arr_go":                      # ARRANGE: jump to the next section now
                if getattr(ENGINE, "arr_pos", None) is not None:
                    st = ENGINE.state["rave"]["arrange"]["steps"][ENGINE.arr_pos]
                    ENGINE.arr_start = ENGINE.beat_now() - 4 * max(1, int(st.get("bars", 16)))
            elif op == "rot_go":                      # ROTATION: play the cued look now, don't wait for the phrase
                ENGINE.arm("rave")
                ENGINE.rot_go = True
            elif op == "preset":
                ENGINE.fresh()
                ENGINE.arm("rave")
                ENGINE.state["rave"].setdefault("arrange", {})["on"] = False    # the sequencer would take it straight back
                park_set()
                ENGINE.state["rave"]["show"] = None           # picking a look ends a SHOW
                pr = FXE.PRESETS[int(m["index"]) % len(FXE.PRESETS)]
                ENGINE.state["rave"]["layers"] = copy.deepcopy(pr["layers"])
                ENGINE.state["rave"]["preset"] = pr["name"]
                ENGINE.state["mode"] = "rave"
                _dirty["t"] = time.perf_counter()
                await broadcast({"type": "state", "state": ENGINE.state})
            elif op == "groups":
                save_groups(m["groups"])
                await broadcast({"type": "config", "config": CFG})
            elif op == "add_wiz":
                if local and os.name == "nt":                # only from the PC: it opens a console window there
                    os.startfile(str(APP / "AddWizLamp.bat"))
            elif op == "fixture":
                patch = {}
                if "delay_ms" in m:
                    patch["delay_ms"] = max(0, min(400, int(m["delay_ms"])))
                if "name" in m and str(m["name"]).strip():
                    patch["name"] = str(m["name"]).strip()[:40]
                    room = lambda f: f.get("room") or "music"
                    mine = next((room(f) for f in CFG["fixtures"] if f["id"] == m["id"]), "music")
                    if any(f["id"] != m["id"] and room(f) == mine and str(f.get("name", "")).lower() == patch["name"].lower()
                           for f in CFG["fixtures"]):
                        del patch["name"]                  # two lamps of a room with one name can't be told apart
                if "room" in m:
                    patch["room"] = str(m["room"] or "music").strip().lower()[:24] or "music"
                if "max_hz" in m:
                    patch["max_hz"] = max(0.5, min(12.0, float(m["max_hz"])))
                if "spot" in m:                       # where the lamp hangs, seen from the listener ("" = by its name)
                    patch["spot"] = str(m["spot"]) if m["spot"] in ENGINE.SPOTS else ""
                if "tint" in m:                       # WARM TINT per lamp (WiZ): warm-white light partly as copper
                    patch["tint"] = max(0, min(100, int(m["tint"])))
                if "gain" in m:                       # COLOUR BALANCE per lamp: [red, green, blue] in %
                    patch["gain"] = [max(30, min(100, int(x))) for x in list(m["gain"])[:3]]
                if "low" in m:                        # the lamp's own range: never dimmer than this while lit (everyday light)
                    patch["low"] = max(0, min(90, int(m["low"])))
                if "trim" in m:                       # ... and never brighter than this
                    patch["trim"] = max(5, min(100, int(m["trim"])))
                if "keep_level" in m:
                    patch["keep_level"] = max(1, min(100, int(m["keep_level"])))
                if "keep_on" in m:                    # KEEP ON: minimum brightness in %, 0 = off
                    patch["keep_on"] = max(0, min(100, int(m["keep_on"])))
                    if patch["keep_on"]:
                        patch["keep_level"] = patch["keep_on"]   # what the PLAY toggle turns it back on to
                fpath = DATA / "fixtures.json"
                disk = json.loads(fpath.read_text(encoding="utf-8"))
                if "room" in patch:
                    for cfg in (CFG, disk):
                        move_in_groups(cfg, m["id"], patch["room"])
                for f in CFG["fixtures"] + disk["fixtures"]:
                    if f["id"] == m["id"]:
                        f.update(patch)
                if "room" in patch or "name" in patch:
                    order_by_place(CFG)                  # chases and movements follow the new place at once
                write_safe(fpath, disk)
                await broadcast({"type": "config", "config": CFG})
            elif op == "inputs":
                await ws.send_json({"type": "inputs", "inputs": list_inputs()})
            elif op == "gain":
                DET.gain_db = ENGINE.state["audio"]["gain"] = float(m["value"])
                if AUDIO.source:
                    ENGINE.state["audio"].setdefault("by_source", {}).setdefault(AUDIO.source, {})["gain"] = DET.gain_db
                _dirty["t"] = time.perf_counter()
            elif op == "sensitivity":
                DET.sensitivity = ENGINE.state["audio"]["sensitivity"] = int(m["value"])
                if AUDIO.source:
                    ENGINE.state["audio"].setdefault("by_source", {}).setdefault(AUDIO.source, {})["sensitivity"] = DET.sensitivity
                _dirty["t"] = time.perf_counter()
            elif op == "cancel_fade":
                ENGINE.cancel_fade()
            elif op == "source":
                au = ENGINE.state["audio"]
                if "device" in m:
                    au["device"], au["channel"] = m.get("device"), m.get("channel")
                    _dirty["t"] = time.perf_counter()
                src = m["value"]
                # lamp delay is kept per source: PC sound is heard before it leaves the speakers,
                # a mic hears it after the room, so each needs its own setting
                rv = ENGINE.state["rave"]
                lat = rv.setdefault("latency_by_source", {})
                if AUDIO.source:
                    lat[AUDIO.source] = rv.get("latency", 60)
                if src in lat:
                    rv["latency"] = lat[src]
                # GAIN and kick sensitivity are kept per source too (PC sound is much louder than a mic)
                bys = au.setdefault("by_source", {})
                if AUDIO.source:
                    bys[AUDIO.source] = {"gain": au.get("gain", 0.0), "sensitivity": au.get("sensitivity", 50)}
                if src in bys:
                    au["gain"], au["sensitivity"] = bys[src].get("gain", 0.0), bys[src].get("sensitivity", 50)
                    DET.gain_db, DET.sensitivity = float(au["gain"]), int(au["sensitivity"])
                _dirty["t"] = time.perf_counter()
                AUDIO.set_source(src, au.get("device"), au.get("channel"))
                await broadcast({"type": "state", "state": ENGINE.state})
                await broadcast({"type": "source", "source": src, "audio": au})
            elif op == "phone_bass":
                DET.feed_bass(float(m["value"]))
    finally:
        CLIENTS.discard(ws)
        LOCAL.discard(ws)
    return ws


def save_groups(groups):
    """Groups from the page: {key: {"name", "fixtures": [ids in chase order]}}. Saved in DATA/fixtures.json."""
    ids = {f["id"] for f in CFG["fixtures"]}
    clean = {}
    for k, g in groups.items():
        clean[str(k)[:12]] = {"name": str(g.get("name", k))[:24] or str(k),
                              "fixtures": [f for f in g.get("fixtures", []) if f in ids]}
    CFG["groups"].clear()
    CFG["groups"].update(clean)            # the engine holds this same dict
    f = DATA / "fixtures.json"
    disk = json.loads(f.read_text(encoding="utf-8"))
    disk["groups"] = clean
    write_safe(f, disk)


def vac_summary():
    sl, vc = ENGINE.state["sleep"], ENGINE.state.get("vacation") or {}
    sm = E.VAC.summary(ENGINE.all_fixtures, vc, lambda lt: E.sunset_hour(sl["lat"], sl["lon"], lt))
    sm["names"] = {f["id"]: f.get("name", f["id"]) for f in ENGINE.fixtures}
    return sm


def heard(night):
    """An album's elements for the SET page's WHAT I HEARD lanes (weight and melody 5 times a second)."""
    e = night.get("ears") or {}
    curve = lambda k: [round(float(v), 2) for v in ears.unpack(e.get(k))[::ears.SLOW // 5]]
    return {"kick": [k[0] for k in night.get("kicks") or []], "snare": [x[0] for x in e.get("snare") or []],
            "hat": [x[0] for x in e.get("hat") or []], "bass": curve("weight"), "melody": curve("melody"),
            "parts": [[a, b, chr(65 + k % 26), lead] for a, b, k, lead in e.get("parts") or []]}


def set_summary():
    st = ENGINE.set
    sm = st["choreo"].summary()
    if st.get("names"):
        sm["tracks"] = st["names"]                           # Crate Boy's fuller list; the light keeps Track-ID's timing
    if st.get("show"):
        if st["choreo"].n.get("album"):
            sm["stories"] = []                               # an album has its own design, no storylines
            sm["heard"] = heard(st["choreo"].n)
        sm["light"] = st["show"].curve()
        sm["pal_strip"] = st["show"].strip()
        sm["grid"] = st["show"].grid_check()
    return sm


async def broadcast(obj, skip=None):
    for c in list(CLIENTS):
        if c is not skip and not c.closed:
            try:
                await asyncio.wait_for(c.send_json(obj), 1)
            except Exception:                       # gone, or a phone out of reach: it must not hold up the lamps
                CLIENTS.discard(c)
                asyncio.ensure_future(c.close())    # a page that was only slow connects again by itself


def _hm(h):
    h %= 24
    return "%02d:%02d" % (int(h), int(round(h % 1 * 60)) % 60)


def sleep_info():
    sl = ENGINE.state["sleep"]
    t = E.sundown_times(sl)
    phase, w, u = E.sundown_phase(sl)
    f = ENGINE.fade
    return {"u": u, "phase": phase, "weight": round(w, 3), "auto": bool(sl.get("auto")),
            "start": _hm(t["start"]), "sunset": _hm(t["sunset"]), "dark": _hm(t["dark"]), "bedtime": _hm(t["bed"]),
            "bed_shift": int(round((t["bed"] - t["base_bed"]) * 60)), "usual_bed": sl["bedtime"],
            "fade_left": max(0, int(f[1] - (time.perf_counter() - f[0]))) if f else 0,
            "asleep": bool(ENGINE.state["sleep"].get("asleep"))}


BOOT = {"t": None}
BOOT_HOLD, BOOT_FADE = 3.0, 5.0


def boot_blend(frame):
    """A restart (or taking the lamps back from the M5Stack) doesn't flash them: every lamp keeps what it was showing
    (read from the bulb) for a moment, then glides slowly into what STROBOCOP wants now."""
    if BOOT["t"] is None:
        BOOT["t"] = time.perf_counter()
    el = time.perf_counter() - BOOT["t"]
    if el > BOOT_HOLD + BOOT_FADE + 1 or not hasattr(DRIVER, "seen"):
        return frame
    seen = DRIVER.seen()
    k = min(1.0, max(0.0, (el - BOOT_HOLD) / BOOT_FADE))
    k = k * k * (3 - 2 * k)
    out = dict(frame)
    for fid, s0 in seen.items():
        if fid in out:
            out[fid] = tuple(a + (b - a) * k for a, b in zip(s0, out[fid]))
    return out


def logt(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg)


SAFE = {"frame": None, "since": None, "logged": {}}
SAFE_S = 5.0


def loop_error(where, ex):
    """Log an error once a minute per kind (the loop runs 40 times a second)."""
    key, now = f"{where}: {type(ex).__name__}: {ex}", time.perf_counter()
    if now - SAFE["logged"].get(key, -1e9) > 60:
        SAFE["logged"][key] = now
        logt("ERROR " + key + "\n" + traceback.format_exc())


def safe_frame():
    """The engine's frame. If it fails (a broken setting), the lamps keep the last good light instead of the whole
    app stopping; after 5 s they go back to SUNDOWN. If that (or VACATION) fails too, they follow SUNDOWN's
    factory curve, which needs none of the saved settings."""
    try:
        SAFE["frame"] = ENGINE.frame()
        SAFE["since"] = None
        return SAFE["frame"]
    except Exception as ex:
        loop_error("frame", ex)
        now = time.perf_counter()
        SAFE["since"] = SAFE["since"] or now
        if SAFE["frame"] is not None and now - SAFE["since"] <= SAFE_S:
            return SAFE["frame"]
        k = min(1.0, (now - SAFE["since"] - SAFE_S) / ENGINE.MELT_S)       # from the last good light, slowly
        if ENGINE.state.get("mode") != "mood" and not (ENGINE.state.get("vacation") or {}).get("on"):
            hand_back("mood", "the light mode failed (see ERROR above)")
        rgb, inten, _ = E.sundown_level(E.default_state()["sleep"], time.localtime())
        m = max(ENGINE.level(), ENGINE.MASTER_FLOOR / 100)
        lit = ENGINE.state.get("power", True) and not ENGINE.state.get("blackout")
        last = SAFE["frame"] or {}
        goal = {f["id"]: tuple(c * inten / 100 * bool(lit) * m for c in rgb) for f in ENGINE.all_fixtures}
        return {i: tuple(a + (b - a) * k for a, b in zip(last.get(i, v), v)) if lit else v for i, v in goal.items()}


async def show_loop(app):
    n, ui = 0, None
    last_wall, last_phase = time.time(), None
    logt(f"running {VERSION}" + (" (started at login, hidden)" if "--background" in sys.argv else ""))
    while True:
        try:
            wall = time.time()
            if wall - last_wall > 60:                       # the PC slept / was hibernated and woke up again
                logt(f"woke up after {int((wall - last_wall) / 60)} min")
            last_wall = wall
            if n % 100 == 0:                                # who owns the lamps, logged on every change
                ph = (sleep_info()["phase"], ENGINE.state["mode"], bool((ENGINE.state.get("vacation") or {}).get("on")))
                if ph != last_phase:
                    logt(f"sundown {ph[0]} · mode {ph[1]}" + (" · VACATION" if ph[2] else ""))
                    last_phase = ph
            while KICKS:
                bpm, t = KICKS.popleft()
                ENGINE.on_beat(bpm, when=t)
            while PHASES:
                ENGINE.on_phase(PHASES.popleft())
            if DET.bpm and not ENGINE.state["rave"].get("bpm_lock") and not ENGINE.set_playing():
                ENGINE.state["rave"]["bpm"] = float(DET.bpm)     # follow the finder even between kicks
            if ENGINE.realigned:                                   # a "1", a drop...: the phrase finder moves along
                PHRASE.shift(ENGINE.realigned)
                ENGINE.realigned = 0.0
            if DET.bpm and AUDIO.source and ENGINE.state["rave"].get("auto_one", True) and n % 5 == 0 and not ENGINE.set_playing():
                PHRASE.tempo(DET.bpm)
                now = time.perf_counter()
                bpm = ENGINE.state["rave"]["bpm"]
                b0 = ENGINE.beat_now(now)
                try:
                    feat = list(DET.feat)[-200:]
                except RuntimeError:                               # the audio thread was adding a block just then
                    feat = []
                d = PHRASE.update(feat, lambda t: b0 - (now - t) * bpm / 60, now)
                if d and ENGINE.auto_one(d) is False:
                    PHRASE.votes = []                              # a "1" press is in charge: forget the suggestion
            ENGINE.audio = {"active": AUDIO.source in ("PC SOUND", "INPUT") and not AUDIO.error,
                            "sound_t": DET.sound_t, "beat_t": DET.beat_t}
            ENGINE.live_level = DET.level
            if DET.feat:                                          # loudness of everything heard, for the long shape
                ENGINE.live_db = 10 * math.log10(sum(10 ** x for x in DET.feat[-1][1:]) + 1e-12)
            if n % 20 == 0:
                fallback_check()
            house_result()
            follow_tick()
            if ENGINE.state.get("newyear") and n % 40 == 0:
                E.vacation.keep_awake(True)                # a sleeping PC would miss midnight
                if BOARD["has"] and ENGINE.newyear_running():
                    await board_back()                     # someone used the phone page: the countdown needs the lamps
            frame = boot_blend(safe_frame())
            if ENGINE.evening_over:
                ENGINE.evening_over = False
                evening_over()
            if getattr(ENGINE, "rot_changed", False):          # ROTATION moved on: show the new look and colours
                ENGINE.rot_changed = False
                _dirty["t"] = time.perf_counter()
                await broadcast({"type": "state", "state": ENGINE.state})
            st = ENGINE.state
            rave = st["mode"] == "rave" and not ENGINE.vac_prev and not (st.get("vacation") or {}).get("on")
            dark = st["rave"].get("dark", "BLACK")
            # RAVE + BLACK: brightness stays put and hits are sent as colour (one packet, true black between hits)
            test = ENGINE.testing()
            try:
                if BOARD["has"] or free():
                    pass
                else:
                    await DRIVER.send(frame, fast=bool(st.get("snappy")) or test or (rave and dark == "BLACK"),
                                      keep_on=test or (rave and dark != "OFF"), unlimited=test,
                                      off=ENGINE.really_off(),
                                      white=ENGINE.boost()[1],
                                      work=(getattr(ENGINE, "work_full", set()) - set(getattr(ENGINE, "off_ids", ()))),
                                      work_white=(lambda w: dict(w, level=float(w.get("level", 100)) * ENGINE.level()))(ENGINE.state.get("work") or {}))
            except Exception as ex:
                loop_error("lamps", ex)
            n += 1
            if n % 2 == 0 and CLIENTS and (ui is None or ui.done()):      # UI gets 20 updates a second, and a slow
                ui = asyncio.create_task(broadcast({"type": "frame", "board": BOARD["has"], "free": free(), "board_url": board_url() if n % 40 == 0 else None, "phone_url": phone_link() if n % 40 == 0 else None,
                                 "rgb": {k: "#%02x%02x%02x" % tuple(int(round(c)) for c in v) for k, v in frame.items()},
                                 "step": ENGINE.step, "bpm": ENGINE.state["rave"]["bpm"], "level": DET.level,
                                 "source": AUDIO.source, "audio_error": AUDIO.error, "status": DRIVER.status,
                                 "blackout": ENGINE.state["blackout"], "sleep": sleep_info(), "kicks": ENGINE.kicks, "quick": ENGINE.quick_left(), "quick_what": {k: e["what"] for k, e in getattr(ENGINE, "quick", {}).items() if e["until"] > time.perf_counter()},
                                 "sundown_owns": getattr(ENGINE, "sundown_w", 0) > 0, "lag": DRIVER.latency(), "hitlag": DRIVER.hit_lag() if hasattr(DRIVER, "hit_lag") else {}, "test": ENGINE.test_info(),
                                 "auto": getattr(ENGINE, "auto_state", "") if ENGINE.state["mode"] == "rave" else "",
                                 "auto_g": round(getattr(ENGINE, "auto_g", 1.0), 3),
                                 "rot_left": (ENGINE.rot_next - ENGINE.beat_now()) if getattr(ENGINE, "rot_next", None) is not None
                                             else (ENGINE.cue_at - ENGINE.beat_now()) if getattr(ENGINE, "cue_at", None) is not None else None,
                                 "execs": list(ENGINE.exec) + (["FREEZE"] if ENGINE.frozen else []) + (["DROP"] if getattr(ENGINE, "drop_at", None) is not None else [])
                                          + (["FILL"] if getattr(ENGINE, "fill_end", None) is not None or ENGINE.filling else []),
                                 "one_moved": (ENGINE.one_moved[1] if time.perf_counter() - ENGINE.one_moved[0] < 6 else None) if getattr(ENGINE, "one_moved", None) else None,
                                 "waiting": ENGINE.state["mode"] if ENGINE.waiting else None,
                                 "house": (getattr(ENGINE, "house", None) or {}).get("kind"),
                                 "wifi": DRIVER.health() if n % 40 == 0 and hasattr(DRIVER, "health") else None,
                                 "ny": {"clock": time.strftime("%H:%M:%S"), "preview": bool(getattr(ENGINE, "ny_preview", None)),
                                        "left": int((ENGINE.state.get("newyear") or {}).get("at", 0) - time.time()) if ENGINE.state.get("newyear") else None},
                                 "follow_me": FOLLOW_ME.state(),
                                 "house_landed": (lambda h: h[0] if h and time.perf_counter() - h[1] < 120 else None)(getattr(ENGINE, "house_last", None)),
                                 "groove": groove_now(),
                                 "vac_clock": ENGINE.vac_prev["clock"].strftime("%a %H:%M") if ENGINE.vac_prev and "clock" in ENGINE.vac_prev else None,
                                 "setpos": ({"t": round(ENGINE.set_pos(time.perf_counter()), 3), "playing": bool(ENGINE.set.get("playing"))}
                                            if getattr(ENGINE, "set", None) else None),
                                 "beat": round(ENGINE.beat_now(), 3), "hearing": round(DET.cand, 1) if getattr(DET, "cand", None) else None, "tapinfo": (lambda ti: {"n": ti["n"], "bpm": ti["bpm"], "one": ti.get("one", False)} if ti and time.perf_counter() - ti["t"] < 5 else None)(getattr(ENGINE, "tap_info", None)),
                                 "sync": {"on": True, "ms": get_delay(), "max": delay_max(), "step": getattr(ENGINE, "sync_step", 40), "div": getattr(ENGINE, "sync_div", 1.0)} if getattr(ENGINE, "sync_on", False) else None,
                                 "arr": ({"i": ENGINE.arr_pos, "left": ENGINE.arr_start + 4 * max(1, int(ENGINE.state["rave"]["arrange"]["steps"][ENGINE.arr_pos].get("bars", 16))) - ENGINE.beat_now()}
                                         if getattr(ENGINE, "arr_pos", None) is not None and ENGINE.arr_pos < len(ENGINE.state["rave"].get("arrange", {}).get("steps", [])) else None)}))
        except Exception as ex:                         # one bad value must never stop the lights for good
            n += 1
            loop_error("show loop", ex)
        if _dirty["t"] and time.perf_counter() - _dirty["t"] > 1 and not ENGINE.vac_prev:   # a preview's state is temporary
            try:
                save_state()
                _dirty["t"] = 0
            except Exception as ex:                     # disk full, file held by a virus scanner: try again in 10 s
                _dirty["t"] = time.perf_counter() + 9
                loop_error("save", ex)
        line = ENGINE.to_next_line()
        await nap(1 / FPS if line is None else min(1 / FPS, line + 0.001))     # a hit is drawn right on its beat line


def find_window_browser():
    """Edge (on every Windows PC) or Chrome, to show STROBOCOP as its own app window."""
    cands = []
    for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        root = os.environ.get(env)
        if root:
            cands += [Path(root) / "Microsoft/Edge/Application/msedge.exe",
                      Path(root) / "Google/Chrome/Application/chrome.exe"]
    return next((str(p) for p in cands if p.exists()), None)


def open_window():
    """Own window, like an installed program: no tabs, no address bar. Closing it only closes the window:
    STROBOCOP keeps running in the background (SUNDOWN), the tray icon opens it again or quits."""
    # own address name: Edge groups --app windows in the taskbar by host, so 127.0.0.1 windows of KP's other apps
    # (Crate Boy) landed under STROBOCOP's icon. *.localhost always means this PC (no DNS, no network).
    url = f"http://strobocop.localhost:{PORT}/"
    exe = find_window_browser()
    if not exe:
        webbrowser.open(url)
        return
    prof = DATA / "window"
    subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={prof}", "--window-size=1440,960",
                      "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
                      "--autoplay-policy=no-user-gesture-required"])


def start_tray():
    """Icon next to the clock: OPEN brings the window back, QUIT stops STROBOCOP (lamps stay as they are)."""
    if sys.platform != "win32":
        return
    try:
        import pystray
        from PIL import Image
    except Exception as ex:
        print("no tray icon:", ex)
        return

    def quit_all(icon, _item):
        icon.stop()
        lp = MAIN_LOOP.get("loop")
        if lp:
            lp.call_soon_threadsafe(lambda: asyncio.ensure_future(fade_and_exit()))
        else:
            os._exit(0)
    try:
        img = Image.open(APP / "static" / "icon-192.png")
        icon = pystray.Icon("STROBOCOP", img, "STROBOCOP",
                            menu=pystray.Menu(pystray.MenuItem("Open STROBOCOP", lambda i, it: open_window(), default=True),
                                              pystray.MenuItem("Quit", quit_all)))
        threading.Thread(target=icon.run, daemon=True).start()
    except Exception as ex:
        print("no tray icon:", ex)


STARTUP_FILE = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/STROBOCOP.vbs"


def sync_autostart():
    """START WITH WINDOWS (default on): STROBOCOP starts hidden at login, so SUNDOWN runs every evening
    without opening anything. Off: the startup entry is removed."""
    if sys.platform != "win32" or not os.environ.get("APPDATA"):
        return
    on = ENGINE.state.setdefault("app", {}).get("autostart", True)
    bat = (APP.parent / "Strobocop.bat").resolve()
    try:
        if on and bat.exists():
            body = f'CreateObject("WScript.Shell").Run """{bat}"" --background", 0, False\r\n'
            if not STARTUP_FILE.exists() or STARTUP_FILE.read_text(encoding="utf-8", errors="ignore") != body:
                STARTUP_FILE.write_text(body, encoding="utf-8")
        elif not on and STARTUP_FILE.exists():
            STARTUP_FILE.unlink()
    except Exception as ex:
        print("autostart:", ex)


BOARD = {"has": False, "t": 0.0, "lock": asyncio.Lock(), "fp": None, "busy": False, "ip": None, "seen": -1e9, "out": None}      # somebody took the lamps over on the phone page of device/player.py


def free():
    """HAND TO WIZ: neither this PC nor the M5Stack sends the lamps anything until somebody takes them back."""
    return bool((ENGINE.state.get("wiz") or [0])[0])


def tell_free():
    """The newer of the two wins, so a hand-over made on the M5Stack's page while this PC was off holds here too."""
    on, t = ENGINE.state.get("wiz") or (0, 0)
    try:
        key = json.loads((DATA / "device.json").read_text())["key"]
    except (OSError, ValueError, KeyError):
        return
    if BOARD["out"] and t:
        for ip in filter(None, ("255.255.255.255", BOARD["ip"])):
            try:
                BOARD["out"].sendto(f"wiz {on} {t} {key}".encode(), (ip, 38777))
            except OSError:
                pass


async def set_free(on, t=None):
    async with BOARD["lock"]:
        was, old = ENGINE.state.get("wiz") or (0, 0)
        ENGINE.state["wiz"] = [int(on), t or max(int(time.time()), old + 1)]
        _dirty["t"] = time.perf_counter()
        if bool(on) != bool(was) and not BOARD["has"]:
            if not on:
                BOOT["t"] = time.perf_counter() - BOOT_HOLD + 0.7
            await (DRIVER.stop() if on else DRIVER.start())
            logt("the lamps were handed to the WiZ app" if on else "the lamps were taken back from the WiZ app")
    tell_free()


async def board_turn(has):
    """Gives the lamps to the stand-alone device, or takes them back."""
    async with BOARD["lock"]:
        BOARD["t"] = time.perf_counter()
        if has != BOARD["has"]:
            BOARD["has"] = has
            if not has:
                BOOT["t"] = time.perf_counter() - BOOT_HOLD + 0.7      # a moment to read what they show, then glide
            if not free():
                await (DRIVER.stop() if has else DRIVER.start())
            logt("the lamps went to the M5Stack" if has else "the lamps are back on the PC")


def board_tonight():
    """What the device must know about a bedtime moved for tonight: its evenings were worked out long before."""
    from device import export
    try:
        key = json.loads((DATA / "device.json").read_text())["key"]
    except (OSError, ValueError, KeyError):
        return b""                             # the device ignores it
    return " ".join(map(str, ("tonight", key, *export.tonight(ENGINE.state["sleep"], time.time())))).encode()


async def board_update(ip):
    """A new version, new lamps or a changed SUNDOWN go to the stand-alone device over Wi-Fi: once nothing has changed
    for a minute, and never during a show."""
    from device import update
    if BOARD["busy"] or BOARD["has"] or ENGINE.state["mode"] == "rave" or ENGINE.set_playing():
        return
    BOARD["busy"] = True
    try:
        fx, st = copy.deepcopy(CFG["fixtures"]), copy.deepcopy({k: ENGINE.state.get(k) for k in ("sleep", "vacation")})
        secret = json.loads((DATA / "device.json").read_text()).get("secret")
        fp, before = await asyncio.to_thread(update.fingerprint, fx, st), BOARD["fp"]
        BOARD["fp"] = fp
        if secret and fp == before and await asyncio.to_thread(update.push, f"http://{ip}", secret, fx, st):
            logt("the M5Stack got the newest version, lamps and evenings")
    except Exception as ex:                         # tried again in a minute
        print(f"M5Stack update: {type(ex).__name__}: {ex}")
    finally:
        BOARD["busy"] = False


class BoardEar(asyncio.DatagramProtocol):
    """The device says "take <key>" every 10 s while it wants the lamps, and "back <key>" when it returns them,
    and "here <key>" every minute while the PC has them."""
    def connection_made(self, transport):
        self.out = BOARD["out"] = transport
        try:
            transport.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        except (AttributeError, OSError):
            pass

    def datagram_received(self, data, addr):
        try:
            key = json.loads((DATA / "device.json").read_text())["key"].encode()
        except (OSError, ValueError, KeyError):
            return
        if data in (b"here " + key, b"take " + key, b"grab " + key, b"back " + key):
            BOARD["ip"], BOARD["seen"] = addr[0], time.perf_counter()
        if data == b"here " + key:
            self.out.sendto(board_tonight(), addr)
            asyncio.ensure_future(board_update(addr[0]))
        if data.startswith(b"wiz ") and data.endswith(b" " + key):       # handed over or taken back on its page
            try:
                on, t = map(int, data.split()[1:3])
            except ValueError:
                return
            BOARD["ip"], BOARD["seen"] = addr[0], time.perf_counter()
            if t > (ENGINE.state.get("wiz") or (0, 0))[1]:
                asyncio.ensure_future(set_free(on, t))
        if data.startswith(b"bed ") and data.endswith(b" " + key):       # bedtime moved for tonight on the phone page
            from device import export
            try:
                a, b, c, d = map(int, data.split()[1:-1])
            except ValueError:
                return
            export.moved_there(ENGINE.state["sleep"], time.time(), a, b, c, d)
            _dirty["t"] = time.perf_counter()
            self.out.sendto(board_tonight(), addr)
            asyncio.ensure_future(broadcast({"type": "state", "state": ENGINE.state}))
        if data.startswith(b"grab"):
            BOARD.pop("mine", None)                        # a new tap on the phone beats an older one here
        if data in (b"take " + key, b"grab " + key, b"back " + key):
            asyncio.ensure_future(self.answer(not data.startswith(b"back"), addr))

    async def answer(self, has, addr):
        if free():
            return
        if has and time.perf_counter() < BOARD.get("mine", 0):    # just taken back on the PC: tell it so until it has heard it
            self.out.sendto(b"mine", addr)
            return
        st = ENGINE.state
        sundown = st.get("mode") == "mood" and st["sleep"].get("auto")
        await board_turn(has)
        if has:
            self.out.sendto(board_tonight(), addr)
            self.out.sendto(b"yours" if sundown else b"yours keep", addr)


async def board_back():
    """A tap in STROBOCOP: the lamps come back to the PC."""
    BOARD["mine"] = time.perf_counter() + 30
    if BOARD["out"] and BOARD["ip"]:
        BOARD["out"].sendto(b"mine", (BOARD["ip"], 38777))
    await board_turn(False)


LIGHT_OPS = {"quick", "cook", "house", "hit", "follow_me", "go", "rot_go", "arr_go", "bed_now", "bed_shift", "preset", "sync", "vacation", "vac_preview", "set_cmd", "board_back", "newyear"}
LIGHT_PATHS = {"mode", "direct", "rave", "mood", "sleep", "power", "lamp_off", "blackout", "vacation", "master", "boost", "home_scene", "work",
               "room_level", "room_hold", "set_rooms", "scene_evening", "move_amount"}


async def device_hello():
    """Tells the stand-alone device (device/player.py) that the PC has the lamps now; it steps back until this stops."""
    from drivers.wiz import lan_broadcasts, lan_socket

    def say():
        try:
            with lan_socket() as so:
                for bc in lan_broadcasts():
                    so.sendto(b"strobocop", (bc, 38777))
                if BOARD["ip"]:                    # and to it alone: Wi-Fi often loses broadcasts
                    so.sendto(b"strobocop", (BOARD["ip"], 38777))
        except OSError:
            pass                                   # no network right now
    try:
        await asyncio.get_running_loop().create_datagram_endpoint(BoardEar, local_addr=("0.0.0.0", 38778))
    except OSError as ex:
        print("the M5Stack can't take over:", ex)
    while True:
        if BOARD["has"] and time.perf_counter() - BOARD["t"] > 60:
            await board_turn(False)                # it went silent (unplugged?): never leave the lamps to nobody
        tell_free()
        if not BOARD["has"]:
            await asyncio.to_thread(say)           # looking up the network must not hold up a show
        await asyncio.sleep(10)


async def on_start(app):
    if not free():
        await DRIVER.start()
    DET.sensitivity = ENGINE.state.get("audio", {}).get("sensitivity", 50)
    DET.gain_db = float(ENGINE.state.get("audio", {}).get("gain", 0))
    if "--no-browser" not in sys.argv and "--background" not in sys.argv:
        asyncio.get_running_loop().call_later(0.5, open_window)
    sync_autostart()
    start_tray()
    if (ENGINE.state.get("vacation") or {}).get("on"):
        E.vacation.keep_awake(True)
    MAIN_LOOP["loop"] = asyncio.get_running_loop()
    app["loop"] = asyncio.create_task(show_loop(app))
    if DRIVER.name != "sim":
        app["device"] = asyncio.create_task(device_hello())


async def on_stop(app):
    app["loop"].cancel()
    AUDIO.stop()
    if not free():
        await DRIVER.stop()


def main():
    stop_old_instance()
    choose_port()
    app = web.Application(middlewares=[no_strangers])
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/api/quit", quit_handler)
    app.router.add_get("/api/version", version_handler)
    app.on_startup.append(on_start)
    app.on_cleanup.append(on_stop)
    app.router.add_get("/icon.svg", icon)
    app.router.add_get("/icon-{size:(192|512)}.png", png_icon)
    app.router.add_get("/manifest.webmanifest", manifest)
    app.router.add_get("/qr.svg", qr)
    app.router.add_get("/q", quick_page)
    app.router.add_get("/walk", walk_page)
    app.router.add_get("/walk/state", walk_state)
    app.router.add_post("/walk/state", walk_state)
    app.router.add_get("/set/audio", set_audio)
    app.router.add_get("/follow", follow)
    print(f"STROBOCOP {VERSION} on port {PORT}, driver={DRIVER.name}")
    print("phone: this PC's home-network addresses (first one goes in the QR code): " + ", ".join(lan_ips()))
    web.run_app(app, host="0.0.0.0", port=PORT, print=None)


if __name__ == "__main__":
    main()
