"""Starts player.py. If a version that came over Wi-Fi doesn't run, the one before comes back after three tries.
This file is the only one that is never replaced over Wi-Fi."""
import os
import sys
import time


def rescue():
    try:
        with open("trial.txt") as f:           # player.py removes it once the new version has run for a minute
            n = int(f.read() or 0)
    except (OSError, ValueError):
        return
    if n < 3:
        with open("trial.txt", "w") as f:
            f.write(str(n + 1))
        return
    for name in os.listdir():
        if name.endswith(".old"):
            os.rename(name, name[:-4])
    os.remove("trial.txt")


try:
    rescue()
    import player
    player.main()
except KeyboardInterrupt:                      # the PC talks to it over USB
    raise
except Exception as ex:
    import machine
    sys.print_exception(ex)
    time.sleep(10)
    machine.reset()
