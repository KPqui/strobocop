"""The stand-alone device: the plan the PC writes, and the player in the real MicroPython (skipped if not installed)."""
import datetime
import json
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


@pytest.fixture(autouse=True)
def berlin(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_plan_is_off_by_day_and_at_the_end():
    lines = [tuple(map(int, x.split())) for x in export.plan_lines(FX, {}, FIRST, 14)]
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


@pytest.mark.skipif(not shutil.which("micropython"), reason="micropython not installed")
@pytest.mark.parametrize("wifi,battery", [("wifi", "none"), ("none", "battery"), ("none", "none")])
@pytest.mark.parametrize("seed", [1, 2])
def test_a_week_with_power_cuts(tmp_path, wifi, battery, seed):
    lines = export.plan_lines(FX, {}, FIRST, 7)
    start = int(time.mktime((2027, 1, 10, 11, 0, 0, 0, 0, -1)))
    conf = export.conf(FX, "other", None, start)
    for l in conf["lamps"]:                                                 # one brightness scale, to compare with the plan
        l["bri_scale"] = 100
    (tmp_path / "plan.txt").write_text("\n".join(lines) + "\n")
    (tmp_path / "conf.json").write_text(json.dumps(conf))
    out = subprocess.run(["micropython", str(APP.parent / "tests" / "device_sim.py"), str(APP / "device"), str(seed), wifi, battery,
                          str(start + 9 * 86400)], cwd=tmp_path, capture_output=True, text=True, timeout=110)
    assert out.returncode == 0, out.stdout[-500:] + out.stderr[-2000:]
    r = json.loads(out.stdout.strip().splitlines()[-1])
    print(wifi, battery, seed, r)
    assert r["cuts"] >= 4 and r["end"] == [0] * 6                           # over: everything off
    assert r["per_lamp_day"] < 500                                          # commands per lamp and day
    if "wifi" == wifi or battery == "battery":
        assert r["wrong_pct"] < 3 and r["day_on_min"] < 60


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
    monkeypatch.setattr(SD, "tool", tool)
    monkeypatch.setattr(SD, "find_port", lambda: "COM9")
    monkeypatch.setattr(SD, "wifi_profiles", lambda f: {"Home": "secret"})
    monkeypatch.setattr(SD.time, "sleep", lambda s: None)
    monkeypatch.setattr(SD.urllib.request, "urlretrieve", lambda u, f: Path(f).write_bytes(b"x"))
    seen = []
    mk = SD.tempfile.mkdtemp
    monkeypatch.setattr(SD.tempfile, "mkdtemp", lambda: seen.append(mk()) or seen[-1])
    answers = iter(["2", "", "y", "1", "y"] if yes else ["2", "3", "n"])
    monkeypatch.setattr("builtins.input", lambda *_: next(answers))
    if not yes:
        with pytest.raises(SystemExit):
            SD.main()
        assert not any("erase" in c for c in calls)
        return
    SD.main()
    assert list(sent) == [":player.py", ":hardware.py", ":plan.txt", ":conf.json", ":main.py"]      # starts by itself only at the end
    conf = json.loads(sent[":conf.json"])
    assert conf["wifi"] == {"ssid": "Home", "key": "secret"} and conf["pins"]["neopixel"] == 35 and len(conf["lamps"]) == 6
    assert not Path(seen[0]).exists() and "secret" not in capsys.readouterr().out


@pytest.mark.skipif(not shutil.which("micropython"), reason="micropython not installed")
def test_preview_and_button(tmp_path):
    out = subprocess.run(["micropython", str(APP.parent / "tests" / "device_preview.py"), str(APP / "device")], cwd=tmp_path,
                         capture_output=True, text=True, timeout=30)
    assert "PREVIEW OK" in out.stdout, out.stdout[-800:] + out.stderr[-1500:]
