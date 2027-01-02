"""Installs a newer STROBOCOP only on a Y.

Strobocop.bat downloads GitHub's main into a temp folder and calls this with that folder's "desktop". Nothing in there
runs before the Y: this file and the launcher are the ones already on the PC."""
import shutil
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parent
WAIT = 30                                          # s: no answer = keep what is here


def line(path):
    """The first line of a file, printable and short ("" = no such file)."""
    try:
        first = (path.read_text(encoding="utf-8", errors="replace").strip().splitlines() or [""])[0]
    except OSError:
        return ""
    return "".join(c for c in first if c.isprintable())[:200]


def pressed_y():
    import msvcrt                                  # Windows only, like the launcher
    while msvcrt.kbhit():
        msvcrt.getwch()                            # keys pressed before the question are no answer
    end = time.monotonic() + WAIT
    while time.monotonic() < end:
        if msvcrt.kbhit():
            return msvcrt.getwch() in ("y", "Y")
        time.sleep(0.05)
    return False


def main(new, app=APP, ask=pressed_y):
    version, old = line(new / "app" / "VERSION"), line(app / "VERSION")
    if not version:
        print("  The download is not complete - starting the version you have.")
        return
    if version == old:
        print(f"  Up to date ({old})")
        return
    if old:                                        # (without one there is nothing to keep: install)
        print(f"\n  Version {version} is ready. You have {old}.")
        print(f"  New: {line(new / 'app' / 'WHATSNEW') or 'no description'}")
        print(f"  Press Y to install it. Any other key, or {WAIT} s of waiting, keeps {old}.")
        if not ask():
            print(f"  Keeping {old}.")
            return
    shutil.copytree(new / "app", app, dirs_exist_ok=True, ignore=shutil.ignore_patterns("VERSION", ".venv"))
    shutil.copy2(new / "Strobocop.bat", app.parent / "Strobocop.new.bat")     # the launcher swaps itself at its end
    shutil.copy2(new / "app" / "VERSION", app / "VERSION")                    # last: a broken copy is asked about again
    print(f"  Updated to {version}")


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]))
    except Exception as ex:                        # the lights matter more than the update
        print("  Update failed:", ex, "- starting what is there.")
