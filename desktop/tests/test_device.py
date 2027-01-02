"""The stand-alone device: the plan the PC writes, and the player in the real MicroPython (skipped if not installed)."""
import datetime
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
sys.path[:0] = [str(APP), str(APP / "device")]
import export  # noqa: E402

FX = [{"id": i, "name": i, "room": r, "address": "AA:BB:CC:00:00:0%d" % n, "color_cmd": "ABC"[n % 3]}
      for n, (i, r) in enumerate((("m1", "music"), ("m2", "music"), ("m3", "music"), ("k1", "kitchen"), ("c1", "corridor")))]
FX.append({"id": "w1", "name": "w1", "room": "music", "model": "WIZ", "mac": "00:11:22:33:44:55"})
FIRST = datetime.date(2027, 1, 10)
micropython = pytest.mark.skipif(not shutil.which("micropython"), reason="micropython not installed")


@pytest.fixture(autouse=True)
def berlin(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_plan_is_off_by_day_and_at_the_end():
    lines = [tuple(map(int, x.split()[:3])) for x in export.plan_lines(FX, {}, FIRST, 14)]
    assert lines == sorted(lines, key=lambda x: x[0]) and len({x[1] for x in lines}) == 6
    on = {}
    for t, i, lv in lines:
        on[i] = lv
        if 10 <= time.localtime(t).tm_hour < 15:
            pytest.fail("a change in daylight")
    assert not any(on.values())


def test_summer_time_change():
    a, b = (min(int(x.split()[0]) for x in export.plan_lines(FX, {}, datetime.date(2027, 3, d), 1)) for d in (27, 28))
    assert abs(time.localtime(b).tm_hour - time.localtime(a).tm_hour) <= 3 and time.localtime(b).tm_isdst == 1


def test_lamp_it_cannot_control_is_named():
    assert export.lamps([{"id": "x", "name": "X", "model": "H6008", "address": ""}]) == ([], ["X"])


@micropython
@pytest.mark.parametrize("wifi,battery", [("wifi", "none"), ("none", "battery"), ("none", "none")])
@pytest.mark.parametrize("seed,away", [(1, True), (2, True), (3, False)])
def test_a_week_with_power_cuts(tmp_path, wifi, battery, seed, away):
    for f, lines in (("plan.txt", export.plan_lines(FX, {}, FIRST, 7)), ("sundown.txt", export.sundown_lines({}, FIRST, 7))):
        (tmp_path / f).write_text("\n".join(lines) + "\n")
    if away:
        (tmp_path / "away.flag").write_text("1")
    start = int(time.mktime((2027, 1, 10, 11, 0, 0, 0, 0, -1)))
    conf = export.conf(FX, "other", None, start)
    for l in conf["lamps"]:                                                 # one brightness scale, to compare with the plan
        l["bri_scale"] = 100
    (tmp_path / "conf.json").write_text(json.dumps(conf))
    out = subprocess.run(["micropython", str(APP.parent / "tests" / "device_sim.py"), str(APP / "device"), str(seed), wifi, battery,
                          str(start + 9 * 86400)], cwd=tmp_path, capture_output=True, text=True, timeout=110)
    assert out.returncode == 0, out.stdout[-500:] + out.stderr[-2000:]
    assert not (tmp_path / "trial.txt").exists()                            # a version that runs is kept
    r = json.loads(out.stdout.strip().splitlines()[-1])
    print(wifi, battery, seed, r)
    assert r["cuts"] >= 4 and r["end"] == [0] * 6                           # over: everything off
    assert r["per_lamp_day"] < (500 if away else 900)                                          # commands per lamp and day
    if "wifi" == wifi or battery == "battery":
        assert r["wrong_pct"] < 3 and r["day_on_min"] < 60


@pytest.mark.parametrize("at,mins", [((15, 0), 60), ((21, 30), 120), ((22, 0), -90), ((0, 10), 60), ((3, 0), 30)])
def test_a_bedtime_moved_for_tonight_counts_on_the_device(tmp_path, monkeypatch, at, mins):
    """The device shows the same light as the PC until the next day, and the usual evening after that."""
    (tmp_path / "sundown.txt").write_text("\n".join(export.sundown_lines({}, FIRST, 3)) + "\n")
    eng = E.Engine(FX[:1], {}, E.default_state())
    sl = eng.state["sleep"]
    now = int(time.mktime((2027, 1, 10 + (at[0] < 6), *at, 0, 0, 0, -1)))
    real = E.sundown_times
    monkeypatch.setattr(E, "sundown_times", lambda s, lt=None: real(s, lt or time.localtime(now)))
    eng.bed_shift(mins)
    p = player.Player({"made": 0, "lamps": export.lamps(FX[:1])[0]}, None)
    p.sun = player.Plan(str(tmp_path / "sundown.txt"))
    p.tonight = p.moved(" ".join(map(str, export.tonight(sl, now))))
    assert p.tonight[3] - p.tonight[2] and export.tonight(sl, now + 86400) == (0, 0, 0, 0)
    seen = 0
    for t in range(now, now + 40 * 3600, 300):
        rgb, lv, phase = E.sundown_level(sl, time.localtime(t))
        lv = E.lifted(lv)
        level, col = p.wanted(t)[0]
        seen += level > 0
        off = max(abs(a - b) for a, b in zip(col, rgb)) if level > 2 and lv > 2 else 0
        assert abs(level - lv) < 9 and off < 30, (time.ctime(t), phase, (level, col), (lv, rgb))
    assert seen > 100


@pytest.mark.parametrize("at,mins", [((13, 0), 60), ((18, 0), -60), ((21, 30), 120), ((23, 50), 30), ((1, 0), 30)])
def test_lights_out_moved_on_the_phone_page(tmp_path, monkeypatch, at, mins):
    """The device shows its own change, and the PC makes the same evening of it."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sundown.txt").write_text("\n".join(export.sundown_lines({}, FIRST - datetime.timedelta(days=2), 6)) + "\n")
    told, now = [], int(time.mktime((2027, 1, 10 + (at[0] < 6), *at, 0, 0, 0, -1)))
    hw = type("Hw", (), {"tell_pc": lambda self, x: told.append(x), "now": lambda self: now})()
    p = player.Player({"made": 0, "lamps": export.lamps(FX[:1])[0]}, hw)
    was, before = p.off_at(now), p.wanted(now)[0]
    assert was[0] == was[1] and time.localtime(was[0])[2:4] == (11, 0)
    p.do({"bed": str(mins)})
    off = p.off_at(now)[0]
    assert off == max(was[0] + mins * 60, now + 1800) if at[0] == 1 else off == was[0] + mins * 60
    if at[0] != 1:
        assert abs(p.wanted(now)[0][0] - before[0]) <= 1                       # no jump
    assert p.wanted(off - 1200)[0][0] and not p.wanted(off + 120)[0][0]
    sl = E.default_state()["sleep"]
    export.moved_there(sl, now, *map(int, told[-1].split()[1:]))
    for t in range(now, now + 14 * 3600, 300):
        _, lv, phase = E.sundown_level(sl, time.localtime(t))
        lv = E.lifted(lv)
        assert abs(p.wanted(t)[0][0] - lv) < (30 if phase == "FADING IN" else 9), time.ctime(t)     # the fade-in stretches a little too: a few minutes apart
    p.tonight = p.moved(" ".join(map(str, export.tonight(sl, now))))           # and back again: still the same
    assert abs(p.off_at(now)[0] - off) < 130
    if at[0] != 1:
        p.do({"bed": "0"})
        assert p.off_at(now)[0] == max(was[1], now + 900)
    p.do({"bed": "30"})
    p.night = None
    assert p.off_at(now + 2 * 86400)[0] - p.off_at(now + 2 * 86400)[1] == 0    # for one evening only


# ---- the installer, without a device -----------------------------------------
import setup_device as SD  # noqa: E402


def test_chip_names():
    assert SD.chip_of("Detecting chip type... ESP32-S3\nChip is ESP32-S3 (QFN56) (revision v0.2)") == "ESP32-S3"
    assert SD.chip_of("Chip is ESP32-PICO-V3-02 (revision v3.0)") == "ESP32"
    assert SD.chip_of("Chip is ESP32-D0WDQ6-V3 (revision v3.1)") == "ESP32"
    assert SD.chip_of("Chip is ESP32-S2 (revision v0.0)") is None                 # has no Bluetooth
    assert SD.chip_of("nothing there") is None


def test_wifi_from_windows_export(tmp_path):
    x = """<?xml version="1.0"?><WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1"><name>Home</name>
    <MSM><security><sharedKey><keyType>passPhrase</keyType><protected>%s</protected><keyMaterial>%s</keyMaterial></sharedKey></security></MSM></WLANProfile>"""
    (tmp_path / "a.xml").write_text(x % ("false", "secret"))
    (tmp_path / "b.xml").write_text((x % ("true", "0A0B")).replace("Home", "Hidden"))
    assert SD.read_profiles(tmp_path) == {"Home": "secret"}


@pytest.mark.parametrize("yes", [True, False])
def test_whole_installation_with_a_pretend_device(tmp_path, monkeypatch, capsys, yes):
    calls, sent = [], {}

    def tool(*a, **k):
        calls.append(" ".join(map(str, a)))
        if "cp" in a:
            sent[str(a[-1])] = Path(a[-2]).read_text()
        return "Chip is ESP32-S3 (QFN56)" if "chip_id" in a else ""
    monkeypatch.setattr(SD, "DATA", tmp_path)
    (tmp_path / "fixtures.json").write_text(json.dumps({"fixtures": FX}))
    st = E.default_state()                                                                      # a state as the app saves it, all keys there
    st["sleep"].update(bedtime="00:15", tonight={"day": "2027-01-10", "bed": 25.5, "ah": 20.0, "au": 0.5})
    st["vacation"] = {"on": True, "bed_h": 23.5, "tv": True, "morning": True, "lively": 2}
    (tmp_path / "state.json").write_text(json.dumps(st))
    monkeypatch.setattr(SD, "tool", tool)
    ports = iter(["COM9", "COM12"])                                         # another number after installing
    monkeypatch.setattr(SD, "find_port", lambda wait=0: next(ports))
    monkeypatch.setattr(SD, "wifi_profiles", lambda f: {"Home": "secret"})
    monkeypatch.setattr(SD.time, "sleep", lambda s: None)
    monkeypatch.setattr(SD.urllib.request, "urlretrieve", lambda u, f: Path(f).write_bytes(b"x"))
    seen = []
    mk = SD.tempfile.mkdtemp
    monkeypatch.setattr(SD.tempfile, "mkdtemp", lambda: seen.append(mk()) or seen[-1])
    answers = iter(["2", "", "2", "y", "1", "", "y"] if yes else ["2", "", "1", "n"])
    monkeypatch.setattr("builtins.input", lambda *_: next(answers))
    if not yes:
        with pytest.raises(SystemExit):
            SD.main()
        assert not any("erase" in c for c in calls)
        return
    SD.main()
    assert all(("COM9" in c) == c.startswith("esptool") for c in calls)
    assert list(sent) == [":player.py", ":hardware.py", ":page.html", ":lamps.json", ":plan.txt", ":sundown.txt", ":conf.json", ":fp.txt", ":away.flag", ":main.py"]      # starts by itself only at the end
    conf = json.loads(sent[":conf.json"])
    assert conf["wifi"] == {"ssid": "Home", "key": "secret"} and conf["pins"]["neopixel"] == 35 and len(conf["lamps"]) == 6
    out = capsys.readouterr().out
    assert not Path(seen[0]).exists() and "secret" not in out and f"http://strobocop.local/?k={conf['key']}" in out
    assert json.loads((tmp_path / "device.json").read_text()) == {"key": conf["key"], "secret": conf["secret"]} and conf["secret"] not in out


@micropython
def test_preview_and_button(tmp_path):
    out = subprocess.run(["micropython", str(APP.parent / "tests" / "device_preview.py"), str(APP / "device")], cwd=tmp_path,
                         capture_output=True, text=True, timeout=30)
    assert "PREVIEW OK" in out.stdout, out.stdout[-800:] + out.stderr[-1500:]


# ---- SUNDOWN and the phone page ------------------------------------------------
import http.client  # noqa: E402
import random  # noqa: E402
import socket  # noqa: E402

import engine as E  # noqa: E402
import player  # noqa: E402
from drivers import govee_ble, wiz  # noqa: E402


def test_sundown_is_what_the_pc_shows():
    lines = [tuple(map(int, x.split())) for x in export.sundown_lines({"sleep": {"bedtime": "01:30", "bright": 80}}, FIRST, 3)]
    sl = dict(E.default_state()["sleep"], bedtime="01:30", bright=80)
    assert lines == sorted(lines) and 60 < len(lines) < 300 and lines[-1][2] == 0
    t0 = int(time.mktime((2027, 1, 10, 12, 0, 0, 0, 0, -1)))
    now = (0, 0, 0, 0)
    for t in range(t0, t0 + 3 * 86400, 120):
        now = next((x[2:] for x in lines if x[0] == t), now)
        rgb, lv, _ = E.sundown_level(sl, time.localtime(t))
        lv = E.lifted(lv)
        assert abs((now[0] / 100) ** 0.45 - (lv / 100) ** 0.45) < 0.12                       # never far off, as the eye sees it


def test_a_year_is_found_quickly_and_right(tmp_path):
    f = tmp_path / "s.txt"
    f.write_text("\n".join(export.sundown_lines({}, FIRST, 366)) + "\n")
    rows = [tuple(map(int, x.split())) for x in f.read_text().splitlines()]
    rnd = random.Random(1)
    for _ in range(60):
        t = rnd.randrange(rows[0][0] - 9999, rows[-1][0] + 9999)
        want = next(((r[2], r[3:]) if r[2] else player.OFF for r in reversed(rows) if r[0] <= t), None)
        assert player.Plan(str(f)).at(t).get(0) == want
    assert f.stat().st_size < 700_000


def test_same_light_as_the_pc():
    rnd = random.Random(2)
    for _ in range(500):
        rgb, gain = [rnd.randrange(1, 256) for _ in range(3)], [100, rnd.choice((50, 80)), 100]
        assert player.fit({"gain": gain}, (100, rgb))[1] == pytest.approx(E.balance(rgb, gain))
    for _ in range(3000):
        rgb, level = [rnd.choice((0, 255, rnd.randrange(256))) for _ in range(3)], rnd.randrange(1, 101)
        rgb[rnd.randrange(3)] = 255
        tint = rnd.choice((0, 40))
        x = [c * level / 100 for c in rgb]
        a, b = player.wiz_params({"tint": tint}, (level, rgb)), wiz.pilot(x, False, tint / 100)
        assert a.keys() == b.keys() and all(abs(a[k] - b[k]) <= 1 for k in a), (rgb, level, a, b)
    assert player.wiz_params({}, (100, player.COLOURS["full"])) == {"state": True, "temp": 3600, "dimming": 100}
    p = player.govee_packets({"color_cmd": "B"}, (50, (255, 90, 0)))
    assert p == [govee_ble.power(True), govee_ble.colour("B", 255, 90, 0), govee_ble.brightness(50, 100)]


def colour(packets):
    return packets[1][3:6] if len(packets) == 3 else None


@micropython
def test_phone_page(tmp_path):
    now = int(time.time())
    (tmp_path / "sundown.txt").write_text(f"{now - 600} 0 50 255 150 60\n{now + 9000} 0 0 0 0 0\n")
    (tmp_path / "plan.txt").write_text(f"{now - 600} 0 70\n{now + 9000} 0 0\n")
    (tmp_path / "conf.json").write_text(json.dumps(export.conf(FX, "other", None, now - 9999, "KEY")))
    shutil.copy(APP / "device" / "page.html", tmp_path)
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    proc = subprocess.Popen(["micropython", str(APP.parent / "tests" / "device_web.py"), str(APP / "device"), str(port)], cwd=tmp_path)

    def ask(method, path):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        c.request(method, path)
        a = c.getresponse()
        return a.status, a.read().decode()

    def until(ok, secs=20):
        end = time.time() + secs
        while True:
            try:
                x = json.loads((tmp_path / "shown.json").read_text())
                if ok(x):
                    return
            except (OSError, ValueError):
                x = None
            assert time.time() < end, x
            time.sleep(0.1)
    try:
        for _ in range(50):
            try:
                assert ask("GET", "/")[0] == 403
                break
            except OSError:
                time.sleep(0.1)
        assert ask("POST", "/do?set=off")[0] == 403 and ask("GET", "/conf.json?k=KEY")[0] == 404
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=8)                          # a phone that had the link once
        c.request("GET", "/?k=KEY")
        r = c.getresponse()
        cookie, _ = r.getheader("Set-Cookie"), r.read()
        assert cookie.startswith("sc_b=KEY;") and "SameSite=Strict" in cookie
        for head, want in (({"Cookie": "sc_b=KEY"}, 200), ({"Cookie": "sc_b=WRONG"}, 403), ({}, 403)):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
            c.request("GET", "/state", headers=head)
            assert c.getresponse().status == want, head
        for junk in (b"x" * 20000, b"GET /?k=KEY", b"\xff\xfe\r\n\r\n"):                          # gets nothing, and it lives on
            with socket.create_connection(("127.0.0.1", port), 8) as so:
                try:
                    so.sendall(junk)
                    so.shutdown(socket.SHUT_WR)
                    got = so.recv(100)
                except OSError:                                                                 # already hung up on us: fine
                    got = b""
                assert got == b""
        code, page = ask("GET", "/?k=KEY")
        assert code == 200 and page == (APP / "device" / "page.html").read_text()
        rooms = [r["name"] for r in json.loads(ask("GET", "/state?k=KEY")[1])["rooms"]]
        assert rooms == ["music", "kitchen", "corridor"]
        s = json.loads(ask("POST", "/do?k=KEY&room=1&set=blue")[1])["rooms"]
        assert s[1]["light"] == [60, [0, 60, 255]] and s[0]["light"] == [50, [255, 150, 60]] and s[1]["wait"] == 1
        until(lambda x: x.get("k1") and colour(x["k1"]) == [0, 60, 255], 3)                      # quick: that lamp first
        ask("POST", "/do?k=KEY&room=1&set=10")
        until(lambda x: x["k1"][2][2] == 26 or x["k1"][2][2] == 10, 3)
        ask("POST", "/do?k=KEY&room=&set=off")
        until(lambda x: len(x) == 6 and not x["w1"]["state"] and all(v[-1][1:3] == [1, 0] for n, v in x.items() if n != "w1"), 5)
        ask("POST", "/do?k=KEY&room=0&set=804000")                                              # a colour from the circle
        until(lambda x: colour(x["m1"]) == [255, 127, 0], 4)
        ask("POST", "/do?k=KEY&room=&set=off")
        for bad in ("/do?k=KEY&set=nonsense", "/do?k=KEY&set=zzzzzz", "/do?k=KEY&room=99&set=off", "/do?k=KEY&room=x&set=off"):
            with pytest.raises((http.client.HTTPException, OSError)):                            # no answer, but it lives on
                ask("POST", bad)
        ask("POST", "/do?k=KEY&set=auto")
        until(lambda x: x["w1"]["state"] and colour(x["k1"]) == [255, 150, 60], 6)
        assert json.loads(ask("POST", "/do?k=KEY&away=1")[1])["away"] and (tmp_path / "away.flag").exists()
        until(lambda x: colour(x["m1"]) == list(player.WARM) and x["k1"][-1][1:3] == [1, 0], 6)
        assert not json.loads(ask("POST", "/do?k=KEY&away=0")[1])["away"] and not (tmp_path / "away.flag").exists()
        (tmp_path / "pc").write_text("strobocop")                                                        # the PC takes over
        time.sleep(0.5)
        time.sleep(3)
        old = (tmp_path / "shown.json").stat().st_mtime_ns
        time.sleep(2)
        assert (tmp_path / "shown.json").stat().st_mtime_ns == old                              # hands off
        s = json.loads(ask("POST", "/do?k=KEY&pc=take")[1])                                      # taken over on the page
        assert s["took"] and s["pc"]
        time.sleep(1)
        assert (tmp_path / "told.txt").read_text() == "take" and (tmp_path / "shown.json").stat().st_mtime_ns == old   # not before the PC agrees
        (tmp_path / "pc").write_text("yours")
        until(lambda x: (tmp_path / "shown.json").stat().st_mtime_ns != old, 6)
        tell = lambda x: ((tmp_path / "pc").write_text(x), time.sleep(0.6))
        x = f"{now - 60} {now + 1000} {now + 5000} {now + 6000}"
        for bad in ("tonight WRONG " + x, "tonight KEY 1 2 3", "tonight KEY 9 9 9 9"):          # not our PC, or nonsense
            tell(bad)
            assert not (tmp_path / "tonight.txt").exists()
        tell("tonight KEY " + x)
        assert (tmp_path / "tonight.txt").read_text() == x                                      # kept over a restart
        tell("tonight KEY 0 0 0 0")
        ask("POST", "/do?k=KEY&set=red")
        until(lambda x: colour(x["k1"]) == [255, 0, 0], 6)
        (tmp_path / "pc").write_text("strobocop")                                               # the PC again, showing a scene
        ask("POST", "/do?k=KEY&pc=back")
        time.sleep(0.5)
        (tmp_path / "shown.json").write_text("{}")
        assert json.loads(ask("POST", "/do?k=KEY&room=1&set=blue")[1])["took"]                 # a tap is enough to take over
        time.sleep(0.4)
        assert (tmp_path / "told.txt").read_text() in ("grab", "take")
        (tmp_path / "pc").write_text("yours keep")
        until(lambda x: x.get("k1") and colour(x["k1"]) == [0, 60, 255], 4)
        time.sleep(2.5)
        s = json.loads(ask("GET", "/state?k=KEY")[1])["rooms"]
        assert [r["set"] for r in s] == ["keep", "blue", "keep"]                                # the other rooms stay as they were
        (tmp_path / "pc").write_text("mine")                                                    # taken back on the PC
        time.sleep(0.5)
        s = json.loads(ask("GET", "/state?k=KEY")[1])
        assert s["pc"] and not s["took"]
        (tmp_path / "pc").write_text("bye")                                                     # the PC quits: ours at once, no 45 s in the dark
        time.sleep(0.5)
        assert not json.loads(ask("GET", "/state?k=KEY")[1])["pc"]
        ask("POST", "/do?k=KEY&room=1&set=blue")
        tell("strobocop")                                                                       # the PC is switched on: a room set by hand stays
        s = json.loads(ask("GET", "/state?k=KEY")[1])
        assert s["took"] and s["rooms"][1]["set"] == "blue" and (tmp_path / "told.txt").read_text() == "take"
        ask("POST", "/do?k=KEY&room=1&set=auto")
        tell("mine")
        tell("bye")
        until(lambda x: colour(x["m1"]) == [255, 150, 60] and colour(x["k1"]) == [255, 150, 60], 4)
        (tmp_path / "pc").unlink()
        time.sleep(0.3)
        ask("POST", "/do?k=KEY&pc=back")
        assert (tmp_path / "told.txt").read_text() == "back"
        old = (tmp_path / "shown.json").stat().st_mtime_ns
        until(lambda x: colour(x["m1"]) == [255, 150, 60], 12)                                  # the PC is gone: ours again
    finally:
        proc.kill()


# ---- updates over Wi-Fi ----------------------------------------------------------
from device import update  # noqa: E402


def test_both_sides_sign_alike_and_know_what_is_new():
    s = "ab" * 32
    assert player.sign(s, "put", "n", "x.py", 12, "ff") == update.sign(s, "put", "n", "x.py", 12, "ff") != update.sign(s, "put", "n", "x.py", 13, "ff")
    day = datetime.date(2027, 1, 10)
    f = lambda fx=FX, st={}, d=day: update.fingerprint(fx, st, d)
    assert f() == f(d=datetime.date(2027, 1, 31)) == f(st={"sleep": {"tonight": {"bed": 25}, "auto": True}})     # nothing for the device
    assert len({f(), f(d=datetime.date(2027, 2, 1)), f(FX[:-1]), f(st={"sleep": {"bedtime": "01:00"}})}) == 4
    assert set(update.files(FX, {})) == set(player.PARTS)


@micropython
def test_update_over_wifi(tmp_path):
    now, secret = int(time.time()), "cd" * 32
    old = {"player.py": "old", "hardware.py": "old", "page.html": "old", "plan.txt": f"{now + 9000} 0 0\n", "sundown.txt": f"{now + 9000} 0 0 0 0 0\n",
           "conf.json": json.dumps(export.conf(FX, "other", None, now - 9999, "KEY", secret))}
    for n, x in old.items():
        (tmp_path / n).write_text(x)
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(["micropython", str(APP.parent / "tests" / "device_web.py"), str(APP / "device"), str(port)], cwd=tmp_path)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(0.1)
        with pytest.raises(ValueError):                             # the PC gives nothing to a device it doesn't know
            update.push(base, "ee" * 32, FX, {})

        def raw(path, data=b""):
            try:
                with update.urllib.request.urlopen(update.urllib.request.Request(base + path, data=data), timeout=8) as r:
                    return json.loads(r.read())
            except (OSError, http.client.HTTPException, ValueError):
                return None
        nonce = raw("/hello?c=" + "0" * 32, None)["nonce"]
        sha = update.hashlib.sha256(b"evil").hexdigest()
        m = lambda *p, s=secret: update.sign(s, *p)
        assert raw(f"/put?name=player.py&len=4&sha={sha}&mac={m('put', nonce, 'player.py', 4, sha, s='ee' * 32)}", b"evil") is None     # not signed by us
        assert raw(f"/put?name=player.py&len=4&sha={sha}&mac={m('put', '0' * 32, 'player.py', 4, sha)}", b"evil") is None               # an old signature
        assert raw(f"/put?name=main.py&len=4&sha={sha}&mac={m('put', nonce, 'main.py', 4, sha)}", b"evil") is None                      # not a file it may replace
        assert raw(f"/put?name=player.py&len=4&sha={sha}&mac={m('put', nonce, 'player.py', 4, sha)}", b"live") == {"ok": False}         # changed on the way
        assert raw(f"/commit?fp=x&mac={m('commit', nonce, 'x')}") == {"ok": False}                                                    # not complete
        assert all((tmp_path / n).read_text() == x for n, x in old.items()) and not list(tmp_path.glob("*.new"))
        t = time.time()
        assert update.push(base, secret, FX[:3], {})
        while not (tmp_path / "restarted").exists():
            assert time.time() - t < 30
            time.sleep(0.1)
        proc.kill()
        proc.wait()
        for n, x in update.files(FX[:3], {}).items():
            assert (tmp_path / n).read_bytes() == x, n
        assert (tmp_path / "player.py.old").read_text() == "old" and (tmp_path / "trial.txt").read_text() == "0"
        proc = subprocess.Popen(["micropython", str(APP.parent / "tests" / "device_web.py"), str(APP / "device"), str(port)], cwd=tmp_path)
        time.sleep(1.5)
        assert update.push(base, secret, FX[:3], {}) is False                                                                          # nothing new now
        assert len(json.loads(raw("/state?k=KEY", None) and http_get(port, "/state?k=KEY"))["rooms"]) == 1                             # the new lamps count
    finally:
        proc.kill()


def http_get(port, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    c.request("GET", path)
    return c.getresponse().read()


@micropython
def test_a_version_that_does_not_run_is_taken_back(tmp_path):
    shutil.copy(APP / "device" / "main.py", tmp_path)
    (tmp_path / "machine.py").write_text("import sys\ndef reset():\n    sys.exit(7)\n")
    (tmp_path / "player.py").write_text("this is (broken")
    (tmp_path / "player.py.old").write_text("def main():\n    print('OLD RUNS')\n")
    (tmp_path / "trial.txt").write_text("0")
    src = (tmp_path / "main.py").read_text().replace("time.sleep(10)", "time.sleep(0)")
    (tmp_path / "main.py").write_text(src)
    run = lambda: subprocess.run(["micropython", "main.py"], cwd=tmp_path, capture_output=True, text=True, timeout=10)
    assert [run().returncode for _ in range(3)] == [7, 7, 7]
    r = run()
    assert "OLD RUNS" in r.stdout and not (tmp_path / "trial.txt").exists() and run().returncode == 0


def test_a_problem_before_erasing_costs_nothing(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(SD, "DATA", tmp_path)
    (tmp_path / "fixtures.json").write_text(json.dumps({"fixtures": FX}))
    monkeypatch.setattr(SD, "tool", lambda *a, **k: calls.append(a) or "Chip is ESP32-S3 (QFN56)")
    monkeypatch.setattr(SD, "find_port", lambda wait=0: "COM9")
    monkeypatch.setattr(SD.update, "files", lambda *a: 1 / 0)
    answers = iter(["2", "", "1", "y"])
    monkeypatch.setattr("builtins.input", lambda *_: next(answers))
    with pytest.raises(ZeroDivisionError):
        SD.main()
    assert len(calls) == 1 and "chip_id" in calls[0]


TVS = [{"id": "x%d" % n, "name": m, "room": "music", "model": "WIZ", "mac": "00:11:22:33:55:0%d" % n} for n, m in enumerate(("window right", "window left", "wall"))]


def test_tv_plays_on_some_evenings(tmp_path):
    rows = [x.split() for x in export.plan_lines(TVS, {}, FIRST, 60)]
    ids = [l["id"] for l in export.lamps(TVS)[0]]
    tv = [r for r in rows if r[3:] == ["1", "1", "1"]]
    assert 10 <= len(tv) <= 35 and {ids[int(r[1])] for r in tv} == {"x1"}
    assert all(20.2 < h < 20.4 or 21.9 < h < 22.1 for h in (time.localtime(int(r[0])).tm_hour + time.localtime(int(r[0])).tm_min / 60 for r in tv))
    (tmp_path / "plan.txt").write_text("\n".join(" ".join(r) for r in rows) + "\n")
    p = player.Player({"made": 0, "lamps": export.lamps(TVS)[0]}, None)
    p.plan, p.away = player.Plan(str(tmp_path / "plan.txt")), True
    t, n = int(tv[0][0]) + 60, int(tv[0][1])
    shots = [p.wanted(t + k)[n] for k in range(0, 120, 2)]
    assert len(set(shots)) >= 5 and all(player.wiz_params({}, x)["state"] for x in shots)
    assert all(player.wiz_params({"trim": 40}, (100, player.COLOURS["full"]))[k] == v for k, v in (("temp", 3600), ("dimming", 100)))


def logic(start=1_800_000_000):
    """The player's own logic without a network: time only moves when told to."""
    class Hw:
        t = start

        def now(self):
            return self.t

        def uptime(self):
            return self.t - start
    p = player.Player({"made": 0, "key": "K", "lamps": export.lamps(TVS + [dict(TVS[0], id="k", room="kitchen", mac="00:11:22:33:66:01")])[0]}, Hw())
    p.sun.at = lambda t: {0: (50, (255, 150, 60))}
    return p


def test_sleep_timer_fades_one_room_and_stays_off():
    p = logic()
    p.do({"set": "blue", "room": "1"})
    p.do({"timer": "30", "room": "0"})
    seen = []
    for m in range(0, 31):
        p.hw.t = 1_800_000_000 + 60 * m
        seen.append(p.wanted(p.hw.t)[0][0])
    assert seen[0] == 50 and seen[15] == 25 and seen[-1] == 0 and seen == sorted(seen, reverse=True)
    assert p.wanted(p.hw.t)[3] == (60, (0, 60, 255))                    # the kitchen didn't notice
    p.hw.t += 3 * 3600
    assert p.wanted(p.hw.t)[0][0] == 0                                  # off is off, SUNDOWN doesn't bring it back tonight
    p.hw.t += 10 * 3600
    assert p.wanted(p.hw.t)[0][0] == 50                                 # but it does the next day
    p.do({"timer": "60", "room": "0"})
    p.do({"set": "warm", "room": "0"})
    assert not p.timer                                                  # any tap on the room ends the timer
    p.do({"timer": "30", "room": ""})
    p.do({"timer": "0", "room": ""})
    assert not p.timer and p.state()["rooms"][0]["timer"] is None


def test_scenes_look_as_in_strobocop_and_breathe_softly():
    for name, want in (("cosy", [c * 0.85 for c in E.kelvin_rgb(2200)]), ("daylight", E.kelvin_rgb(4500)),
                       ("moonlight", [c * 0.76 for c in (0x3D, 0x5B, 0xFF)]), ("velvet", [c * 0.75 for c in (0xFF, 0x17, 0x54)]),
                       ("rouge", [c * 0.80 for c in (0xFF, 0x08, 0x00)])):
        level, rgb = player.SCENES[name]
        assert [c * level / 100 for c in rgb] == pytest.approx(want, abs=3), name
    p = logic()
    p.do({"set": "cosy", "room": ""})
    p.do({"set": "breathe", "room": "0"})
    a = [p.wanted(p.hw.t + s)[0][0] for s in range(0, 60, 2)]
    assert 72 <= min(a) < 76 and 94 < max(a) <= 97 and max(abs(x - y) for x, y in zip(a, a[1:])) <= 11
    assert {p.wanted(p.hw.t + s)[3][0] for s in range(0, 60, 2)} == {85}
    p.do({"set": "auto", "room": ""})
    assert not p.breath


def test_full_light_ignores_the_usual_maximum():
    for name, kelvin in (("full", 3600), ("day", 5000)):
        assert player.wiz_params({"trim": 30}, (100, player.COLOURS[name])) == {"state": True, "temp": kelvin, "dimming": 100}


WIZ = [{"id": f"w{n}", "name": f"w{n}", "room": r, "model": "WIZ", "mac": "0011223344%02d" % n} for n, r in enumerate(("music", "kitchen"))]


def test_scenes_follow_the_evening_on_the_board_too(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = [1000000]
    p = logic(now[0])
    p.hw.now = lambda: now[0]
    p.hw.remove = player.drop
    # an evening: bright at its start, half later, out at +7200 s
    (tmp_path / "sundown.txt").write_text(f"{1000000} 0 80 255 200 150\n{1003600} 0 40 255 150 60\n{1007200} 0 0 0 0 0\n")
    p.sun = player.Plan("sundown.txt")
    p.do({"eve": "1"})
    now[0] = 999000                                                # picked in the daytime
    p.do({"set": "cosy", "room": ""})
    lv = lambda: p.wanted(now[0])[0][0]
    full = player.SCENES["cosy"][0]
    assert lv() == full                                            # by day as it is
    now[0] = 1004000
    assert lv() == round(full * 40 / 80)                           # dimmed with the evening
    now[0] = 1007300
    assert p.wanted(now[0])[0] == player.OFF and not p.own         # out at bedtime, SUNDOWN again
    p.do({"set": "cosy", "room": ""})
    assert lv() == round(full * 0.35)                              # picked after bedtime: a night light
    p.do({"eve": "0"})
    assert lv() == full and p.state()["eve"] is False


def test_party_and_string_lights_on_the_board_are_as_on_home():
    page = (Path(player.__file__).parent.parent / "static" / "index.html").read_text(encoding="utf-8")
    names = {"golden": "Golden hour", "aperitivo": "Aperitivo", "cocktail": "Cocktail lounge", "bluehour": "Blue hour",
             "fairy": "Fairy lights", "champagne": "Champagne fizz", "candle": "Candle and rouge", "winter": "Winter night",
             "wandering": "Wandering glow", "jewel": "Jewel box", "peacock": "Peacock", "flash": "Flashbulbs"}
    assert set(names) == set(player.MOVING)
    for key, name in names.items():
        level, cols, move, per, depth = player.MOVING[key]
        block = page[page.index(f"n:'{name}'"):]
        block = block[:block.index("},\n  {") if "},\n  {" in block[:600] else block.index("}},\n];") + 2]
        assert move.upper() == re.search(r"motion: \{type:'(\w+)'", block).group(1), key
        pal = re.findall(r"#([0-9A-F]{6})", block.split("pal:")[1].split("]")[0]) if "pal:" in block else []
        if pal:
            assert [tuple(int(c[k:k + 2], 16) for k in (0, 2, 4)) for c in pal] == list(cols), key
        want = re.search(r"level: (\d+)|intensity:(\d+)", block)
        assert int(want.group(1) or want.group(2)) == level, key


def test_the_boards_movements_are_those_of_home_and_can_be_laid_over_a_scene(tmp_path, monkeypatch):
    page = (Path(player.__file__).parent.parent / "static" / "index.html").read_text(encoding="utf-8")
    names = {"breathing": "Breathing", "focus": "Shifting focus", "golden": "Golden drift", "candle": "Candlelight",
             "tide": "Slow tide", "wander": "Travelling light", "twinkle": "Twinkle", "drift": "Colour drift", "sparkle": "Sparkle"}
    assert set(names) == set(player.MOVES)
    for key, name in names.items():
        line = page[page.index(f"{{n:'{name}', d:"):].split("\n")[0]
        got = dict(re.findall(r"(period|depth):(\d+)", line))
        how, per, depth = player.MOVES[key]
        assert int(got["depth"]) == depth and (key in ("candle", "sparkle") or int(got["period"]) == per), key
    monkeypatch.chdir(tmp_path)
    p = logic()
    now = [0.0]
    p.hw.uptime = lambda: now[0]
    p.do({"set": "cosy", "room": ""})
    still = p.wanted(p.hw.now())
    for key in player.MOVES:
        p.do({"move": key})
        seen = set()
        for k in range(120):
            now[0] = k * 0.9
            seen.add(str(p.wanted(p.hw.now())))
        assert len(seen) > 3 and p.lively(0), key

    def swing():
        lows = []
        for k in range(120):
            now[0] = k * 0.9
            lows.append(min(x[0] for x in p.wanted(p.hw.now())))
        return still[0][0] - min(lows)
    p.do({"move": "breathing"})
    usual = swing()
    p.do({"amount": "175"})
    assert swing() > 1.5 * usual and p.state()["amount"] == 175          # STRENGTH moves it more
    p.do({"move": ""})
    assert p.wanted(p.hw.now()) == still and (tmp_path / "move.txt").read_text() == "- 175"


def test_a_moving_scene_moves_on_the_board():
    p = logic()
    now = [0.0]
    p.hw.uptime = lambda: now[0]
    for key in player.MOVING:
        p.do({"set": key, "room": ""})
        seen = set()
        for k in range(200):
            now[0] = k * 0.9
            lights = p.wanted(p.hw.now())
            assert all(0 <= x[0] <= 100 and all(0 <= c <= 255 for c in x[1]) for x in lights), key
            seen.add(str(lights))
        assert len(seen) > 3, key
    p.do({"set": "60", "room": ""})                                   # the brightness slider keeps the scene
    assert p.own[0][1] == "flash" and p.own[0][0] == 60


class SoftHw:
    """Notes what the lamps are told; time runs with every sleep."""
    def __init__(self, t):
        self.t, self.sent, self.words, self.gone = t, [], [], set()

    now = lambda self: int(self.t)
    uptime = lambda self: self.t
    pressed = lambda self: False
    news = lambda self: []
    remove = lambda self, n: player.drop(n)
    ask = lambda self, mac, all=False: None
    feed = lambda self: None
    tell_pc = lambda self, w: None
    heard_pc = lambda self: self.words.pop(0) if self.words else None

    async def sleep(self, s):
        self.t += s

    async def wiz(self, jobs):
        self.sent.append((self.t, jobs))
        return set(jobs) - self.gone


def test_a_movement_flows_in_between_the_full_rounds(tmp_path, monkeypatch):
    import asyncio
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sundown.txt").write_text("")
    hw = SoftHw(1000)
    hw.flicks = []
    hw.flick = lambda jobs: hw.flicks.append((hw.t, jobs))
    p = player.Player({"made": 0, "key": "K", "lamps": export.lamps(WIZ)[0]}, hw)
    p.do({"set": "candle", "room": ""})
    p.fresh = set()
    lamps = [i for i in p.own if p.lively(i)]
    asyncio.run(p.glide(lamps))
    assert len(hw.flicks) == 4 and len({str(x[1]) for x in hw.flicks}) == 4 and not hw.sent
    assert 0.9 < hw.t - 1000 < 1.1
    p.fails = {lamps[0]: (1, hw.now())}                               # a silent lamp is left to the full rounds
    hw.flicks = []
    asyncio.run(p.glide(lamps))
    assert p.lamps[lamps[0]]["mac"] not in hw.flicks[0][1]
    hw.flicks, p.taps = [], p.taps
    p.pc_here = lambda: True                                          # the PC has the lamps: not one more word
    asyncio.run(p.glide(lamps))
    assert not hw.flicks


def vacation(tmp_path, monkeypatch, plan):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "away.flag").write_text("1")
    (tmp_path / "plan.txt").write_text(plan)
    hw = SoftHw(1000)
    return player.Player({"made": 0, "key": "K", "lamps": export.lamps(WIZ)[0]}, hw), hw


@pytest.mark.parametrize("a,b", [(player.OFF, (70, player.WARM)), ((70, player.WARM), player.OFF)])
def test_a_lamp_that_changes_by_itself_does_it_softly(tmp_path, monkeypatch, a, b):
    import asyncio
    p, hw = vacation(tmp_path, monkeypatch, "2000 0 70\n")
    p.told = {0: (a, 1000), 1: (a, 1000)}
    hw.gone = {export.lamps(WIZ)[0][1]["mac"]}
    assert asyncio.run(p.soften([(0, b), (1, b)], p.taps))
    levels = [j[p.lamps[0]["mac"]]["dimming"] for _, j in hw.sent]
    assert 4.5 < hw.t - 1000 < 5.5 and len(levels) == 16 and levels == sorted(levels, reverse=b == player.OFF)
    assert sum(p.lamps[1]["mac"] in j for _, j in hw.sent) == 1                                 # the silent one isn't asked again
    p.told, hw.sent, hw.words = {0: (a, 1000)}, [], [None, b"mine"]
    assert not asyncio.run(p.soften([(0, b)], p.taps)) and len(hw.sent) < 3                    # the PC takes the lamps: stop
    p.pc, p.told, hw.sent = None, {0: (a, 1000)}, []
    assert asyncio.run(p.soften([(0, player.SHOTS[0])], p.taps)) and not hw.sent               # TV pictures cut


def test_what_the_pc_left_on_the_lamps_is_faded_from(tmp_path, monkeypatch):
    import asyncio
    for light in ((70, player.WARM), (30, (255, 0, 96)), (100, (255, 200, 145, 3600)), player.OFF):
        got = player.shown_as(player.wiz_params({"kind": "wiz"}, light))
        assert abs(got[0] - light[0]) <= 3 and (not light[0] or max(abs(p - q) for p, q in zip(got[1], light[1])) <= 12), (light, got)
    p, hw = vacation(tmp_path, monkeypatch, "2000 0 70\n")
    blue = player.wiz_params({"kind": "wiz"}, (80, (0, 0, 255)))

    async def shines(macs):
        return {m: blue for m in macs}
    hw.shines, p.picked = shines, {1}
    asyncio.run(p.catch_up())
    assert p.told[0][0][1] == (0, 0, 255) and 1 not in p.told                      # a lamp just tapped keeps no "from"
    assert player.far_apart(p.told[0][0], (80, (255, 0, 0))) and not player.far_apart((50, player.WARM), (55, player.WARM))


def test_vacation_says_when_and_survives_the_pc(tmp_path, monkeypatch):
    import asyncio
    p, hw = vacation(tmp_path, monkeypatch, "500 0 70\n900 0 0\n2000 0 70\n3000 0 0\n")
    assert p.state()["next"] == 2000
    hw.t = 2500
    assert p.state()["next"] == 1
    hw.t = 3500
    assert p.state()["next"] is None                                                           # no evenings left
    hw.t, hw.words = 2500, [b"strobocop", b"yours keep"]                                       # the PC was switched on, showing a scene
    asyncio.run(p.pause(1))
    assert p.took and not p.own and not p.pc_here() and p.wanted(2500)[0] == (70, player.WARM)
    p.fresh = set()
    hw.words = [b"strobocop", b"mine", b"strobocop"]                                           # a tap in STROBOCOP still takes them
    asyncio.run(p.pause(1))
    assert not p.took and p.pc_here()
    assert not p.away and not (tmp_path / "away.flag").exists()                                # somebody is home: VACATION is over
    hw.t, hw.words = hw.t + 60, [b"strobocop"]                                                  # also after a gap in the Wi-Fi
    asyncio.run(p.pause(1))
    assert not p.took and p.pc_here()


def test_whites_and_several_rooms(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sundown.txt").write_text("1 0 20 255 150 60\n")
    fx = [dict(WIZ[0], id=r, name=r, room=r, mac="00112233445%d" % n, trim=30) for n, r in enumerate(("a", "b", "c"))]
    p = player.Player({"made": 0, "key": "K", "lamps": export.lamps(fx)[0]}, SoftHw(1000))
    p.do({"set": "k5600", "room": "0,2"})
    p.do({"set": "80", "room": "0,2"})
    w = p.wanted(1000)
    assert [x[0] for x in w] == [80, 20, 80] and [r["k"] for r in p.state()["rooms"]] == [5600, 0, 5600]
    assert player.wiz_params(p.lamps[0], w[0]) == {"state": True, "temp": 5600, "dimming": 82}      # not held down by the usual maximum
    assert player.white("k3600") == player.COLOURS["full"] and player.white("k5000") == player.COLOURS["day"] and player.white("keep") is None
    assert player.white("k99")[3] == 2200 and len(player.govee_packets(p.lamps[0], w[0])[1]) == 20
    p.do({"set": "100"})                                                                            # a room that followed SUNDOWN can be fully bright too
    assert player.wiz_params(p.lamps[1], p.wanted(1000)[1]) == {"state": True, "temp": 2700, "dimming": 100}
    json.dumps(p.state())


def test_vacation_starts_around_sunset_every_day():
    import vacation as V
    fx = [{"id": f"{r}{n}", "room": r} for r in ("music", "bedroom", "corridor", "kitchen") for n in range(3)]
    for k in range(366):
        day = FIRST + datetime.timedelta(days=k)
        for sunset in (15.9, 18.5, 21.5):
            first = min(e["a"] for e in V.plan(day, fx, {}, sunset))
            assert -0.35 < first - sunset < 0.4, (day, sunset, first)


def test_a_new_way_to_plan_evenings_reaches_the_device(tmp_path, monkeypatch):
    here = tmp_path / "device"
    shutil.copytree(APP / "device", here)
    shutil.copy(APP / "vacation.py", tmp_path)
    monkeypatch.setattr(update, "HERE", here)
    before = update.fingerprint(FX, {}, FIRST)
    assert before == update.fingerprint(FX, {}, FIRST)
    (tmp_path / "vacation.py").write_text("# changed")
    assert update.fingerprint(FX, {}, FIRST) != before


class Flat(SoftHw):
    """Lamps that can lose their power, a router that can be off, and messages that get lost."""
    def __init__(self, lamps, loss=0.0, last_state=False, beats=False):
        super().__init__(1_000_000)
        self.boot, self.rnd = self.t, random.Random(5)
        self.lamps, self.loss, self.last_state, self.beats = lamps, loss, last_state, beats
        self.dark, self.router, self.inbox = {}, (0, 0), []                                   # mac -> (from, to) without power
        self.lit = {l["mac"]: False for l in lamps}
        self.full = {}

    uptime = lambda self: self.t - self.boot

    def there(self, mac):
        a, b = self.dark.get(mac, (0, 0))
        return not a <= self.t < b + 4 and not self.router[0] <= self.t < self.router[1]      # 4 s to start and join the Wi-Fi

    def ask(self, mac, all=False):
        for m in [l["mac"] for l in self.lamps] if all else [mac]:
            if self.there(m) and self.rnd.random() >= self.loss:
                self.inbox.append((m, self.lit[m], False))

    def news(self):
        for m, (a, b) in list(self.dark.items()):
            if self.t >= b + 4:
                del self.dark[m]
                self.lit[m] = self.lit[m] if self.last_state else True
                if self.beats:
                    self.inbox.append((m, self.lit[m], True))
        x, self.inbox = self.inbox, []
        return x

    async def wiz(self, jobs):
        self.t += 0.1 if all([self.there(m) for m in jobs]) else 3.3
        done = {m for m in jobs if self.there(m)}
        for m in done:
            self.lit[m] = jobs[m]["state"]
            if jobs[m].get("temp") == 3600 and jobs[m]["dimming"] == 100:
                self.full.setdefault(m, []).append(self.t - self.boot)
        return done

    async def wifi_time(self):
        return None

    async def serve(self, handler):
        pass

    rtc_time = lambda self: None
    online = lambda self: True
    led = lambda self, x: None


FLAT = [{"id": f"{r}{n}", "name": f"{r}{n}", "room": r, "model": "WIZ", "mac": "0011223300%02d" % (10 * k + n)}
        for k, (r, c) in enumerate((("music", 4), ("bedroom", 4), ("corridor", 1), ("kitchen", 3))) for n in range(c)]


def live(tmp_path, monkeypatch, secs, change, **world):
    """The real loop for some time in a dark flat on VACATION; {room: [s when its lamps got full light]}."""
    import asyncio
    monkeypatch.chdir(tmp_path)
    (tmp_path / "away.flag").write_text("1")
    (tmp_path / "plan.txt").write_text("9000000 0 70\n")
    lamps = export.lamps(FLAT)[0]
    hw = Flat(lamps, **world)
    p = player.Player({"made": 0, "key": "K", "lamps": lamps}, hw)
    change(hw, {r: [l["mac"] for l in lamps if l["room"] == r] for r in p.rooms})
    sleep = hw.sleep

    async def until(s):
        await sleep(s)
        if hw.uptime() > secs:
            raise KeyboardInterrupt
    hw.sleep = until
    try:
        asyncio.run(p.run())
    except KeyboardInterrupt:
        pass
    return {r: sorted(t for l in lamps if l["room"] == r for t in hw.full.get(l["mac"], [])) for r in p.rooms}, hw, p


@pytest.mark.parametrize("off,world", [(1, {"beats": True, "last_state": True}), (2, {}), (6, {"last_state": True}), (6, {"loss": 0.05}), (900, {"last_state": True})])
def test_the_wall_switch_gives_an_hour_of_full_light(tmp_path, monkeypatch, off, world):
    def flip(hw, rooms):
        hw.dark[rooms["corridor"][0]] = (hw.t + 300, hw.t + 300 + off)
    full, hw, p = live(tmp_path, monkeypatch, 300 + off + 3700, flip, **world)
    assert [r for r in full if full[r]] == ["corridor"]
    assert 300 + off < full["corridor"][0] < 300 + off + 12
    assert 3600 < max(t for t, j in hw.sent) - hw.boot - full["corridor"][0] < 3700 if hw.sent else True
    assert not p.own and not any(hw.lit.values())                                              # an hour later: as before


def test_a_whole_room_and_nothing_else(tmp_path, monkeypatch):
    full, hw, p = live(tmp_path, monkeypatch, 400, lambda hw, rooms: hw.dark.update({rooms["kitchen"][1]: (hw.t + 300, hw.t + 307)}))
    assert [r for r in full if full[r]] == ["kitchen"] and len(hw.full) == 3 and all(hw.lit[m] for m in hw.full)


@pytest.mark.parametrize("off", [5, 40, 600])
def test_a_router_restart_is_no_wall_switch(tmp_path, monkeypatch, off):
    full, hw, p = live(tmp_path, monkeypatch, 1500, lambda hw, rooms: setattr(hw, "router", (hw.t + 300, hw.t + 300 + off)), last_state=True)
    assert not any(full.values())


def test_lost_messages_are_no_wall_switch(tmp_path, monkeypatch):
    full, hw, p = live(tmp_path, monkeypatch, 40000, lambda hw, rooms: None, loss=0.05)
    assert not any(full.values())


def test_single_lamps_on_the_page(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sundown.txt").write_text("1 0 20 255 150 60\n")
    fx = [dict(WIZ[0], id=n, name=n, room=r, mac="00112233446%d" % k) for k, (n, r) in enumerate((("couch left", "bed"), ("couch right", "bed"), ("main", "kitchen")))]
    p = player.Player({"made": 0, "key": "K", "lamps": export.lamps(fx)[0]}, SoftHw(1000))
    p.do({"set": "k2700", "lamp": "0"})
    p.do({"set": "80", "lamp": "0"})
    p.do({"set": "15", "lamp": "1"})
    assert [x[0] for x in p.wanted(1000)] == [80, 15, 20]
    bed, kitchen = p.state()["rooms"]
    assert [(x["id"], x["name"], x["light"][0]) for x in bed["lamps"]] == [(0, "couch left", 80), (1, "couch right", 15)]
    assert bed["light"][0] == 80 and kitchen["set"] is None and len(kitchen["lamps"]) == 1
    p.do({"timer": "30", "lamp": "1"})
    assert p.state()["rooms"][0]["lamps"][1]["timer"] == 30 and p.state()["rooms"][0]["lamps"][0]["timer"] is None
    p.do({"set": "auto", "lamp": "0"})
    assert p.wanted(1000)[0][0] == 20 and 0 not in p.own and 1 in p.timer                          # the other one stays as it was
    p.do({"set": "off", "room": "0"})
    assert [x[0] for x in p.wanted(1000)] == [0, 0, 20]
    json.dumps(p.state())


def test_the_switches_and_the_curve(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sundown.txt").write_text("\n".join(export.sundown_lines({}, FIRST, 3)) + "\n")
    hw = SoftHw(int(time.mktime((2027, 1, 11, 21, 0, 0, 0, 0, -1))))
    p = player.Player({"made": 0, "key": "K", "lamps": export.lamps(WIZ)[0]}, hw)
    c = p.curve()["c"]
    off = p.off_at(hw.now())[0]
    assert len(c) > 20 and c[-1][0] == off and c[-1][1] == 0 and time.localtime(c[0][0])[2:4] in ((11, 13), (11, 14), (11, 15)) and all(len(x) == 5 for x in c)
    p.do({"bed": "60"})
    d = p.curve()["c"]
    assert abs(d[-1][0] - off - 3600) < 5 and [x[0] for x in d] == sorted(x[0] for x in d) and d[0] == c[0]        # moved: the curve too
    p.do({"set": "off", "room": "0"})
    p.do({"set": "on", "room": "0"})
    assert 0 not in p.own                                                                                       # SUNDOWN runs: back into it
    hw.t = int(time.mktime((2027, 1, 12, 10, 0, 0, 0, 0, -1)))
    p.do({"set": "on", "room": "0"})
    assert p.wanted(hw.now())[0] == (60, player.white("k2700")) and p.wanted(hw.now())[1] == player.OFF
    p.do({"away": "1"}) if (tmp_path / "plan.txt").write_text("1 0 0\n") else None
    assert p.curve()["c"] == []


def test_the_wall_switch_at_home_is_warm(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sundown.txt").write_text("500 0 80 255 176 99\n2000 0 5 200 16 0\n3000 0 0 0 0 0\n")
    hw = SoftHw(1000)
    p = player.Player({"made": 0, "key": "K", "lamps": export.lamps(WIZ)[0]}, hw)
    for t, want in ((1000, (80, (255, 176, 99))), (2500, (60, (255, 120, 34))), (90000, (60, (255, 150, 62)))):
        hw.t = t
        p.flipped(1)
        assert p.wanted(t)[1] == want and p.wanted(t + 299)[1] == want
        assert p.wanted(t + 301)[1] == p.wanted(t + 301)[0]                                       # and back, the other room never changed


def test_a_version_that_crashes_later_is_taken_back(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for n, x in (("player.py", "new"), ("player.py.old", "old"), ("page.html", "new"), ("page.html.old", "old")):
        (tmp_path / n).write_text(x)
    player.crashed(1000)
    player.crashed(10000)                                                                   # long ago: forgotten
    player.crashed(9000)                                                                    # the clock went back after the power cut
    assert (tmp_path / "player.py").read_text() == "new"                                    # two within an hour: not yet
    player.crashed(10500)
    assert (tmp_path / "player.py").read_text() == "old" == (tmp_path / "page.html").read_text() and not list(tmp_path.glob("*.old"))
    for t in range(5):
        player.crashed(20000 + t)                                                           # nothing left to go back to: no harm
    assert (tmp_path / "crashes.txt").read_text().split() == [str(20000 + t) for t in range(5)]


def test_handed_to_wiz_the_board_is_silent_until_taken_back(tmp_path, monkeypatch):
    import asyncio
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sundown.txt").write_text("")
    hw = SoftHw(1000)
    told = []
    hw.tell_pc = told.append
    conf = {"made": 0, "key": "K", "lamps": export.lamps(WIZ)[0]}
    p = player.Player(conf, hw)
    p.do({"free": "1"})
    assert p.state()["free"] and told == ["wiz 1 1000"]
    p.do({"set": "full", "room": ""})                                 # nothing else works meanwhile
    asyncio.run(p.pause(1))
    assert not p.own and not hw.sent
    assert player.Player(conf, hw).free                               # a power cut changes nothing
    p.toggle()                                                        # the button on the box takes them back
    assert not p.free and p.on and told[-1].startswith("wiz 0 ")
    hw.words = [b"wiz 1 2000 K", b"wiz 0 1500 K", b"wiz 0 3000 WRONG"]  # handed over on the PC; older and wrong ones don't count
    asyncio.run(p.pause(1))
    assert p.free and p.free_t == 2000 and told[-1] == "wiz 1 2000"
