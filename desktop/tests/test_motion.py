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


def test_recorder_lines():
    from motion_probe import row
    names = {"a8bb50000001": "couch"}
    push = b'{"method":"syncPilot","params":{"mac":"a8bb50000001","rssi":-55,"src":"wfsens","state":true,"dimming":50}}'
    assert row(push, names, 1.234) == [1.23, "couch", "wfsens", 1, -55]
    assert row(b'{"method":"getPilot","result":{"mac":"a8bb50000001","rssi":-61,"state":false}}', names, 2) == [2, "couch", "", 0, -61]
    assert row(b"test", names, 1) is None and row(b'{"method":"syncPilot","params":{"mac":"x"}}', names, 1) is None and row(b"[1]", names, 1) is None
