"""The motion logic on simulated people (motion_lab.py): the order of the ways must hold also in worse worlds."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import motion_lab as lab  # noqa: E402
from motion import Flow, from_wiz  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))


@pytest.mark.parametrize("world", [{}, {"slow": 6.0}, {"still": 150.0}, {"leak": 0.3}])
def test_whole_flat_beats_room_by_room(world):
    plain = list(lab.score(*lab.WAYS["WiZ alone"], 3, 1, **world).values())
    flat = list(lab.score(*lab.WAYS["whole flat, corridor sensed"], 3, 1, **world).values())
    assert flat[0] > 55 and flat[1] < plain[1] / 3


def test_one_walk_step_by_step():
    f = Flow(("bedroom", "kitchen", "music"))
    f.event("bedroom", True, 0)
    f.event("bedroom", False, 60)
    assert f.lit(600) == ["bedroom"]                                   # sits still: nobody went through the corridor
    f.event("corridor", True, 1000)
    assert sorted(f.lit(1001)) == ["corridor"] and f.came == "bedroom"
    f.event("kitchen", True, 1006)
    assert "corridor" in f.lit(1007) and f.lit(1010) == ["kitchen"]     # arrived: the corridor goes off early
    f.event("corridor", True, 2000)                                    # goes out, nobody arrives anywhere
    f.event("kitchen", False, 2050)
    assert f.lit(2055) == ["corridor"] and f.lit(2061) == []


def test_what_the_lamps_push():
    assert from_wiz({"src": "wfsens", "state": True}) is True and from_wiz({"src": "intl", "state": False}) is False
    assert from_wiz({"src": "udp", "state": True}) is None and from_wiz({"src": "wfsens"}) is None


@pytest.mark.skipif(not shutil.which("micropython"), reason="micropython not installed")
def test_runs_on_the_board():
    code = "import motion; f = motion.Flow(('a', 'b')); f.event('a', True, 1); f.event('corridor', True, 9); print(f.lit(10))"
    out = subprocess.run(["micropython", "-c", code], cwd=Path(__file__).resolve().parents[1] / "app" / "device", capture_output=True, text=True)
    assert "corridor" in out.stdout and "a" in out.stdout, out.stderr


def test_signal_from_a_lamp():
    from motion_probe import signal
    names = {"a8bb50000001": "couch"}
    assert signal(b'{"method":"getPilot","result":{"mac":"a8bb50000001","rssi":-61,"state":false}}', names) == ("couch", -61)
    for junk in (b"test", b"[1]", b'{"result":{"mac":"x","rssi":-1}}', b'{"result":{"mac":"a8bb50000001"}}', b'{"result":5}'):
        assert signal(junk, names) is None


LAMPS = {f"{r}{n}": r for r, k in (("music", 4), ("bedroom", 4), ("kitchen", 3), ("corridor", 1)) for n in range(k)}


def walk(rnd, effect):
    """Ten visits of 30 s; a slowly drifting signal, `effect` dB more restless with somebody in the room."""
    lines, drift = [], {l: rnd.uniform(-70, -45) for l in LAMPS}
    for n, room in enumerate(("music", "corridor", "kitchen", "corridor", "bedroom") * 2):
        lines.append((n * 30.0, "YOU", room))
        for k in range(60):
            for l, r in LAMPS.items():
                drift[l] += rnd.gauss(0, 0.06)
                lines.append((n * 30 + k / 2 + 0.1, l, round(drift[l] + rnd.gauss(0, 0.8 + (effect if r == room else 0)))))
    return lines


def test_the_walk_is_judged_fairly():
    import random
    from motion_probe import judge
    rnd = random.Random(4)
    found = lambda e: [sum(bool(x) for x in judge(walk(rnd, e), LAMPS).values()) for _ in range(25)]
    nobody, somebody = found(0), found(2)
    print(nobody, somebody)
    assert sum(nobody) / 25 < 0.7 and max(nobody) <= 2 and min(somebody) >= 9
    assert set(judge(walk(rnd, 2)[:900], LAMPS).values()) == {None} and set(judge([], LAMPS).values()) == {None}


def test_a_walk_from_start_to_stop(tmp_path, monkeypatch):
    import json
    import socket
    import threading
    import time
    import motion_probe as M
    lamp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    lamp.bind(("127.0.0.1", 0))
    lamp.settimeout(5)
    got = []

    def answer():
        try:
            while True:
                data, frm = lamp.recvfrom(999)
                got.append(json.loads(data)["method"])
                lamp.sendto(b'{"method":"getPilot","result":{"mac":"a8bb50000001","rssi":-61}}', frm)
        except OSError:
            pass
    threading.Thread(target=answer, daemon=True).start()
    monkeypatch.setattr(M, "DATA", tmp_path)
    monkeypatch.setattr(M, "PORT", lamp.getsockname()[1])
    monkeypatch.setattr(M, "lan_broadcasts", lambda: ["127.0.0.1"])
    monkeypatch.setattr(M, "SECS", 2)
    monkeypatch.setattr(M, "lan_socket", lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    w = M.Walk()
    w.start([{"id": "a", "name": "couch", "room": "kitchen", "driver": "wiz", "mac": "a8:bb:50:00:00:01"}, {"id": "b", "address": "x"}])
    w.tap("kitchen")
    w.tap("nowhere")
    time.sleep(1)
    assert w.state()["on"] and w.state()["heard"] == 1 and w.state()["rooms"] == ["kitchen"] and w.room == "kitchen"
    time.sleep(1.6)
    assert not w.state()["on"] and w.state()["result"] == {"couch": None}                   # stops by itself
    text = (tmp_path / "motion_test.csv").read_text()
    assert "YOU,kitchen" in text and "couch,-61" in text and set(got) == {"getPilot"}      # it only ever asks
    lamp.close()


def test_rooms_without_a_corridor():
    f = Flow(("bedroom", "kitchen", "corridor"), None)
    f.event("bedroom", True, 0)
    f.event("bedroom", False, 60)
    assert f.lit(1500) == ["bedroom"]                                  # sits still, nobody anywhere else
    f.event("bedroom", True, 1600)
    f.event("kitchen", True, 1610)
    assert sorted(f.lit(1615)) == ["bedroom", "kitchen"]               # just walked over: not dark behind the heels
    f.event("kitchen", True, 1630)
    f.event("bedroom", False, 1660)
    assert f.lit(1661) == ["kitchen"]
    f.event("bedroom", True, 1700)
    assert "bedroom" in f.lit(1700)
    assert f.lit(1700 + 3601) == []


def test_live_listens_and_never_darkens_a_blind_room(monkeypatch):
    import asyncio
    import json
    import socket
    import motion_live as M
    monkeypatch.setattr(M, "LAMP_PORT", 38997)
    monkeypatch.setattr(M, "lan_broadcasts", lambda: [])
    now = [1000.0]
    monkeypatch.setattr(M, "time", type("Clock", (), {"monotonic": staticmethod(lambda: now[0])}))     # not asyncio's clock
    fx = [{"id": i, "room": r, "mac": "a8bb5000000%d" % n} for n, (i, r) in enumerate((("m", "music"), ("k", "kitchen"), ("c", "corridor")))]
    so = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    async def go():
        live = M.Live()

        async def says(n, src, state=True, method="syncPilot"):
            so.sendto(json.dumps({"method": method, "params": {"mac": "a8bb5000000%d" % n, "src": src, "state": state}}).encode(), ("127.0.0.1", 38997))
            await asyncio.sleep(0.05)
        await live.start(fx)
        for junk in (b"test", b"[1]", b'{"params":5}', b'{"method":"syncPilot","params":{"mac":"ffffffffffff","src":"wfsens","state":true}}'):
            so.sendto(junk, ("127.0.0.1", 38997))
        await says(0, "intl", False)                                   # before anybody was noticed: means nothing
        await says(0, "udp")
        assert live.dark() == set() and set(live.state()["rooms"].values()) == {"waiting"}
        await says(0, "wfsens")
        now[0] += 30
        await says(1, "wfsens")
        await says(0, "intl", False)
        assert live.dark() == {"music"} and live.pushed == ["m", "k", "m"]
        assert live.state()["rooms"] == {"music": "empty", "kitchen": "moving", "corridor": "waiting"}     # the corridor keeps its light
        await says(0, "wfsens")
        assert live.dark() == set()
        await live.stop()
        assert live.dark() == set() and live.state() == {"on": False, "error": None}
        await live.start(fx)                                           # and again: the port is free, everything forgotten
        assert live.on and live.state()["rooms"]["music"] == "waiting"
        await live.stop()
    asyncio.run(go())
    so.close()
