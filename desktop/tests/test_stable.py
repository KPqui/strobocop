"""Unattended running: python -m pytest desktop/tests   (no lamps needed, uses a throw-away copy of the app)"""
import asyncio
import datetime
import json
import math
import shutil
import socket
import re
import sys
import time
from pathlib import Path

import pytest
from aiohttp import ClientSession
from aiohttp.test_utils import TestServer

APP = Path(__file__).resolve().parents[1] / "app"
FX = [{"id": i, "room": r} for i, r in (("m1", "music"), ("m2", "music"), ("m3", "music"), ("m4", "music"),
                                        ("k1", "kitchen"), ("k2", "kitchen"), ("c1", "corridor"), ("c2", "corridor"))]
SUNSET = 15.93
LOCAL = ("server", "engine", "vacation", "drivers", "newyear", "phrase", "choreo", "setshow", "audio", "effects",
         "psy", "directors", "groove", "album", "albumshow")


@pytest.fixture
def start(tmp_path, monkeypatch):
    """start(state) = the server module as after a restart with this state.json (dict, or raw text)."""
    shutil.copytree(APP, tmp_path / "app", ignore=shutil.ignore_patterns(".venv", "__pycache__"))
    data = tmp_path / "DATA"
    data.mkdir()
    monkeypatch.setattr(sys, "path", [str(tmp_path / "app")] + sys.path)

    def go(state=None):
        if state is not None:
            (data / "state.json").write_text(state if isinstance(state, str) else json.dumps(state))
        for m in list(sys.modules):
            if m.split(".")[0] in LOCAL:
                del sys.modules[m]
        out, err = sys.stdout, sys.stderr
        try:
            import server
        finally:
            sys.stdout, sys.stderr = out, err
        server.data = data
        return server
    yield go
    for m in list(sys.modules):
        if m.split(".")[0] in LOCAL:
            del sys.modules[m]


# ---- vacation -------------------------------------------------------------
def evenings(start, lively=2, fx=FX, n=30, sunset=SUNSET, first=datetime.date(2027, 1, 10)):
    v = start().E.vacation
    for k in range(n):
        yield v.plan(first + datetime.timedelta(days=k), fx, {"lively": lively}, sunset)


@pytest.mark.parametrize("lively", [1, 2, 3])
def test_vacation_changes_but_stays_calm(start, lively):
    seen = set()
    for ev in evenings(start, lively):
        seen.add(tuple((e["lamp"], round(e["a"], 2)) for e in ev))
        eve = [e for e in ev if e["kind"] in ("ROOM", "DIM", "TV")]
        a, b = min(e["a"] for e in eve), max(e["b"] for e in eve)
        steps = [a + i / 60 for i in range(int((b - a) * 60))]
        lit = [{e["lamp"] for e in eve if e["a"] <= t < e["b"]} for t in steps]
        changes = sum(x != y for x, y in zip(lit, lit[1:]))
        assert changes >= 6                                            # something visibly happens
        assert changes / (b - a) <= 9                                  # but it is no light show
        assert sum(len(x) == len(FX) for x in lit) / len(lit) < 0.2    # not simply "everything on"
        for room in ("music", "kitchen", "corridor")[lively == 1:]:     # QUIET may leave one light on all evening
            ids = {f["id"] for f in FX if f["room"] == room}
            assert any(not (x & ids) for x in lit), room + " is never off"
        for lid in {e["lamp"] for e in ev}:                            # no lamp blinks, no overlaps
            mine = sorted((e for e in ev if e["lamp"] == lid), key=lambda e: e["a"])
            assert all(e["b"] - e["a"] >= 0.033 for e in mine)
            for x, y in zip(mine, mine[1:]):
                gap = y["a"] - x["b"]
                assert abs(gap) < 1e-9 or gap >= 0.033
    assert len(seen) == 30                                             # every day differs


def test_vacation_other_flats_and_summer(start):
    one_room = [{"id": "a"}, {"id": "b"}]
    for fx in (one_room, one_room[:1], [{"id": "x", "room": "bedroom"}, {"id": "y", "room": "kitchen"}]):
        for sunset in (SUNSET, 21.55):
            for ev in evenings(start, fx=fx, sunset=sunset, first=datetime.date(2027, 6, 15)):
                assert ev and all(e["b"] > e["a"] for e in ev)
    assert start().E.vacation.plan(datetime.date(2027, 6, 15), [], {}, 21) == []


def test_tv_never_flashes(start):
    tv = start().E.vacation.tv_light
    vals = [tv(1000 + i / 40)[2] for i in range(40 * 120)]
    assert max(abs(a - b) for a, b in zip(vals, vals[1:])) < 6         # of 255, per 1/40 s


def test_vacation_lights_after_all_off(start):
    s = start({"vacation": {"on": True}, "power": False, "lamp_off": [], "work": {"ids": ["desk"]}})
    assert s.ENGINE.lightable() and s.ENGINE.state["work"]["ids"] == []        # power cut while all was off
    s.ENGINE.state["power"] = False                                            # ALL OFF on the way out
    s.fallback_check()
    assert not s.ENGINE.lightable()
    s.FB["dark"] -= s.VAC_DARK_S + 1
    s.fallback_check()
    assert s.ENGINE.lightable()


def test_preview_runs_and_gives_everything_back(start):
    s = start({"mode": "mood", "power": False, "lamp_off": ["desk"], "work": {"ids": ["shelf"], "level": 100, "kelvin": 3600}})
    s.ENGINE.vac_preview()
    lit = 0
    for k in range(60):
        s.ENGINE.vac_prev["t0"] = time.perf_counter() - 1.4 * k
        lit += any(max(c) > 20 for c in s.ENGINE._vacation().values())
    assert lit > 40
    s.ENGINE.vac_prev["t0"] = -1e9
    s.ENGINE.frame()
    st = s.ENGINE.state
    assert s.ENGINE.vac_prev is None
    assert (st["power"], st["lamp_off"], st["work"]["ids"]) == (False, ["desk"], ["shelf"])


# ---- fallback and restart --------------------------------------------------
def break_and_wait(s, monkeypatch):
    s.safe_frame()
    evening = time.struct_time((2027, 1, 13, 19, 0, 0, 2, 13, 0), {"tm_gmtoff": 3600, "tm_zone": "CET"})
    monkeypatch.setattr(s.time, "localtime", lambda *a: evening if not a else time.gmtime(*a))
    s.ENGINE.frame = lambda *a: 1 / 0
    first = s.safe_frame()
    s.SAFE["since"] -= s.SAFE_S + 1 + s.ENGINE.MELT_S       # held, then glided over
    return first, s.safe_frame()


@pytest.mark.parametrize("state", [{"mode": "direct"}, {"mode": "mood"}, {"mode": "mood", "vacation": {"on": True}}])
def test_error_falls_back_to_sundown_light(start, monkeypatch, state):
    s = start(state)
    _, later = break_and_wait(s, monkeypatch)
    assert s.ENGINE.state["mode"] == "mood"
    assert all(c[0] > 60 and c[0] > c[1] > c[2] for c in later.values())        # warm evening light, not stuck


def test_one_failing_lamp_type_keeps_the_other(start):
    s = start()
    got = []

    class D:
        def __init__(self, i, bad):
            self.bulbs, self.bad, self.name = {i: 1}, bad, i

        async def start(self):
            if self.bad:
                raise OSError("no radio")

        async def send(self, frame, **kw):
            if self.bad:
                raise OSError("no radio")
            got.append(frame)
    m = sys.modules["drivers"].MultiDriver([D("a", True), D("b", False)])
    asyncio.run(m.start())
    with pytest.raises(OSError):
        asyncio.run(m.send({"a": 1, "b": 2}))
    assert got == [{"b": 2}]


def test_restart_is_sensible(start):
    s = start({"mode": "rave", "blackout": True, "vacation": {"on": True, "lively": 3}})
    assert s.ENGINE.state["mode"] == "mood" and not s.ENGINE.state["blackout"] and not s.ENGINE.waiting
    assert s.ENGINE.state["vacation"] == {"on": True, "lively": 3}


def test_asleep_from_last_night_ends_after_power_cut(start):
    s = start({"mode": "mood", "sleep": dict(start().E.default_state()["sleep"], auto=True, asleep=True, done=True, day="2027-01-12")})
    now = time.struct_time((2027, 1, 13, 19, 0, 0, 2, 13, 0), {"tm_gmtoff": 3600, "tm_zone": "CET"})
    assert max(max(c) for c in s.ENGINE._sleep(now)[1].values()) > 60


def test_damaged_settings_use_last_good_copy(start):
    start({"mode": "mood", "master": 42, "master_global": True})
    assert start("\0" * 300).ENGINE.state["master"] == 42
    s = start('{"mode": "di')
    assert s.ENGINE.state["master"] == 42 and (s.data / "state.damaged.json").exists()
    (s.data / "fixtures.json").write_text("")
    assert len(start().CFG["fixtures"]) == 5
    (s.data / "key.txt").write_text("")
    assert len(start().KEY) > 6


def test_vacation_survives_damage(start):
    s = start({"mode": "mood"})
    s.ENGINE.state["vacation"] = {"on": True}
    s.save_state()
    assert start("\0" * 300).ENGINE.state["vacation"]["on"]                      # settings file destroyed right after
    s = start({"mode": "mood", "vacation": {"on": True}, "sleep": {"stops": [{"at": 0}]}})
    assert s.ENGINE.state["vacation"]["on"] and len(s.ENGINE.state["sleep"]["stops"]) > 2


def test_unwritable_copy_is_not_damage(start, monkeypatch):
    s = start({"master": 42, "master_global": True})
    (s.data / "state.json.bak").unlink()
    (s.data / "state.json.bak").mkdir()                    # can't be replaced by a file
    assert start({"master": 43, "master_global": True}).ENGINE.state["master"] == 43


def test_old_settings_still_load(start):
    s = start({"mode": "direct", "master": 60, "vacation": {"on": True, "bed_h": 23.0}, "sleep": {"auto": True}})
    assert s.ENGINE.state["mode"] == "direct" and s.safe_frame() and s.SAFE["since"] is None


def test_wiz_finds_bulbs_when_network_comes_up_late(start, monkeypatch):
    """After a power cut the PC can be faster than the router: no socket at first, bulbs reached later."""
    import socket
    start()
    wiz = sys.modules["drivers.wiz"]
    monkeypatch.setattr(wiz, "SILENT_S", 0.1)
    real, tries, got = wiz.lan_socket, [], []

    def late():
        tries.append(1)
        if len(tries) == 1:
            raise OSError("no network")
        return real()

    class Bulb(asyncio.DatagramProtocol):
        def connection_made(self, tr):
            self.tr = tr

        def datagram_received(self, data, addr):
            m = json.loads(data)
            got.append(m)
            self.tr.sendto(json.dumps({"method": m["method"], "result": {"mac": "aabb", "state": False}}).encode(), addr)

    async def run():
        loop = asyncio.get_running_loop()
        tr, _ = await loop.create_datagram_endpoint(Bulb, local_addr=("127.0.0.1", 0))
        monkeypatch.setattr(wiz, "PORT", tr.get_extra_info("sockname")[1])
        monkeypatch.setattr(wiz, "lan_socket", late)
        monkeypatch.setattr(wiz, "lan_ip", lambda: "127.0.0.1")
        d = wiz.WizDriver([{"id": "a", "mac": "aabb", "ip": "127.0.0.1"}])
        await d.start()
        for _ in range(100):
            await d.send({"a": (255, 160, 80)})
            await asyncio.sleep(0.05)
            if any(m["method"] == "setPilot" for m in got):
                break
        await d.stop()
        tr.close()
        return d.status["a"]
    assert asyncio.run(run()).startswith("online")
    assert len(tries) >= 2 and any(m["method"] == "setPilot" and m["params"]["state"] for m in got)


# ---- one MASTER over everything ----------------------------------------------
EVENING = time.struct_time((2027, 1, 13, 19, 0, 0, 2, 13, 0), {"tm_gmtoff": 3600, "tm_zone": "CET"})


