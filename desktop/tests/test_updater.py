"""The launcher installs nothing without a Y."""
import sys
import types
from pathlib import Path

import pytest

DESKTOP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DESKTOP / "app"))
import updater  # noqa: E402


def tree(root, files):
    for name, body in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(body)
    return root


def all_of(root):
    return {str(p.relative_to(root)): p.read_text() for p in sorted(root.rglob("*")) if p.is_file()}


def setup(tmp_path, have="1.0\n", offered="1.1\n"):
    mine = tree(tmp_path / "pc", {"app/server.py": "old", "app/.venv/x": "mine", "DATA/s.json": "{}", "Strobocop.bat": "old"})
    if have:
        (mine / "app" / "VERSION").write_text(have)
    new = tree(tmp_path / "download", {"app/server.py": "new", "app/device/player.py": "new", "Strobocop.bat": "new",
                                       "app/WHATSNEW": "1.1: brighter\x1b[2J\nsecond line"})
    if offered:
        (new / "app" / "VERSION").write_text(offered)
    return mine, new


def test_a_y_installs(tmp_path, capsys):
    mine, new = setup(tmp_path)
    updater.main(new, mine / "app", ask=lambda: True)
    got = all_of(mine)
    assert got["app/server.py"] == got["app/device/player.py"] == got["Strobocop.new.bat"] == "new"
    assert got["app/VERSION"] == "1.1\n" and got["app/.venv/x"] == "mine" and got["DATA/s.json"] == "{}"
    assert got["Strobocop.bat"] == "old"                                 # it swaps itself at its own end
    out = capsys.readouterr().out
    assert "1.1: brighter[2J" in out and "\x1b" not in out and "second line" not in out


@pytest.mark.parametrize("have,offered", [("1.0\n", "1.1\n"), ("1.1\n", "1.1\n"), ("1.0\n", None)])
def test_without_a_y_not_one_file_changes(tmp_path, have, offered):
    mine, new = setup(tmp_path, have, offered)
    before, asked = all_of(mine), []
    updater.main(new, mine / "app", ask=lambda: asked.append(1) and False)
    assert all_of(mine) == before and len(asked) == (offered == "1.1\n" and have != offered)


def test_a_first_install_just_installs(tmp_path):
    mine, new = setup(tmp_path, have=None)
    updater.main(new, mine / "app", ask=lambda: pytest.fail("nothing to keep, nothing to ask"))
    assert (mine / "app" / "VERSION").read_text() == "1.1\n"


def test_only_a_y_pressed_after_the_question_counts(monkeypatch):
    def keys(before, after):
        queue, later = list(before), list(after)

        def kbhit():
            if not queue and later and later[0] is None:     # None = the question is out: now the person types
                later.pop(0)
                queue.extend(later)
                return False
            return bool(queue)
        monkeypatch.setitem(sys.modules, "msvcrt", types.SimpleNamespace(kbhit=kbhit, getwch=lambda: queue.pop(0)))
        monkeypatch.setattr(updater, "WAIT", 0.2)
        return updater.pressed_y()
    assert keys("", [None, "y"]) and keys("", [None, "Y"])
    assert not keys("", [None, "n"]) and not keys("", [None, "\r"]) and not keys("", [])      # no answer = no
    assert not keys("y", [])                                                                   # typed too early


def test_the_launcher_leaves_installing_to_the_updater():
    bat = (DESKTOP / "Strobocop.bat").read_text()
    assert "Copy-Item" not in bat and "updater.py" in bat
    assert bat.index('"%~1"=="--background" goto ready') < bat.index("Invoke-WebRequest")


def test_every_version_says_what_is_new():
    version = (DESKTOP / "app" / "VERSION").read_text().strip()
    assert (DESKTOP / "app" / "WHATSNEW").read_text().startswith(version + ": ")