def setup_mode(s, mode):
    e, st = s.ENGINE, s.ENGINE.state
    if mode == "scene":
        st["mode"], st["direct"]["assign"] = "direct", {f["id"]: {"type": "white", "kelvin": 4500, "intensity": 100} for f in e.fixtures}
    elif mode == "sundown":
        st["mode"], st["sleep"]["bedtime"] = "mood", "23:59"
    elif mode in ("show", "freeze", "hold", "white hit"):
        st["mode"] = "rave"
        st["rave"]["layers"] = [dict(s.FXE.layer(), form="HOLD", group="ALL")]
        if mode == "freeze":
            e.frozen = {f["id"]: (200, 100, 50) for f in e.fixtures}
        if mode == "hold":
            e.hold_mode, e.hold = "rave", {f["id"]: (200, 100, 50) for f in e.fixtures}
        if mode == "white hit":
            e.flash_until = time.perf_counter() + 100
    elif mode == "work light":
        st["mode"], st["work"]["ids"] = "mood", [f["id"] for f in e.fixtures]
        e.wk_env = {f["id"]: 1.0 for f in e.fixtures}
    elif mode == "sleep fade":
        e.fade = (time.perf_counter(), 1000, {f["id"]: (200, 100, 50) for f in e.fixtures})
    elif mode == "quick light":
        st["mode"] = "mood"
        e.quick_on([f["id"] for f in e.fixtures], "light", 600)
        for q in e.quick.values():
            q["t0"] -= 10
    elif mode == "set":
        class Show:
            groove = None

            def render(self, t, b, bpm, lamps, **kw):
                return {fid: (0.8, (255, 100, 50)) for fid, _, _ in lamps}
        st["mode"] = "rave"
        ch = s.choreo.Choreo.__new__(s.choreo.Choreo)
        ch.story_name = "NIGHT DRIVE"
        e.set = {"choreo": ch, "show": Show(), "t": 1.0, "t_at": time.perf_counter(), "playing": True, "night": {"id": "x"}, "t_light": 1.0}
        e._set_mode = lambda now: (1.0, 1.0)


@pytest.mark.parametrize("mode", ["scene", "sundown", "show", "freeze", "hold", "white hit", "work light", "sleep fade",
                                  "quick light", "set"])
def test_master_dims_every_mode(start, monkeypatch, mode):
    s = start()
    now = time.perf_counter()
    monkeypatch.setattr(s.time, "perf_counter", lambda: now)
    setup_mode(s, mode)
    res = {}
    for m in (100, 50, 10):
        s.ENGINE.state["master"] = m
        res[m] = max(max(c) for c in s.ENGINE.frame(EVENING).values())
    assert res[100] > 40
    assert res[50] == pytest.approx(res[100] * 0.5, rel=0.02) and res[10] == pytest.approx(res[100] * 0.1, rel=0.02)


def test_low_master_never_darkens_vacation_or_fallback(start, monkeypatch):
    s = start({"master": 1, "master_global": True, "vacation": {"on": True}})
    assert s.ENGINE.state["master"] == 1 and s.ENGINE.level() == 0.4          # kept after a restart, vacation lit anyway
    s.ENGINE.state["vacation"]["on"] = False
    assert s.ENGINE.level() == 0.01
    s.hand_back("mood", "test")
    assert s.ENGINE.state["master"] == 40
    s.ENGINE.state.update(master=1, mode="mood")
    _, later = break_and_wait(s, monkeypatch)
    assert all(c[0] > 40 for c in later.values())
    s.ENGINE.state["master"] = "broken"
    assert s.ENGINE.level() == 1


def test_master_and_off_or_glow(start):
    s = start({"master": 1, "master_global": True, "mode": "mood", "power": False})
    s.ENGINE.pw_env = {f["id"]: 0.0 for f in s.ENGINE.fixtures}
    assert all(max(c) == 0 for c in s.ENGINE.frame().values())
    s.ENGINE.quick_on([s.ENGINE.fixtures[0]["id"]], "glow", 90)
    s.ENGINE.quick[s.ENGINE.fixtures[0]["id"]]["t0"] -= 5
    assert max(s.ENGINE.frame()[s.ENGINE.fixtures[0]["id"]]) == pytest.approx(20)


def test_old_separate_masters_become_one(start):
    s = start({"mode": "mood", "master": 7, "rave": {"master": 3, "bpm": 130.0}, "set": {"master": 0.1, "root": "x"}})
    st = s.ENGINE.state
    assert st["master"] == 100 and "master" not in st["rave"] and st["set"] == {"root": "x"} and st["rave"]["bpm"] == 130.0


def test_a_website_in_the_browser_gets_nothing(start):
    from aiohttp import web
    from aiohttp.test_utils import make_mocked_request
    server = start()

    async def ok(request):
        return web.Response(text="in")

    def gets_in(path="/ws", ip="127.0.0.1", **h):
        r = make_mocked_request("GET", path, headers={k.replace("_", "-"): v for k, v in h.items()}).clone(remote=ip)
        try:
            return asyncio.run(server.no_strangers(r, ok)).status == 200
        except web.HTTPForbidden:
            return False
    for host in ("127.0.0.1:8848", "strobocop.localhost:8848", "localhost:8848", "[::1]:8848"):
        assert gets_in(Host=host) and gets_in(Host=host, Origin="http://" + host, Sec_Fetch_Site="same-origin")
        assert not gets_in(Host=host, Origin="https://evil.example") and not gets_in(Host=host, Origin="null")
        assert not gets_in("/q", Host=host, Sec_Fetch_Site="cross-site", Sec_Fetch_Dest="image")
        assert not gets_in("/", Host=host, Sec_Fetch_Site="cross-site", Sec_Fetch_Dest="iframe")
        assert gets_in("/", Host=host, Sec_Fetch_Site="cross-site", Sec_Fetch_Dest="document")          # a plain link to it
    assert not gets_in(Host="evil.example:8848", Origin="http://evil.example:8848")
    assert gets_in(ip="10.0.0.5", Host="10.0.0.2:8848", Origin="http://10.0.0.2:8848")                  # a phone (it needs the key)
    assert not gets_in(ip="10.0.0.5", Host="10.0.0.2:8848", Origin="https://evil.example")


def test_phones_open_the_page_that_works_without_the_pc(start):
    from aiohttp import web
    from aiohttp.test_utils import make_mocked_request
    server = start()
    (server.DATA / "device.json").write_text('{"key": "BK"}')

    def opens(query, remote="10.0.0.5"):
        r = make_mocked_request("GET", "/?" + query).clone(remote=remote)
        try:
            return asyncio.run(server.index(r)).status
        except web.HTTPFound as ex:
            return ex.location
    k = "k=" + server.KEY
    assert opens(k) == 200 and "#pc=" not in server.phone_link()              # no M5Stack: as ever
    server.BOARD.update(ip="10.0.0.9", seen=time.perf_counter())
    assert str(opens(k)).startswith("http://10.0.0.9/?k=BK#pc=http")
    assert opens(k + "&all=1") == 200 and opens(k, "127.0.0.1") == 200 and opens("k=WRONG") == 403
    server.BOARD["seen"] -= 200                                               # gone: nobody is sent to a dead page
    assert opens(k) == 200


def test_taking_turns_with_the_m5stack(start, monkeypatch):
    server = start()
    (server.data / "device.json").write_text('{"key": "KEY"}')
    log = []

    class Driver:
        name = "x"

        async def start(self):
            log.append("start")

        async def stop(self):
            log.append("stop")

    class Out:
        def sendto(self, data, addr):
            (moved if data.startswith(b"tonight KEY ") else log).append(data)
    moved = []
    monkeypatch.setattr(server, "DRIVER", Driver())

    async def go():
        ear = server.BoardEar()
        ear.connection_made(Out())

        async def hears(x):
            ear.datagram_received(x, ("10.0.0.9", 38777))
            await asyncio.sleep(0.05)
        await hears(b"take WRONG")
        await hears(b"take ")
        assert log == [] and not server.BOARD["has"]
        await hears(b"take KEY")
        await hears(b"take KEY")                                    # it repeats itself: only the answer again
        assert log == ["stop", b"yours keep", b"yours keep"] and server.BOARD["has"]
        await hears(b"back KEY")
        assert log[3:] == ["start"] and not server.BOARD["has"]
        await hears(b"take KEY")
        server.BOARD["t"] -= 61                                     # it went silent: the PC takes the lamps back
        monkeypatch.setattr("drivers.wiz.lan_broadcasts", lambda: [])
        t = asyncio.create_task(server.device_hello())
        await asyncio.sleep(0.2)
        t.cancel()
        assert log[4:] == ["stop", b"yours keep", "start"] and not server.BOARD["has"]
        server.BOARD["mine"] = time.perf_counter() + 30                # taken back on the PC: it is told so
        await hears(b"take KEY")
        await hears(b"take KEY")                                    # the first answer got lost
        assert log[7:] == [b"mine", b"mine"] and not server.BOARD["has"]
        server.BOARD["mine"] = 0
        await hears(b"take KEY")
        assert server.BOARD["has"]
        server.BOARD["out"] = ear.out                               # device_hello above opened a real one
        await server.board_back()
        assert log[-2:] == [b"mine", "start"]
        await hears(b"grab KEY")                                    # a new tap on the phone counts at once
        assert server.BOARD["has"] and log[-2:] == ["stop", b"yours keep"]
        await server.board_turn(False)
        server.ENGINE.state["mode"], server.ENGINE.state["sleep"]["auto"] = "mood", True
        await hears(b"grab KEY")
        assert log[-1] == b"yours"                                  # it was SUNDOWN: the other rooms go on with it
        assert moved[-1] == b"tonight KEY 0 0 0 0"
        server.ENGINE.bed_shift(60)                                 # a bedtime moved for tonight is told before it takes over
        await hears(b"grab KEY")
        assert moved[-1] != b"tonight KEY 0 0 0 0"
        x = moved[-1].split()[2:]
        await hears(b"bed 0 0 0 0 KEY")                             # moved back on the phone page, and moved again
        assert moved[-1] == b"tonight KEY 0 0 0 0" and "tonight" not in server.ENGINE.state["sleep"]
        for bad in (b"bed " + b" ".join(x) + b" WRONG", b"bed 1 2 KEY", b"bed a b c d KEY"):
            await hears(bad)
        assert "tonight" not in server.ENGINE.state["sleep"]
        await hears(b"bed " + b" ".join(x) + b" KEY")
        assert server.ENGINE.state["sleep"]["tonight"]
    asyncio.run(go())


def test_new_lamp_calibration_reaches_the_m5stack(start):
    fx = [{"id": "a", "room": "music", "module": "M", "gain": [100, 50, 100]}, {"id": "n", "room": "bedroom", "module": "M"},
          {"id": "o", "room": "bedroom", "module": "OTHER"}]
    data = start().data
    (data / "fixtures.json").write_text(json.dumps({"driver": "sim", "fixtures": fx, "groups": {}}))
    for _ in range(2):                                              # and a second start changes nothing more
        start()
        cfg = json.loads((data / "fixtures.json").read_text())
        assert [f.get("gain") for f in cfg["fixtures"]] == [[100, 50, 100], [100, 50, 100], None]
        assert sorted(g["name"] for g in cfg["groups"].values()) == ["BEDROOM", "MUSIC ROOM"]


def test_m5stack_updates_wait_for_a_quiet_moment(start, monkeypatch):
    server = start()
    from device import update
    (server.data / "device.json").write_text('{"key": "KEY", "secret": "x"}')
    sent = []
    monkeypatch.setattr(update, "push", lambda *a: sent.append(a[0]) or True)
    go = lambda: asyncio.run(server.board_update("10.0.0.9"))
    go()
    assert sent == []                                               # first look: maybe a slider is still moving
    go()
    assert sent == ["http://10.0.0.9"]
    server.ENGINE.state["sleep"]["bedtime"] = "01:15"
    go()
    assert len(sent) == 1
    server.ENGINE.state["mode"] = "rave"
    go()
    assert len(sent) == 1                                           # never during a show
    server.ENGINE.state["mode"] = "direct"
    go()
    assert len(sent) == 2


def test_colour_balance_leaves_daylight_and_moonlight_alone(start):
    E = start().E
    day, moon, warm = E.kelvin_rgb(4500), (61, 91, 255), E.kelvin_rgb(2200)
    g = [100, 50, 100]
    assert E.balance(day, g) == pytest.approx(day) and E.balance(moon, g) == pytest.approx(moon)      # they were purple
    assert E.balance(warm, g) == pytest.approx((warm[0], warm[1] / 2, warm[2]))                       # as it was set by eye
    assert E.balance((0, 0, 0), g) == (0, 0, 0)


def test_sync_check_has_limits(start):
    server = start()
    rv = server.ENGINE.state["rave"]
    rv["bpm"], rv["latency"] = 128.0, 60
    for _ in range(50):
        server.set_delay(server.get_delay() + 40)
    assert server.get_delay() == 234                                # half a beat at 128
    rv["bpm"] = 90.0
    server.set_delay(9999)
    assert server.get_delay() == 250
    server.set_delay(-50)
    assert server.get_delay() == 0


def test_cosy_roulette_lands_on_a_spot(start):
    server = start()
    en = server.ENGINE
    names = [("a", "window left", "music"), ("b", "window right", "music"), ("c", "wall right", "music"), ("d", "bedroom bed", "bedroom"),
             ("e", "bedroom couch", "bedroom"), ("f", "bedroom main", "bedroom"), ("g", "kitchen couch", "kitchen"), ("h", "corridor", "corridor")]
    en.fixtures[:] = [{"id": i, "name": n, "room": r} for i, n, r in names]
    assert [(s[0]) for s in en.cosy_spots()] == [["d"], ["e"], ["g"], ["a", "c"]]
    en.house_result = (["a", "c"], "the music room couch")

    async def go():
        server.house_result()
    asyncio.run(go())
    st = en.state
    assert set(st["lamp_off"]) == {"b", "d", "e", "f", "g", "h"} and st["direct"]["assign"]["a"]["colour"] == "#e6181e"
    en.fixtures[:] = [{"id": "x", "name": "x", "room": "music"}]
    assert en.cosy_spots() == [(["x"], "the music room")]
    en.fixtures[:] = [{"id": str(k), "name": str(k), "room": "music"} for k in range(6)]
    en.off_ids = set()
    en.house_start("SPIN")
    out = en._house({str(k): (9, 9, 9) for k in range(6)})
    assert sum(max(v) == 0 for v in out.values()) >= 4              # one light runs round, the others are really off


def test_top_of_the_slider_is_all_the_bulb_can_give(start):
    s = start({"mode": "direct", "master": 100, "master_global": True, "boost": 0})
    from drivers.wiz import pilot
    en = s.ENGINE
    en.fixtures[:] = [{"id": "a", "room": "music", "trim": 50}]
    en.state["direct"]["assign"] = {"a": {"type": "white", "kelvin": 2200, "intensity": 55}}
    light = lambda: (en.frame()["a"], en.boost()[1])
    power = lambda x: (lambda p: p["dimming"] / 100 * sum(p.get(c, 0) for c in "rgbwc"))(pilot(x[0], False, 0.0, x[1]))
    seen = []
    for b in (0, 10, 25, 50, 60, 75, 90, 100):
        en.state["boost"] = b
        seen.append(power(light()))
    assert seen == sorted(seen) and seen[-1] > 4 * seen[0]
    p = pilot(*light()[:1], False, 0.0, light()[1])
    assert p["w"] == p["c"] == 255 and p["dimming"] == 100
    en.state["mode"] = "rave"
    assert en.boost() == (0.0, 0.0)
    en.state["mode"], en.state["vacation"] = "direct", {"on": True}
    assert en.boost() == (0.0, 0.0)
    en.state["vacation"] = {}
    en.state["boost_until"] = time.time() - 1

    async def go():
        s.cook_expire()
    asyncio.run(go())
    assert en.state["boost"] == 0                                   # back to the comfort spot by itself


@pytest.mark.parametrize("board", [True, False])
def test_quitting_hands_the_lamps_over(start, monkeypatch, board):
    import socket
    server = start()
    log = []

    class Driver:
        name = "x"

        async def stop(self):
            log.append("stop")
    ear = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ear.bind(("127.0.0.1", 38777))
    ear.settimeout(1)

    def bye(code):
        raise SystemExit
    monkeypatch.setattr(server, "DRIVER", Driver())
    monkeypatch.setattr(server.os, "_exit", bye)
    if board:
        server.BOARD.update(ip="127.0.0.1", seen=time.perf_counter())
        (server.DATA / "device.json").write_text('{"key": "KEY"}')
    try:
        with pytest.raises(SystemExit):
            asyncio.run(server.fade_and_exit())
        if board:
            assert log == ["stop"] and ear.recv(96).startswith(b"tonight KEY ") and ear.recv(20) == b"bye" and server.ENGINE.state.get("power", True)
        else:
            assert log == []
            with pytest.raises(OSError):
                ear.recv(20)
    finally:
        ear.close()


# ---- old tablets -----------------------------------------------------------
# what Safari got after 15.6
NEWER = r"""AbortSignal\.(?:timeout|any)|\.(?:toSorted|toReversed|toSpliced|roundRect|createConicGradient|showPicker|requestFullscreen|isSubsetOf
|startViewTransition|checkVisibility|setHTML|getOrInsert)\(|(?:Object|Map)\.groupBy|Array\.fromAsync|Promise\.(?:withResolvers|try)\(|URL\.(?:canParse|parse)
|OffscreenCanvas|CompressionStream|requestIdleCallback|navigator\.wakeLock|screen\.orientation|\(\?<[=!]|static\s*\{|popover|@container|@property
|@starting-style|@scope|color-mix\(|light-dark\(|text-wrap|overflow:\s*clip|subgrid|:user-(?:in)?valid|field-sizing|\d(?:cq[wihb]|r?lh)\b|interpolate-size
|anchor-name|\(\s*width\s*[<>]""".replace("\n", "")


def test_pages_run_on_old_tablets():
    """Safari 15.6, the last one for many old tablets. One unknown call can stop a whole page."""
    app = Path(__file__).resolve().parents[1] / "app"
    for name in ("static/index.html", "device/page.html", "motion_probe.py"):
        text = (app / name).read_text(encoding="utf-8")
        assert not [f"{name}:{text.count(chr(10), 0, m.start()) + 1} {m[0]}" for m in re.finditer(NEWER, text)]
    for bad in ("signal:AbortSignal.timeout(8)", "x.toSorted()", "/(?<=a)b/", "@container (", "width:3cqw", "(width<=600px)"):
        assert re.search(NEWER, bad), bad
    assert not re.search(NEWER, "/(?<name>a)/; a.sort(); @media (max-width:560px); c.signal")


def test_the_board_hears_the_pc_without_broadcasts(start, monkeypatch):
    server, ear = start(), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ear.bind(("127.0.0.1", 38777))
    ear.settimeout(2)
    monkeypatch.setattr("drivers.wiz.lan_broadcasts", lambda: [])
    monkeypatch.setattr("drivers.wiz.lan_socket", lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    server.BOARD["ip"] = "127.0.0.1"

    async def go():
        t = asyncio.create_task(server.device_hello())
        await asyncio.sleep(0.3)
        t.cancel()
    asyncio.run(go())
    assert ear.recv(99) == b"strobocop"
    ear.close()


def test_sundown_is_bright_early_and_dark_late(start, monkeypatch):
    s = start({"mode": "mood", "master": 100, "master_global": True, "boost": 0, "sleep": {"auto": True, "bedtime": "00:00"}})
    en, E = s.ENGINE, s.E
    en.fixtures[:] = [{"id": "a", "room": "music", "trim": 40}]
    sl, hours, seen = en.state["sleep"], [16 + k / 12 for k in range(12 * 9)], []
    real = time.localtime
    for h in hours:
        lt = real(time.mktime((2027, 1, 10, 0, round(h * 60), 0, 0, 0, -1)))
        monkeypatch.setattr(E.time, "localtime", lambda t=None, lt=lt: lt if t is None else real(t))
        rgb, inten, phase = E.sundown_level(sl, lt)
        monkeypatch.setattr(en, "_frame", lambda now=None, v=tuple(c * inten / 100 for c in rgb): {"a": v})
        seen.append((h, inten, phase, max(en.frame()["a"]) / 255 * 100, en.boost()[1]))
    at = lambda h: next(x for x in seen if x[0] >= h)
    assert at(19)[3] > 95 and 0.2 < at(19)[4] < 0.3                                         # as bright as MASTER 85 was, still warm
    assert at(23.6)[3] < 10 and at(23.6)[4] == 0 and at(24.7)[3] == 0                       # dark late, as before
    late = [x for x in seen if x[0] > 18]
    assert all(b[3] <= a[3] + 0.5 and a[3] - b[3] < 9 for a, b in zip(late, late[1:]))      # only ever down, no jump in 5 minutes
    en.state["master"] = 50
    lt = real(time.mktime((2027, 1, 10, 19, 0, 0, 0, 0, -1)))
    monkeypatch.setattr(E.time, "localtime", lambda t=None: lt if t is None else real(t))
    monkeypatch.setattr(en, "_frame", lambda now=None: {"a": (0.0, 0.0, 0.0)})
    assert en.frame()["a"] == (0, 0, 0)
    monkeypatch.setattr(en, "_frame", lambda now=None: {"a": tuple(c * 0.68 for c in (255, 176, 99))})
    assert 45 < max(en.frame()["a"]) / 2.55 < 55                                            # MASTER still dims it
    en.state["mode"] = "direct"
    assert en.sundown_now() == 0 and en.boost() == (0.0, 0.0)


def test_light_follows_me_fades_and_leaves_the_rest_alone(start, monkeypatch):
    s = start({"mode": "direct", "master": 100, "master_global": True, "boost": 0})
    en, now = s.ENGINE, [500.0]
    en.fixtures[:] = [{"id": "m", "room": "music"}, {"id": "k", "room": "kitchen"}]
    monkeypatch.setattr(s.E.time, "perf_counter", lambda: now[0])
    frame = {"m": (200.0, 100.0, 50.0), "k": (200.0, 100.0, 50.0)}

    def run(secs):
        out = []
        for _ in range(round(secs * 40)):
            now[0] += 1 / 40
            out.append(en._power(dict(frame))["m"][0])
        return out
    run(1)
    monkeypatch.setattr(s.FOLLOW_ME, "dark", lambda: {"music"})
    s.follow_tick()
    down = run(5.2)
    assert down == sorted(down, reverse=True) and down[40] > 120 and down[-1] == 0 and en.off_ids == {"m"}
    assert en._power(dict(frame))["k"] == frame["k"]
    en.state["vacation"] = {"on": True}                                                     # VACATION is never darkened
    s.follow_tick()
    up = run(5.2)
    assert up == sorted(up) and up[40] > 30 and up[-1] == 200 and not en.fw_env and not en.off_ids


def test_flick_of_the_wall_switch(start, monkeypatch):
    from drivers import wiz
    s = start({"mode": "mood", "sleep": {"auto": True, "bedtime": "00:00"}, "master": 100, "master_global": True})
    en, now = s.ENGINE, [1000.0]
    fx = [{"id": i, "room": r, "mac": "a8bb5000000%d" % n} for n, (i, r) in enumerate((("k1", "kitchen"), ("k2", "kitchen"), ("c", "corridor")))]
    en.fixtures[:] = fx
    monkeypatch.setattr(wiz.time, "perf_counter", lambda: now[0])
    d = wiz.WizDriver(fx)
    d.heard = now[0]

    def answers(secs, *who):
        for _ in range(round(secs * 10)):
            now[0] += 0.1
            for f in fx:
                if f["id"] in who:
                    d.on_reply({"method": "getPilot", "result": {"mac": f["mac"], "state": True}}, "1.1.1." + f["mac"][-1])
    answers(300, "k1", "k2", "c")
    answers(2, "k1", "k2")                                                                  # two seconds of bad Wi-Fi: nothing
    answers(5, "k1", "k2", "c")
    assert d.flipped == []
    answers(5, "k2", "c")
    answers(1, "k1", "k2", "c")
    assert d.flipped == ["k1"]
    d.flipped, b = [], d.bulbs["c"]
    b.sent_p = {"state": False}                                                             # the corridor was told: off
    answers(2, "k1", "k2", "c")                                                             # lit without a silence (WiZ app): no
    assert d.flipped == []
    answers(1.5, "k1", "k2")                                                                # flicked off and on quickly
    answers(1, "k1", "k2", "c")
    assert d.flipped == ["c"]
    d.flipped.clear()
    answers(20)                                                                             # router off, then all come back one by one
    answers(10, "c")
    answers(10, "c", "k1")
    answers(10, "c", "k1", "k2")
    assert d.flipped == []
    monkeypatch.setattr(s, "DRIVER", d)
    monkeypatch.setattr(s.E, "sundown_level", lambda sl, lt: ((200, 16, 0), 5.0, "RUNNING"))
    from drivers import MultiDriver
    monkeypatch.setattr(s, "DRIVER", MultiDriver([type("Other", (), {"bulbs": {}})(), d]))      # beside Bluetooth lamps
    d.flipped.append("k1")
    s.follow_tick()
    assert set(en.quick) == {"k1", "k2"} and en.quick["k1"]["rgb"] == pytest.approx((153, 72, 20.4)) and 298 < en.quick_left()["k1"] <= 300
    en.state["vacation"] = {"on": True}
    en.flick("c")
    assert en.quick["c"]["rgb"] == en.WORK_RGB and en.quick_left()["c"] > 3590
    en.quick.clear()
    en.state["vacation"], en.state["mode"] = {}, "rave"
    en.flick("c")
    assert set(en.quick) == {"c"}                                                           # the emergency light: during a show too


def test_off_means_off_outside_shows(start, monkeypatch):
    """A lamp with KEEP ON, or a room outside the show, was left on a very low red all night."""
    s = start({"mode": "direct", "master": 100, "master_global": True, "boost": 0, "sleep": {"auto": False}})
    en = s.ENGINE
    en.fixtures[:] = [{"id": "m", "room": "music", "keep_on": 25}, {"id": "b", "room": "bedroom", "keep_on": 25}]
    monkeypatch.setattr(en, "_direct", lambda: {"m": (0, 0, 0), "b": (0, 0, 0)})
    en.keep_col = {"m": (1.0, 0.08, 0.0), "b": (1.0, 0.08, 0.0)}                            # the deep red of a late SUNDOWN
    assert en.frame() == {"m": (0, 0, 0), "b": (0, 0, 0)}
    en.state["mode"], en.sundown_w = "rave", 0.0
    assert en._keep_on({"m": (0, 0, 0)})["m"][0] > 60                                       # still holds during a show


def test_rooms_outside_the_show_are_really_off(start):
    s = start({"mode": "rave", "show_rooms": ["music"], "sleep": {"auto": False}})
    en = s.ENGINE
    en.fixtures[:] = [{"id": "m", "room": "music"}, {"id": "b", "room": "bedroom"}]
    en.all_fixtures = en.fixtures
    en.state["mode"], en.hold, en.hold_mode = "rave", None, None          # a show was picked (a start always lands in SUNDOWN)
    en.frame()
    assert en.really_off() >= {"b"} and "m" not in en.really_off()


def test_party_tricks_move_softly_and_end(start, monkeypatch):
    s = start({"mode": "direct", "master": 100, "master_global": True, "boost": 0, "sleep": {"auto": False}})
    en, now = s.ENGINE, [100.0]
    en.fixtures[:] = [{"id": str(i), "room": r} for i, r in enumerate(["music"] * 4 + ["kitchen"] * 3)]
    monkeypatch.setattr(s.E.time, "perf_counter", lambda: now[0])
    base = {f["id"]: (10.0, 10.0, 10.0) for f in en.fixtures}
    for kind in ("HEART", "CHAMPAGNE", "RAID"):
        now[0] = 100.0
        en.house_start(kind)
        frames = []
        for k in range(int(en.HOUSE[kind] * 40)):
            now[0] = 100.0 + k / 40
            en.off_ids = set()
            frames.append(en._house(dict(base)))
        assert all(0 <= c <= 255 for f in frames for v in f.values() for c in v), kind
        step = max(abs(a[i][j] - b[i][j]) for a, b in zip(frames, frames[1:]) for i in base for j in range(3) if kind in ("CHAMPAGNE", "RAID"))  if kind in ("CHAMPAGNE", "RAID") else 0
        assert step < 60, (kind, step)                                                  # melting, never strobing
        assert max(max(v) for f in frames for v in f.values()) > 200, kind
        now[0] = 100.0 + en.HOUSE[kind] + 4
        assert en._house(dict(base)) == base and en.house is None, kind                  # and everything comes back


def test_string_lights_stay_soft(start, monkeypatch):
    s = start({"mode": "direct", "master": 100, "master_global": True, "boost": 0, "sleep": {"auto": False}})
    en, now = s.ENGINE, [50.0]
    en.fixtures[:] = [{"id": str(i), "room": "music"} for i in range(8)]
    monkeypatch.setattr(s.E.time, "perf_counter", lambda: now[0])
    en.state["direct"]["assign"] = {f["id"]: {"type": "white", "kelvin": 2200, "intensity": 60} for f in en.fixtures}
    for motion in ({"type": "TWINKLE", "period": 9, "depth": 75}, {"type": "WANDER", "period": 30, "depth": 80}):
        en.state["direct"]["motion"] = dict(en.state["direct"]["motion"], **motion)
        runs = []
        for k in range(40 * 30):
            now[0] = 50.0 + k / 40
            runs.append([max(en._direct()[f["id"]]) for f in en.fixtures])
        lamp = [r[0] for r in runs]
        assert max(lamp) - min(lamp) > 60 and max(abs(a - b) for a, b in zip(lamp, lamp[1:])) < 8, motion    # moves, gently
        assert len({tuple(r) for r in runs[::200]}) > 3 and min(min(r) for r in runs) > 10                     # never all dark


def test_sparkle_is_one_lamp_at_a_time(start, monkeypatch):
    s = start({"mode": "direct", "master": 100, "master_global": True, "boost": 0, "sleep": {"auto": False}})
    en, now = s.ENGINE, [50.0]
    en.fixtures[:] = [{"id": str(i), "room": "music"} for i in range(12)]
    monkeypatch.setattr(s.E.time, "perf_counter", lambda: now[0])
    en.t0 = 50.0
    en.state["direct"]["assign"] = {f["id"]: {"type": "colour", "colour": "#FF8A20", "intensity": 40} for f in en.fixtures}
    en.state["direct"]["motion"] = dict(en.state["direct"]["motion"], type="SPARKLE", period=2, depth=100)
    flared = []
    for k in range(40 * 40):
        now[0] = 50.0 + k / 40
        up = [i for i, v in en._direct().items() if v[2] > 40]
        assert len(up) <= 1
        if up and (not flared or flared[-1] != up[0]):
            flared.append(up[0])
    assert len(flared) >= 18 and len(set(flared)) >= 8                  # it moves around the flat


def test_a_room_with_its_own_light_keeps_it(start, monkeypatch):
    """A room picked on HOME keeps its scene while the flat changes, flashes, plays tricks or counts down."""
    cosy = {"n": "Cosy", "assign": {"b": {"type": "colour", "colour": "#804000", "intensity": 50}}, "motion": {"type": "STILL"}}
    s = start({"mode": "direct", "master": 100, "master_global": True, "boost": 0, "sleep": {"auto": False},
               "room_hold": {"bedroom": cosy, "kitchen": "broken"}})
    en, now = s.ENGINE, [500.0]
    monkeypatch.setattr(s.E.time, "perf_counter", lambda: now[0])
    en.fixtures[:] = [{"id": "m", "room": "music"}, {"id": "b", "room": "bedroom"}, {"id": "k", "room": "kitchen"}]
    en.state["direct"]["assign"] = {i: {"type": "colour", "colour": "#0000ff", "intensity": 100} for i in "mbk"}

    def run():
        now[0] += 0.1
        return {k: tuple(round(c) for c in v) for k, v in en.frame().items()}
    assert run() == {"m": (0, 0, 255), "b": (64, 32, 0), "k": (0, 0, 255)}          # a broken entry follows the flat
    en.house_start("RAID")
    now[0] += 3
    assert run()["b"] == (64, 32, 0)
    en.house = None
    en.flash_until = now[0] + 5
    assert run()["b"] == (64, 32, 0) and run()["m"] == (255, 255, 255)
    en.flash_until, en.ny_preview = 0, {"t0": now[0], "finale": "fireworks"}
    for _ in range(300):
        assert run()["b"] == (64, 32, 0)
    en.ny_preview = None
    en.state["vacation"] = {"on": True, "lively": 2}
    run()
    assert not en.held                                                                # VACATION runs the whole flat


def test_each_room_runs_the_look_on_its_own_lamps(start, monkeypatch):
    """Music, kitchen and corridor on: every room gets the whole pattern by its own lamps, on one beat."""
    s = start({"mode": "rave", "show_rooms": ["music", "kitchen", "corridor"], "sleep": {"auto": False}})
    en, now = s.ENGINE, [100.0]
    monkeypatch.setattr(s.E.time, "perf_counter", lambda: now[0])
    names = ["wall left", "window left", "window middle", "window right", "wall right", "corridor",
             "kitchen couch left", "kitchen main", "kitchen couch right"]
    en.fixtures[:] = [{"id": str(i), "name": n, "room": n.split()[0] if i > 4 else "music"} for i, n in enumerate(names)]
    en.state["rave"].update(bpm=120, auto={"on": False}, latency=0, preset="SPIN",
                            layers=[dict(x) for x in next(p for p in s.E.FXE.PRESETS if p["name"] == "SPIN")["layers"]])
    en.beat, en.beat_t = 0.0, now[0]
    seen = []
    for k in range(400):
        now[0] = 100.0 + k / 40
        out = en._show_only(en._rave, None)
        seen.append({names[int(i)]: max(v) > 60 for i, v in out.items()})
    kitchen = [n for n in names if n.startswith("kitchen")]
    assert all(any(f[n] for f in seen) and not all(f[n] for f in seen) for n in names if n != "corridor")
    assert max(sum(f[n] for n in kitchen) for f in seen) == 1 and sum(any(f[n] for n in kitchen) for f in seen) > 200   # a chase
    assert sum(f["corridor"] for f in seen) > 200                                            # one lamp: every beat
    assert not getattr(en, "per_room", False)
    angles = en.lamp_angles()
    assert angles["0"] == -140 and angles["4"] == 140                                  # the two walls sit apart
    en.state["rave"]["show"] = next(iter(s.E.DIR.DIRECTORS))                           # live SHOWS still copy
    en._show_only(en._rave, None)


def test_a_lamp_moved_to_another_room_takes_its_place(start):
    s = start()
    cfg = {"fixtures": [{"id": "sph", "name": "sphere", "room": "bedroom"}, {"id": "wr", "name": "window right", "room": "music"},
                        {"id": "wall", "name": "wall right", "room": "music"}, {"id": "wl", "name": "window left", "room": "music"}],
           "groups": {"A": {"name": "BEDROOM", "fixtures": ["sph"]}, "D": {"name": "MUSIC ROOM", "fixtures": ["wl", "wr", "wall"]}}}
    s.move_in_groups(cfg, "sph", "music")
    cfg["fixtures"][0].update(name="wall left", room="music")
    s.order_by_place(cfg)
    assert [f["id"] for f in cfg["fixtures"]] == ["wl", "wr", "wall", "sph"]           # round the room, left wall last
    assert cfg["groups"]["A"]["fixtures"] == [] and "sph" in cfg["groups"]["D"]["fixtures"]


def test_two_lamps_cannot_get_one_name(start):
    def script(server, send):
        async def go():
            a, b = server.CFG["fixtures"][:2]
            b["room"], was = a.get("room", "music"), b["name"]
            a.setdefault("room", "music")
            await send(op="fixture", id=b["id"], name=a["name"].upper())
            await send(op="fixture", id=b["id"], trim=90)
            assert b["name"] == was and b["trim"] == 90
        return go()
    _drive(start, {"mode": "direct"}, script)


def test_a_persons_one_holds_for_32_bars(start):
    s = start({"mode": "rave"})
    en = s.ENGINE
    en.state["rave"]["bpm"] = 120.0
    en.mark_one(time.perf_counter())
    assert en.auto_one(4) is False                                                      # just pressed: the person wins
    en.beat += 32 * 4 + 1
    assert en.auto_one(4) is not False


def test_the_one_finder_keeps_what_it_heard_on_a_small_tempo_change(start):
    s = start({"mode": "rave"})
    p = s.phrase.PhraseFinder()
    p.tempo(128.0)
    p.beats = {1: [1, 1, 1, 1]}
    p.tempo(128.5)
    assert p.beats
    p.tempo(140.0)
    assert not p.beats


def _drive(start, state, script):
    """The real server, driven over its websocket like a page. script(server, send) is a coroutine."""
    server = start(state)

    async def run():
        app = server.web.Application()
        app.router.add_get("/ws", server.ws_handler)
        async with TestServer(app) as ts, ClientSession() as cs, cs.ws_connect(ts.make_url("/ws")) as ws:
            await ws.receive_json()

            async def send(**m):
                await ws.send_json(m)
                await asyncio.sleep(0.05)
            await script(server, send)
    asyncio.run(run())
    return server


LEFTOVERS = {"sync check": [{"op": "sync", "on": True}], "freeze": [{"op": "hit", "name": "FREEZE"}],
             "strobe held": [{"op": "hit", "name": "STROBE"}], "build held": [{"op": "hit", "name": "BUILD"}],
             "lamp test": [{"op": "hit", "name": "TEST HIT"}], "pause light": []}
CHOICES = {"MUSIC Start": [{"op": "set", "path": ["mode"], "value": "rave"}], "a scene": [{"op": "set", "path": ["mode"], "value": "direct"}],
           "Sundown": [{"op": "set", "path": ["mode"], "value": "mood"}], "a look tile": [{"op": "preset", "index": 1}],
           "a colour tile": [{"op": "set", "path": ["rave", "palette"], "value": 2}]}


def test_the_last_choice_wins_over_everything_left_on(start):
    async def script(server, send):
        en = server.ENGINE
        for old, before in LEFTOVERS.items():
            for new, after in CHOICES.items():
                await send(op="set", path=["mode"], value="rave")
                for m in before:
                    await send(**m)
                if old == "pause light":
                    en.intermission = True
                for m in after:
                    await send(**m)
                left = (getattr(en, "sync_on", False), en.frozen, en.exec, en.testing(), getattr(en, "intermission", False))
                assert not any(left), (old, "then", new, left)
    _drive(start, {"mode": "rave"}, script)


def test_a_sync_check_ends_by_itself_and_puts_the_lights_back(start):
    async def script(server, send):
        en = server.ENGINE
        await send(op="set", path=["mode"], value="direct")
        await send(op="set", path=["direct", "assign"], value={"a": {"type": "white", "kelvin": 2200, "intensity": 55}})
        await send(op="sync", on=True)
        assert en.sync_on and en.state["mode"] == "rave" and en.sync_div == 4.0
        server.fallback_check()
        assert en.sync_on                                                  # three minutes, not right away
        en.sync_until = 0
        server.fallback_check()
        assert not en.sync_on and en.state["mode"] == "direct" and en.direct_pick
        await send(op="sync", on=True)
        await send(op="sync_answer", ans="ok")
        assert not en.sync_on and en.state["mode"] == "direct"              # SPOT ON puts them back too
        await send(op="set", path=["mode"], value="rave")
        await send(op="sync", on=True)
        await send(op="sync", on=False)
        assert en.state["mode"] == "rave"                                   # it was a show before: it stays one
    _drive(start, {"mode": "direct"}, script)


def test_a_tapped_colour_starts_a_waiting_rave_tab(start):
    async def script(server, send):
        en = server.ENGINE
        await send(op="set", path=["mode"], value="direct")
        en.frame()
        await send(op="set", path=["mode"], value="rave")
        assert en.waiting                                                   # a new tab keeps the lights as they are
        await send(op="set", path=["rave", "palette"], value=2)
        assert not en.waiting
    _drive(start, {"mode": "direct"}, script)


def test_new_year_by_the_clock(start, monkeypatch):
    s = start({"mode": "rave", "sleep": {"auto": False}})
    en, NY = s.ENGINE, s.E.newyear
    en.fixtures[:] = [{"id": str(i), "room": "music"} for i in range(8)]
    en.all_fixtures = en.fixtures
    midnight = NY.next_new_year()
    assert midnight > time.time() and time.localtime(midnight)[1:5] == (1, 1, 0, 0)
    eve = time.mktime((2027, 12, 30, 17, 0, 0, 0, 0, -1))
    assert time.localtime(NY.next_new_year(eve))[:5] == (2028, 1, 1, 0, 0)          # not tonight's midnight
    now = [midnight - 3600]
    monkeypatch.setattr(s.E.time, "time", lambda: now[0])
    base = {f["id"]: (7.0, 7.0, 7.0) for f in en.fixtures}

    def at(x):
        now[0], en.off_ids, en.work_full = midnight + x, set(), {"0"}
        return en._newyear(dict(base))
    for finale in ("sky", "fireworks"):
        en.state["newyear"] = {"at": midnight, "finale": finale}
        assert at(-3600) == base and at(-61) == base                               # an hour before: nothing happens
        build = [at(-57 + k / 10) for k in range(565)]                             # the last minute
        level = [max(max(v) for v in f.values()) for f in build]
        assert max(level[:200]) < 170 and max(level[-90:]) > 220 and "0" not in en.work_full          # quiet first, bright at the end
        assert max(at(-0.3).values()) == (0, 0, 0) and en.really_off() >= set(base)    # one breath in the dark
        if finale == "sky":
            assert all(max(v) == 0 for x in (0, 5, 300, 599) for v in at(x).values()) and en.really_off() >= set(base)
            assert max(at(614)["0"]) > 40 and at(619.9)["0"][0] < 12 + at(614)["0"][0]
        else:
            assert min(max(v) for v in at(0.1).values()) > 240                     # midnight: everything at once
            sky = [at(2 + k / 20) for k in range(400)]
            bright = [max(max(v) for v in f.values()) for f in sky]
            assert max(bright) > 200 and len({tuple(round(c) for c in f["3"]) for f in sky}) > 20
            assert max(sum(a < 120 <= b for a, b in zip([max(f[i]) for f in sky], [max(f[i]) for f in sky][1:])) for i in base) <= 3 * 20   # never a strobe
        assert at(NY.END[finale] + 1) == base and en.state["newyear"] is None      # over: disarmed by itself
    en.state["newyear"] = {"at": midnight - 86400, "finale": "sky"}                # the PC was off at midnight
    assert at(0) == base and en.state["newyear"] is None


def test_new_year_preview_and_the_last_pick(start, monkeypatch):
    s = start({"mode": "direct", "sleep": {"auto": False}})
    en, NY = s.ENGINE, s.E.newyear
    en.fixtures[:] = [{"id": str(i), "room": "music"} for i in range(6)]
    now = [500.0]
    monkeypatch.setattr(s.E.time, "perf_counter", lambda: now[0])
    base = {f["id"]: (7.0, 7.0, 7.0) for f in en.fixtures}
    for finale, secs in (("sky", 22), ("fireworks", 30)):
        en.ny_preview = {"t0": now[0], "finale": finale}
        assert en.newyear_running()
        now[0] += secs - 1
        en.off_ids = set()
        assert en._newyear(dict(base)) != base
        now[0] += 2
        assert en._newyear(dict(base)) == base and en.ny_preview is None, finale   # over by itself, short
    armed = {"at": time.time() + 7200, "finale": "sky"}
    en.state["newyear"] = dict(armed)
    en.fresh()
    assert en.state["newyear"] == armed                                            # hours before: a scene leaves it armed
    en.state["newyear"]["at"] = time.time() + 30
    en.fresh()
    assert en.state["newyear"] is None                                             # during it: the new pick wins
    en.state["newyear"] = {"at": time.time() + 10, "finale": "sky"}
    en.quick = {"2": {"what": "flick", "until": now[0] + 300}}                     # somebody used the wall switch
    en.off_ids = set()
    assert en._newyear(dict(base))["2"] == base["2"]


def test_a_countdown_armed_for_the_wrong_night_moves_to_new_year(start):
    s = start({"newyear": {"at": time.mktime((2027, 6, 15, 0, 0, 17, 0, 0, -1)), "finale": "sky"}})      # any day but 1 January
    assert time.localtime(s.ENGINE.state["newyear"]["at"])[1:5] == (1, 1, 0, 0)


def test_the_movements_stay_soft_and_move(start, monkeypatch):
    s = start({"mode": "direct", "sleep": {"auto": False}})
    en, now = s.ENGINE, [50.0]
    en.fixtures[:] = [{"id": str(i), "room": "music"} for i in range(8)]
    monkeypatch.setattr(s.E.time, "perf_counter", lambda: now[0])
    en.state["direct"]["assign"] = {f["id"]: {"type": "colour", "colour": "#FF9A30", "intensity": 80} for f in en.fixtures}
    for motion, step in (({"type": "FOCUS", "period": 40, "depth": 85}, 3), ({"type": "GOLDEN", "period": 17, "depth": 65}, 3),
                         ({"type": "CANDLE", "depth": 40}, 9)):
        en.state["direct"]["motion"] = dict(en.state["direct"]["motion"], **motion)
        runs = []
        for k in range(20 * 80):
            now[0] = 50.0 + k / 20
            runs.append([max(en._direct()[f["id"]]) for f in en.fixtures])
        for lamp in zip(*runs):
            assert max(lamp) - min(lamp) > 40 and max(abs(a - b) for a, b in zip(lamp, lamp[1:])) <= step * 3, motion
        assert min(max(r) for r in runs) > 100, motion                        # never all of them low at once
    f = [sum(v > 150 for v in r) for r in runs[::100]]
    assert en.state["direct"]["motion"]["type"] == "CANDLE" and f


def test_colours_change_by_themselves_and_a_pick_ends_it(start, monkeypatch):
    s = start({"mode": "direct", "sleep": {"auto": False}})
    en, now = s.ENGINE, [1000.0]
    en.fixtures[:] = [{"id": "a", "room": "music"}]
    monkeypatch.setattr(s.E.time, "time", lambda: now[0])
    red, blue = {"a": {"type": "colour", "colour": "#FF0000", "intensity": 100}}, {"a": {"type": "colour", "colour": "#0000FF", "intensity": 50}}
    en.state["direct"].update(assign=red, motion={"type": "STILL"}, rotation={"t0": 1000.0, "every": 240, "list": [red, blue]})
    seen = []
    for k in range(0, 5000):
        now[0] = 1000.0 + k / 10
        seen.append(en._direct()["a"])
    assert seen[100] == (255, 0, 0) and seen[2600] == (0, 0, 127) and seen[4999] == (255, 0, 0)
    assert max(abs(x - y) for a, b in zip(seen, seen[1:]) for x, y in zip(a, b)) < 6           # melts, never jumps

    async def script(server, send):
        e = server.ENGINE
        await send(op="set", path=["direct", "rotation"], value={"t0": 0, "every": 240, "list": [red, blue]})
        assert e.state["direct"]["rotation"]
        await send(op="set", path=["direct", "motion"], value={"type": "GOLDEN"})
        assert e.state["direct"]["rotation"]                                  # a movement lies on top of it
        await send(op="set", path=["direct", "assign"], value=red)
        assert not e.state["direct"]["rotation"]                              # a picked colour ends it
        await send(op="set", path=["direct", "rotation"], value={"t0": 0, "every": 240, "list": [red]})
        await send(op="set", path=["mode"], value="mood")
        assert not e.state["direct"]["rotation"]
    _drive(start, {"mode": "direct"}, script)


def test_room_slider_covers_the_whole_room(start):
    """The slider on a room card dims every lamp of the room, also one switched on later; not the wall switch."""
    s = start({"mode": "direct", "master": 100, "master_global": True, "boost": 0, "sleep": {"auto": False},
               "room_level": {"bedroom": 40}, "lamp_off": ["b2"]})
    en = s.ENGINE
    en.fixtures[:] = [{"id": "m", "room": "music"}, {"id": "b1", "room": "bedroom"}, {"id": "b2", "room": "bedroom"}]
    en.quick_on(["m", "b1", "b2"], "light", 60)
    en.quick = {i: dict(e, t0=e["t0"] - 1) for i, e in en.quick.items()}
    out = en.frame()
    assert out["b1"] == pytest.approx(tuple(c * 0.4 for c in en.QUICK["light"])) and out["b2"] == pytest.approx(out["b1"])
    assert out["m"] == pytest.approx(en.QUICK["light"])                                       # other rooms stay
    en.flick("b1")
    en.quick = {i: dict(e, t0=e["t0"] - 1) for i, e in en.quick.items()}
    assert max(en.frame()["b1"]) == pytest.approx(max(en.quick["b1"]["rgb"]))                 # emergency light: full
    en.state["room_level"] = {"bedroom": "x"}
    en.frame()                                                                                # a bad value is ignored


def test_home_screen_icon_keeps_the_full_page(start):
    """Added to a phone's or tablet's Home Screen from all controls, the icon must not jump to the box's simple page."""
    s = start()

    async def go():
        app = s.web.Application()
        app.router.add_get("/manifest.webmanifest", s.manifest)
        async with TestServer(app) as srv, ClientSession() as c:
            m = await (await c.get(srv.make_url("/manifest.webmanifest"))).json(content_type=None)
            assert "all=1" in m["start_url"]
    asyncio.run(go())


def test_an_album_folder_becomes_a_show(start, tmp_path):
    """A folder of audio files is analysed on the PC (album.py) and plays like a set, with its own colours."""
    sf = pytest.importorskip("soundfile")
    np = pytest.importorskip("numpy")
    folder, sr = tmp_path / "Record", 22050
    folder.mkdir()
    rng = np.random.default_rng(1)
    for n, name in ((1, "01 Opening"), (2, "02 Second Song"), (10, "10 Last One")):
        t = np.arange(sr * 40) / sr
        x = 0.1 * np.sin(2 * np.pi * 220 * t) * (1 + (t > 20))
        for k in range(int(40 / 0.6)):                                  # a kick every 0.6 s: 100 BPM
            a = int((0.3 + k * 0.6) * sr)
            x[a:a + 2000] += 0.7 * np.sin(2 * np.pi * 60 * t[:len(x[a:a + 2000])]) * np.linspace(1, 0, len(x[a:a + 2000]))
        sf.write(folder / (name + ".flac"), np.clip(x + 0.002 * rng.standard_normal(len(x)), -1, 1), sr)
    (folder / "lightshow.json").write_text(json.dumps({"tracks": [
        {"match": "second", "colours": ["#002000", "#00ff00"], "quiet": "drift", "loud": "drift", "floor": 0.3, "ceil": 1, "segue": 12},
        {"match": "last", "colours": ["#ff0000"], "to": ["#0000ff"], "keeper": {"colour": "#ffff00", "level": 0.4},
         "quiet": "ember", "loud": "ember", "floor": 0.3, "ceil": 1},
        {"match": "opening", "colours": ["#ff0000"], "quiet": "ember", "loud": "ember", "floor": 0.3, "ceil": 1,
         "coda": {"colours": ["#0000ff"], "seconds": 20}}]}))
    s = start({"mode": "direct"})
    out = s.album.build(folder, s.data / "albums", say=lambda text: None)
    night = next(x for x in s.set_nights() if x["kind"] == "album")
    ch, show = s.load_night(night, "NIGHT DRIVE")
    assert [t["title"] for t in ch.tracks] == ["Opening", "Second Song", "Last One"] and 119 < ch.dur < 121
    assert (out / "album.wav").stat().st_size > sr * 110 * 4
    bpm = [60 / np.median(np.diff(ch.beats[k]["beats"])) for k in (1, 2, 10) if k in ch.beats] or []
    bpm = [60 / np.median(np.diff(b["beats"])) for b in ch.beats.values()]
    assert all(97 < x < 103 for x in bpm), bpm
    lamps = [(str(i), False, p) for i, p in enumerate((-1, 0, 1))]
    seen = [show.render(k / 4, k / 4 * 100 / 60, 100, lamps) for k in range(4 * 120)]
    assert max(v[0] for v in seen[0].values()) == 0                              # out of the dark ...
    green = seen[4 * 60]["1"]
    assert green[1][1] > green[1][0] and green[0] > 0.2                           # ... track two in its own colours
    assert all(0 <= lvl <= 1 for f in seen for lvl, _ in f.values()) and sum(any(v[0] > 0.02 for v in f.values()) for f in seen) > 300
    early, late = seen[4 * 86], seen[4 * 105]                                     # the last track turns from red to blue ...
    assert early["0"][1][0] > early["0"][1][2] and late["0"][1][2] > late["0"][1][0]
    assert early["1"][1] == late["1"][1] == (255, 255, 0) and 0.3 < late["1"][0] < 0.42     # ... while the keeper holds
    assert seen[4 * 8]["0"][1][0] > 250 and seen[4 * 22]["0"][1][2] > 250 and seen[4 * 34]["0"][1][0] > 250        # the spiral comes and goes
    assert len(show.plan(30, 60, 50, lamps)["rows"]) == 50 and len(show.curve()) == 600 and len(show.strip()) == 3


def test_a_continuous_mix_is_split_where_the_design_says(start, tmp_path):
    sf = pytest.importorskip("soundfile")
    np = pytest.importorskip("numpy")
    folder, sr = tmp_path / "Mix", 22050
    folder.mkdir()
    t = np.arange(sr * 90) / sr
    sf.write(folder / "whole.flac", 0.3 * np.sin(2 * np.pi * 220 * t) * (1 + (t % 30 > 15)) / 2, sr)
    (folder / "lightshow.json").write_text(json.dumps({"tracks": [
        {"title": "One", "match": "one", "start": "0:00"}, {"title": "Two", "match": "two", "start": "0:30"},
        {"title": "Three", "match": "three", "start": "1:00"}]}))
    s = start()
    out = s.album.build(folder, s.data / "albums", say=lambda text: None)
    night = json.loads((out / "strobocop.json").read_text())
    assert [(x["title"], x["start"], round(x["end"])) for x in night["tracks"]] == [("One", 0, 30), ("Two", 30, 60), ("Three", 60, 90)]


def test_the_single_tracks_are_found_inside_the_mix(start, tmp_path):
    sf = pytest.importorskip("soundfile")
    np = pytest.importorskip("numpy")
    folder, sr = tmp_path / "Mix", 22050
    (folder / "tracks").mkdir(parents=True)
    rng = np.random.default_rng(5)
    mix, starts = np.zeros(0), []
    for n in range(1, 4):                                            # three different tracks, blended over 8 s
        x = np.zeros(sr * 100)
        for k in range(400):
            a, f = int(rng.uniform(0, 99) * sr), rng.uniform(60, 5000)
            m = int(rng.uniform(0.05, 0.8) * sr)
            x[a:a + m] += 0.2 * np.sin(2 * np.pi * f * np.arange(len(x[a:a + m])) / sr)
        x = np.clip(x, -1, 1)
        sf.write(folder / "tracks" / f"{n} Part{n}.flac", x, sr)
        over = 8 * sr if len(mix) else 0
        starts.append((len(mix) - over) / sr)
        if over:
            ramp = np.linspace(0, 1, over)
            mix[-over:] = mix[-over:] * (1 - ramp) + x[:over] * ramp
        mix = np.concatenate([mix, x[over:]])
    sf.write(folder / "mix.flac", mix, sr)
    s = start()
    out = s.album.build(folder, s.data / "albums", say=lambda text: None)
    night = json.loads((out / "strobocop.json").read_text())
    assert [x["title"] for x in night["tracks"]] == ["Part1", "Part2", "Part3"]
    assert [x["start"] for x in night["tracks"]] == pytest.approx(starts, abs=0.3)
    # the same with everything in one folder, files not named in playing order
    for k, p in enumerate(sorted((folder / "tracks").iterdir())):
        shutil.copy(p, folder / f"{'cab'[k]} {p.stem[2:]}.flac")
    shutil.rmtree(folder / "tracks")
    out = s.album.build(folder, s.data / "albums", say=lambda text: None)
    night = json.loads((out / "strobocop.json").read_text())
    assert [x["title"][2:] for x in night["tracks"]] == ["Part1", "Part2", "Part3"]      # in playing order


def test_every_album_movement_stays_in_range(start):
    s = start()
    for n in (1, 4, 12):
        for move in s.albumshow.MOVES.values():
            for k in range(200):
                i = k % n
                v, pos = move({"t": k / 7, "b": k / 4, "u": k / 199, "per": 12.0, "n": n, "i": i, "far": (i * 5) % n,
                               "ang": -180 + 360 * i / n, "beat": bool(k % 2), "p": i / n})
                assert 0 <= v <= 1 and -0.01 <= pos <= 1.01, (move.__name__, n, k, v, pos)


def test_the_album_copy_never_clips_and_offers_the_singles(start, tmp_path):
    sf = pytest.importorskip("soundfile")
    np = pytest.importorskip("numpy")
    folder, sr = tmp_path / "Hot", 22050
    folder.mkdir()
    rng = np.random.default_rng(3)
    mix = []
    for n in range(1, 4):
        x = np.zeros(sr * 40)
        for k in range(200):
            a, m = int(rng.uniform(0, 39) * sr), int(rng.uniform(0.05, 0.6) * sr)
            x[a:a + m] += 0.3 * np.sin(2 * np.pi * rng.uniform(60, 4000) * np.arange(len(x[a:a + m])) / sr)
        x = x / np.abs(x).max() * 1.4                                              # 32-bit float, above full level
        sf.write(folder / f"{n} Part{n}.wav", x.astype(np.float32), sr, subtype="FLOAT")
        mix.append(x)
    sf.write(folder / "whole.wav", np.concatenate(mix).astype(np.float32), sr, subtype="FLOAT")
    s = start()
    out = s.album.build(folder, s.data / "albums", say=lambda text: None)
    night = json.loads((out / "strobocop.json").read_text())
    y, _ = sf.read(out / "album.wav", dtype="float32")
    assert 0.9 < np.abs(y).max() < 0.999 and "quieter" in night["note"]             # turned down, not cut off
    assert [t["title"] for t in night["tracks"]] == ["Part1", "Part2", "Part3"] and len(y) == sr * 120
    singles = json.loads((out.with_name("Hot singles") / "strobocop.json").read_text())
    assert [t["title"] for t in singles["tracks"]] == ["Part1", "Part2", "Part3"]
    assert {n["name"] for n in s.set_nights() if n["kind"] == "album"} == {"Hot", "Hot singles"}


def test_the_album_light_follows_a_crescendo(start):
    s = start()
    secs = 200
    level = [min(1.0, 0.1 + i / 100) if i < 100 else max(0.1, 1.0 - (i - 100) / 100) for i in range(secs)]   # up, then down
    night = {"format": "strobocop-night", "album": "x", "duration_s": secs, "sections": [
        {"start": 0, "end": secs, "label": "groove", "energy": 0.5, "bars": 8}], "mixes": [], "beats": [],
        "tracks": [{"n": 1, "title": "one", "start": 0, "end": secs}], "energy": {"t0": 0, "level": level, "low": level}}
    show = s.albumshow.AlbumScore(s.choreo.Choreo(night), [], {"tracks": [
        {"match": "one", "quiet": "calm", "loud": "calm", "floor": 0.0, "ceil": 1.0, "swell": 1.0}]})
    lamps = [(str(i), False, p) for i, p in enumerate((-1, -0.5, 0, 0.5, 1))]
    lit = lambda t: sum(v[0] > 0.03 for v in show.render(t, t, 100, lamps).values())
    total = lambda t: sum(v[0] for v in show.render(t, t, 100, lamps).values())
    assert lit(12) <= 2 and lit(100) == 5 and lit(185) <= 2 and total(100) > 5 * total(12)


def test_the_album_light_cuts_where_the_music_stops_at_once(start):
    np = pytest.importorskip("numpy")
    s = start()
    import album
    f, db = album.FPS, lambda x: 10 ** (x / 20)
    loud = np.full(20 * f, db(-12), np.float32)
    loud[::f // 2] = db(-6)                                              # a beat on top
    quiet = np.full(4 * f, db(-70), np.float32)
    fade = np.linspace(db(-12), 0, 8 * f).astype(np.float32)             # a slow ending is no stop
    sparse = np.tile(np.r_[np.full(f // 5, db(-10)), np.full(f * 4 // 5, db(-70))], 12).astype(np.float32)   # lone hits
    assert album.stops(fade) == [] and album.stops(np.r_[loud, fade]) == [] and album.stops(sparse) == []
    got = album.stops(np.r_[loud, quiet, loud])                          # breaks off, 4 s of nothing, on again
    assert len(got) == 1 and abs(got[0][0] - 20) < 0.1 and abs(got[0][1] - 24) < 0.1
    got = album.stops(np.r_[loud, quiet[:f]])                            # the album ends on it
    assert len(got) == 1 and got[0][1] > 21 + 5
    night = {"format": "strobocop-night", "album": "x", "duration_s": 44, "stops": [[20.0, 24.0]], "mixes": [], "beats": [],
             "sections": [{"start": 0, "end": 44, "label": "groove", "energy": 0.8, "bars": 8}],
             "tracks": [{"n": 1, "title": "one", "start": 0, "end": 44}],
             "energy": {"t0": 0, "level": [0.8] * 44, "low": [0.8] * 44}}
    sh = s.albumshow.AlbumScore(s.choreo.Choreo(night), [], None)
    lamps = [(str(i), False, p) for i, p in enumerate((-1, 0, 1))]
    top = lambda t: max(v[0] for v in sh.render(t, t, 100, lamps).values())
    assert top(10) > 0.4                                                 # loud all the way through: bright, not dim
    assert top(19.9) > 0.05 and top(20.2) == top(23.9) == 0.0 and top(30) > 0.05 and 0 < top(24.7) < top(27)
    night["stops"] = [[40.0, 54.0]]                                      # ends on a stop: full until then, then dark
    sh = s.albumshow.AlbumScore(s.choreo.Choreo(night), [], None)
    assert top(39.5) > 0.05 and top(40.5) == top(43) == 0.0


def test_live_light_follows_the_long_swell(start, monkeypatch):
    s = start()
    en, now = s.ENGINE, [10.0]
    assert en._long_shape(now[0]) == 1.0                                  # no live sound: nothing changes
    got = []
    for k in range(40 * 90):
        now[0] = 10 + k / 40
        en.live_db = -30 + 18 * math.sin(math.pi * k / (40 * 60))         # swells over 30 s, falls back
        en.audio = {"active": True, "sound_t": now[0], "beat_t": None}
        got.append(en._long_shape(now[0]))
    assert got[40 * 32] > 0.95 and got[40 * 62] < 0.7 and max(abs(a - b) for a, b in zip(got[200:], got[201:])) < 0.02
    en.ls = en.ls_hi = en.ls_lo = None
    del en.ls, en.ls_hi, en.ls_lo
    for k in range(400):
        now[0] += 1 / 40
        en.live_db = -20.0 + (k % 7) * 0.3                                 # level music: left alone
        en.audio = {"active": True, "sound_t": now[0], "beat_t": None}
        assert en._long_shape(now[0]) == 1.0
    t0, got = now[0], []
    for k in range(40 * 3):                                            # the music breaks off: dim at once, not bright again
        now[0] = t0 + k / 40
        en.live_db = -120.0
        got.append(en._long_shape(now[0]))
    assert got[40] == got[-1] == 0.12 and got[10] == 1.0
    en.live_db = -20.0
    assert en._long_shape(now[0] + 0.1) == 1.0                          # and back with the first sound


def test_a_set_shows_crate_boys_track_names(start):
    s = start()
    from aiohttp import web

    async def go():
        async def full(request):
            assert request.query["set"] == "my night"
            return web.json_response({"rows": [{"t": 200, "artist": "ID", "title": "ID"}, {"t": 0, "artist": "A", "title": "One"}]})
        app = web.Application()
        app.router.add_get("/api/play/full", full)
        async with TestServer(app) as ts:
            s.CRATE_PORT = ts.port
            got = await asyncio.to_thread(s.crate_names, "my night")
        assert got == [{"n": 1, "start": 0.0, "name": "A - One"}, {"n": 2, "start": 200.0, "name": "ID"}]
        s.CRATE_PORT = 9                                          # Crate Boy not running: Track-ID's names stay
        assert await asyncio.to_thread(s.crate_names, "my night") is None
    asyncio.run(go())


def test_every_lamp_gets_a_hit_in_the_same_moment(start, monkeypatch):
    """Each lamp had its own send timer once, and a soft hit reached them up to 0.1 s apart."""
    start()
    wiz, now, sent = sys.modules["drivers.wiz"], [1000.0], []
    monkeypatch.setattr(wiz.time, "perf_counter", lambda: now[0])
    d = wiz.WizDriver([{"id": str(i), "mac": "a8bb5000%04x" % i, "max_hz": (4, 6, 20)[i % 3]} for i in range(12)])
    d._out = lambda ip, m: sent.append((now[0], ip))
    for i, b in enumerate(d.bulbs.values()):
        b.ip = str(i)
    d.t0 = now[0] - 10

    async def run():
        for k in range(200):                                       # 5 s at 40 frames a second: a soft hit every 0.5 s
            now[0] += 0.025
            v = max(0, 200 - 40 * (k % 20))
            await d.send({str(i): (v + 20, v // 2, 5) for i in range(12)})
    asyncio.run(run())
    bursts = {}
    for t, ip in sent:
        bursts.setdefault(t, set()).add(ip)
    hits = [t for t, who in bursts.items() if len(who) == 12]
    assert len(hits) >= 10 and max(b - a for a, b in zip(hits, hits[1:])) < 0.6      # every hit: all twelve at once


def test_what_changes_by_itself_changes_slowly(start, monkeypatch):
    """A fallback or a timer running out glides over 5 s; a pick by hand is there at once."""
    s = start({"mode": "direct", "master": 100, "master_global": True, "boost": 0, "power": True})
    en, now = s.ENGINE, [900.0]
    monkeypatch.setattr(s.E.time, "perf_counter", lambda: now[0])
    assign = lambda c: {f["id"]: {"type": "colour", "colour": c, "intensity": 100} for f in en.fixtures}
    en.state["direct"].update(assign=assign("#ff0000"), motion={"type": "STILL"}, rotation=None)
    red = lambda: en.frame()[en.fixtures[0]["id"]][0]
    top = red()
    en.state["direct"]["assign"] = assign("#0000ff")
    en.melt()
    got = []
    for _ in range(220):
        now[0] += 0.025
        got.append(red())
    assert got[0] > 0.98 * top and 0.3 * top < got[100] < 0.7 * top and got[-1] == 0 and got == sorted(got, reverse=True)
    en.state["direct"]["assign"] = assign("#ff0000")
    assert red() == top                                   # nothing melting any more: there at once
    en.melt()
    en.fresh()
    en.state["direct"]["assign"] = assign("#0000ff")
    assert red() == 0                                     # picked by hand: at once


def test_a_set_plays_in_the_music_room_unless_picked(start):
    s = start({"mode": "rave", "show_rooms": ["music", "kitchen"]})
    en = s.ENGINE
    en.fixtures[:] = [{"id": "m", "room": "music"}, {"id": "k", "room": "kitchen"}]
    en.all_fixtures = en.fixtures
    show = lambda: en._show_only(lambda: {f["id"]: (9, 9, 9) for f in en.fixtures}, EVENING)
    assert "k" in show() and not en.rest_out                          # the live show: kitchen takes part
    en.set = {"show": object(), "playing": True}
    show()
    assert set(en.rest_out) == {"k"}                                  # a set: music room only, by default
    en.state["set_rooms"] = ["music", "kitchen"]
    assert show()["k"] == (9, 9, 9) and not en.rest_out


def test_lamps_hang_where_setup_says(start):
    s = start()
    en = s.ENGINE
    en.fixtures[:] = [{"id": "a", "name": "one", "spot": "front"}, {"id": "b", "name": "two", "spot": "far corner"},
                      {"id": "c", "name": "wall left"}, {"id": "d", "name": "wall right"}]
    assert en.lamp_angles() == {"a": 0.0, "b": 75.0, "c": -140.0, "d": 140.0}
    assert [p for _, _, p in en.set_lamps()] == [0, 1, s.E.DIR.BACK, s.E.DIR.BACK]
    night = {"format": "strobocop-night", "album": "x", "duration_s": 100, "mixes": [], "beats": [],
             "sections": [{"start": 0, "end": 100, "label": "groove", "energy": 0.5, "bars": 8}],
             "tracks": [{"n": 1, "title": "one", "start": 0, "end": 100}],
             "energy": {"t0": 0, "level": [0.1] * 50 + [0.9] * 50, "low": [0.1] * 50 + [0.9] * 50}}
    ch = s.choreo.Choreo(night)
    en.state["mode"] = "rave"
    en.state["set"] = {"punch": {ch.story_name: 1.0}}                  # no soft glide: read the show as it is
    en.set = {"choreo": ch, "show": s.albumshow.AlbumScore(ch, [], None), "t": 0.0, "t_at": 0.0, "playing": False, "night": night}
    far = {}
    for t in (20.0, 80.0):
        en.set["t_light"] = t
        far[t] = max(en._set_show(t, 1.0)["b"])
    assert far[20.0] == 0 and far[80.0] > 0                           # the corner lamp joins only when the music is big


def test_the_album_light_thumps_with_the_kick(start, tmp_path):
    """A deep kick that is there shows, even on a track whose design has no beat."""
    sf = pytest.importorskip("soundfile")
    np = pytest.importorskip("numpy")
    s = start()
    import album
    sr, secs = 22050, 24
    t = np.arange(secs * sr) / sr
    kick = 0.7 * np.sin(2 * np.pi * 45 * t) * np.exp(-((t * 1.5) % 1) / 1.5 / 0.12)      # 90 a minute
    kick[10 * sr:16 * sr] = 0                                                               # ... with a break
    x = (kick + 0.08 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    got = [k[0] for k in album.kicks(x, sr)]
    real = [b / 1.5 for b in range(1, 36) if not 10 <= b / 1.5 < 16]
    assert all(min(abs(a - b) for a in got) < 0.05 for b in real) and len(got) <= len(real) + 1
    assert album.kicks((0.15 * np.sin(2 * np.pi * 40 * t)).astype(np.float32), sr) == []    # a drone is no kick

    sf.write(tmp_path / "album.wav", x, sr)                                              # an album added before
    night = {"format": "strobocop-night", "album": "x", "duration_s": secs, "mixes": [], "beats": [],
             "sections": [{"start": 0, "end": secs, "label": "groove", "energy": 0.5, "bars": 8}],
             "tracks": [{"n": 1, "title": "one", "start": 0, "end": secs}],
             "energy": {"t0": 0, "level": [0.5] * secs, "low": [0.5] * secs}}
    (tmp_path / "strobocop.json").write_text(json.dumps(night))
    album.add_missing(tmp_path / "strobocop.json")
    night = json.loads((tmp_path / "strobocop.json").read_text())
    assert len(night["kicks"]) >= len(real)
    sh = s.albumshow.AlbumScore(s.choreo.Choreo(night), [], {"tracks": [{"match": "one", "pulse": 0, "spark": 0, "ceil": 0.4}]})
    lamps = [(str(i), False, p) for i, p in enumerate((-1, 0, 1))]
    top = lambda at: max(v[0] for v in sh.render(at, at, 90, lamps).values())
    on = [top(b + 0.02) for b in got if 4 < b < 9]
    off = [top(b + 0.55) for b in got if 4 < b < 9]
    assert min(on) > 1.3 * max(off)                                                         # there, but slight


def _song(np, sr):
    """Three 16 s parts, A B A: A = kick, snare on 2 and 4, hats between; B = held notes only, wide."""
    rng, beat = np.random.default_rng(7), 0.5
    x, side = np.zeros(48 * sr), np.zeros(48 * sr)
    truth = {"snare": [], "hat": []}
    u = np.arange(int(0.18 * sr)) / sr

    def put(at, sig, to=x):
        a = int(at * sr)
        to[a:a + len(sig[:len(x) - a])] += sig[:len(x) - a]
    for part in (0, 1, 2):
        t = np.arange(16 * sr) / sr
        chord = sum(np.sin(2 * np.pi * f * t) for f in ((233, 294, 349) if part == 1 else (220, 262, 330)))
        put(16 * part, chord * (0.05 if part == 1 else 0.02))
        put(16 * part, chord * np.sin(2 * np.pi * 0.7 * t) * (0.08 if part == 1 else 0.002), side)
        for b in range(0 if part == 1 else 32):
            s = 16 * part + b * beat
            put(s, 0.6 * np.sin(2 * np.pi * 50 * u) * np.exp(-u / 0.11))
            if b % 2:
                put(s, 0.16 * rng.standard_normal(len(u)) * np.exp(-u / 0.05)), truth["snare"].append(s)
            hiss = np.diff(rng.standard_normal(len(u) // 4 + 1))
            put(s + beat / 2, 0.06 * hiss * np.exp(-u[:len(hiss)] / 0.012)), truth["hat"].append(s + beat / 2)
    return (x + 0.0008 * rng.standard_normal(len(x))).astype(np.float32), side.astype(np.float32), truth


def test_every_element_is_heard_and_the_light_stays_calm(start):
    np = pytest.importorskip("numpy")
    s = start()
    import album
    import ears
    sr = 44100
    x, side, truth = _song(np, sr)
    kicks = album.kicks(x, sr)
    heard = ears.listen(x, side[::8], sr, [{"start": 0.0, "end": 48.0}], kicks)
    for kind in ("snare", "hat"):
        got = np.array([h[0] for h in heard[kind]])
        assert sum(np.abs(got - t).min() < 0.05 for t in truth[kind]) >= 0.95 * len(truth[kind])
        assert len(got) <= 1.1 * len(truth[kind])
    a, b, c = heard["parts"]
    assert abs(a[1] - 16) <= 1 and abs(b[1] - 32) <= 1 and a[2] == c[2] != b[2]            # the first part comes back
    assert a[3][0] == "kick" and "snare" in a[3] and "kick" not in b[3] and "melody" in b[3]
    assert heard["width"][24] > heard["width"][8] + 0.4 and any(abs(t - 16) < 1.5 for t in heard["change"])

    night = {"format": "strobocop-night", "album": "x", "duration_s": 48, "mixes": [], "beats": [], "kicks": kicks, "ears": heard,
             "sections": [{"start": 0, "end": 48, "label": "groove", "energy": 0.8, "bars": 8}],
             "tracks": [{"n": 1, "title": "one", "start": 0, "end": 48}],
             "energy": {"t0": 0, "level": [0.8] * 48, "low": [0.8] * 48}}
    sh = s.albumshow.AlbumScore(s.choreo.Choreo(night), [], {"tracks": [{"match": "one", "spark": 0, "swell": 0}]})
    sh.angles = {"f": 0.0, "l": -140.0, "r": 140.0}
    lamps = [("f", False, 0), ("l", False, s.E.DIR.BACK), ("r", False, s.E.DIR.BACK)]
    lvl = lambda t: {k: v[0] for k, v in sh.render(t, t, 120, lamps).items()}
    assert sh.pulse == [0.0]                                              # busy drums: the room does not blink along
    seen = [lvl(k / 40) for k in range(40 * 3, 40 * 44)]
    once = lambda k: any(abs(3 + k / 40 - x) < 1.3 for x in heard["drops"])                # the one lift at a drop is meant
    assert max(abs(x[i] - y[i]) for k, (x, y) in enumerate(zip(seen, seen[4:])) if not once(k) for i in "flr") < 0.15


def test_another_app_may_follow_only_when_switched_on(start):
    """The door for screen visuals: off by default, own key, this PC only, read only, no titles."""
    from aiohttp import web
    from aiohttp.test_utils import make_mocked_request
    server = start()
    key = server.follow_key()
    assert key != server.KEY and server.ENGINE.state["follow_on"] is False

    def ask(path, ip="127.0.0.1", method="GET", **h):
        r = make_mocked_request(method, path, headers={"Host": "127.0.0.1:8848", **h}).clone(remote=ip)
        try:
            return asyncio.run(server.no_strangers(r, server.follow))
        except web.HTTPForbidden as ex:
            return ex
    assert ask(f"/follow?k={key}").status == 403                                  # switched off
    server.ENGINE.state["follow_on"] = True
    assert ask(f"/follow?k={key}", Origin="null").status == 200                    # a page opened from disk
    no = ask("/follow?k=wrong", Origin="null")                                    # refused, and the app can tell
    assert no.status == 403 and no.headers["Access-Control-Allow-Origin"] == "*" and not no.body
    assert ask(f"/follow?k={server.KEY}").status == 403
    assert ask(f"/follow?k={key}", Host="evil.example:8848", Origin="null").status == 403
    assert ask(f"/follow?k={key}", ip="10.0.0.5").status == 403 and ask(f"/follow?k={key}", method="POST", Origin="null").status == 403
    assert ask("/ws", Origin="null", ip="127.0.0.1").status == 403                  # nothing else opens to such a page
    night = {"format": "strobocop-night", "album": "secret name", "duration_s": 60, "mixes": [], "beats": [], "kicks": [[1.0, 0.5]],
             "sections": [{"start": 0, "end": 60, "label": "groove", "energy": 0.5, "bars": 8}],
             "tracks": [{"n": 1, "title": "secret title", "start": 0, "end": 60}],
             "energy": {"t0": 0, "level": [0.5] * 60, "low": [0.5] * 60}}
    ch = server.choreo.Choreo(night)
    server.ENGINE.set = {"choreo": ch, "show": server.albumshow.AlbumScore(ch, [], None), "t": 12.5, "t_at": 0.0,
                         "playing": False, "night": {"id": "album/secret name"}}
    got = ask(f"/follow?k={key}&data=1", Origin="null")
    body = json.loads(got.text)
    assert got.headers["Access-Control-Allow-Origin"] == "*" and body["t"] == 12.5 and body["kicks"] == [[1.0, 0.5]]
    assert body["tracks"][0]["colours"][0].startswith("#") and "secret" not in got.text


def test_each_lamp_keeps_its_own_range(start):
    s = start({"mode": "direct", "master": 100, "boost": 0})
    en = s.ENGINE
    en.state["direct"].update(assign={f["id"]: {"type": "colour", "colour": "#ff0000", "intensity": 100} for f in en.fixtures},
                              motion={"type": "STILL"}, rotation=None)
    a = en.fixtures[0]
    a["low"], a["trim"] = 20, 60
    red = lambda: en.frame()[a["id"]][0]
    assert red() == pytest.approx(0.6 * 255, abs=1)                       # full lands on the highest
    en.state["master"] = 10
    assert red() == pytest.approx((0.2 + 0.4 * 0.1) * 255, abs=1)         # dim never goes under the lowest
    en.state.update(power=False)
    en.pw_env = {f["id"]: 0.0 for f in en.fixtures}
    assert red() == 0                                                     # off stays off
    en.state.update(power=True, master=10, mode="rave")
    assert s.E.in_range((25.5, 0, 0), 0.0, 0.6)[0] == pytest.approx(0.06 * 255)      # a show may go below it
    assert s.E.in_range((0, 0, 0), 0.2, 0.6) == (0, 0, 0)
    assert s.E.in_range((1.0, 0, 0), 0.2, 0.6)[0] < 0.05 * 255           # fading to black ends in black


def test_a_scene_follows_the_evening_and_goes_out_at_bedtime(start):
    s = start({"mode": "direct", "master": 100, "boost": 0})
    en = s.ENGINE
    sl = en.state["sleep"]
    sl.update(bedtime="23:00", auto=False)
    at = lambda h, mi=0: time.struct_time((2027, 1, 13, h, mi, 0, 2, 13, 0), {"tm_gmtoff": 3600, "tm_zone": "CET"})
    en.state.update(home_scene="Cosy", scene_evening=True)
    en.state["direct"].update(assign={f["id"]: {"type": "colour", "colour": "#ff0000", "intensity": 100} for f in en.fixtures},
                              motion={"type": "STILL"}, rotation=None)
    red = lambda when: en.frame(when)[en.fixtures[0]["id"]][0]
    noon, early, late = red(at(12)), red(at(17, 30)), red(at(22, 30))
    assert noon == pytest.approx(255, abs=1) and early > late > 0 and early < noon + 1      # full by day, dimmer and dimmer
    assert not en.evening_over
    assert red(at(23, 30)) == 0 and en.evening_over                                         # out at bedtime ...
    s.evening_over()
    en.evening_over = False
    assert en.state["mode"] == "mood" and en.state["sleep"]["auto"] and not en.state["home_scene"]      # ... and SUNDOWN again
    en.state.update(mode="direct", home_scene="Cosy")
    en.ev = None                                                                            # picked after bedtime
    sl.update(auto=False, asleep=False)                                                     # (a pick on HOME wakes it):
    night = red(at(1))
    assert 0 < night < late + 60 and red(at(9)) == pytest.approx(night) and not en.evening_over    # a night light, and it stays
    en.state["scene_evening"] = False
    assert red(at(22, 30)) == pytest.approx(255, abs=1)                                     # switched off: the scene as it is


def test_movement_strength_moves_a_home_scene_more(start, monkeypatch):
    s = start({"mode": "direct", "master": 100, "boost": 0})
    en, now = s.ENGINE, [0.0]
    monkeypatch.setattr(s.E.time, "perf_counter", lambda: now[0])
    en.state.update(home_scene="Cosy")
    en.state["direct"].update(assign={f["id"]: {"type": "colour", "colour": "#ff0000", "intensity": 100} for f in en.fixtures},
                              motion={"type": "BREATHE", "period": 12, "depth": 45, "spread": 70}, rotation=None)

    def dip(amount):
        en.state["move_amount"] = amount
        seen = []
        for k in range(120):
            now[0] = en.t0 + k / 10
            seen.append(en._direct()[en.fixtures[0]["id"]][0])
        return max(seen) - min(seen)
    assert dip(25) < dip(100) < dip(175)


def test_handed_to_wiz_the_pc_sends_nothing_until_taken_back(start, monkeypatch):
    server = start()
    (server.data / "device.json").write_text('{"key": "KEY"}')
    log = []

    class Driver:
        name = "x"

        async def start(self):
            log.append("start")

        async def stop(self):
            log.append("stop")

    class Out:
        def sendto(self, data, addr):
            log.append(data)
    monkeypatch.setattr(server, "DRIVER", Driver())

    async def go():
        ear = server.BoardEar()
        ear.connection_made(Out())

        async def hears(x):
            ear.datagram_received(x, ("10.0.0.9", 38777))
            await asyncio.sleep(0.05)
        await server.set_free(True)
        t = server.ENGINE.state["wiz"][1]
        assert server.free() and log[0] == "stop" and log[-1] == f"wiz 1 {t} KEY".encode()
        log.clear()
        await hears(b"take KEY")                                      # the box may not hand them back to us
        await server.board_turn(False)
        assert log == [] and not server.BOARD["has"]
        await hears(b"wiz 0 %d KEY" % (t - 5))                        # older than ours: ignored
        await hears(b"wiz 0 %d WRONG" % (t + 5))
        assert server.free()
        await hears(b"wiz 0 %d KEY" % (t + 5))                        # taken back on the box's page
        assert not server.free() and log[0] == "start" and server.ENGINE.state["wiz"] == [0, t + 5]
    asyncio.run(go())
