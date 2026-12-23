"""PC side of updates over Wi-Fi: new versions, lamps and evenings go to the stand-alone device without USB.

Both sides know a secret (written over USB by setup_device.py, never sent). The device proves that it knows it before
it gets anything, and takes only files that are signed with it. player.py has the other half."""
import datetime
import hashlib
import hmac
import json
import secrets
import urllib.request
from pathlib import Path

from . import export

HERE = Path(__file__).resolve().parent
CODE = ("player.py", "hardware.py", "page.html")
DAYS = 366


def sign(secret, *parts):
    return hmac.new(secret.encode(), " ".join(map(str, parts)).encode(), hashlib.sha256).hexdigest()


def fingerprint(fixtures, state, today=None):
    """Changes when the device should get something new; also once a month, so it always has most of a year ahead."""
    sl = {k: v for k, v in (state.get("sleep") or {}).items() if k not in ("tonight", "auto")}
    vac = {k: v for k, v in (state.get("vacation") or {}).items() if k in ("bed_h", "morning", "lively")}
    x = [str(today or datetime.date.today())[:7], export.lamps(fixtures)[0], sl, vac]
    h = hashlib.sha256(json.dumps(x, sort_keys=True).encode())
    for f in (*CODE, "export.py", "../vacation.py"):           # the last two work out the evenings
        h.update((HERE / f).read_bytes())
    return h.hexdigest()[:16]


def files(fixtures, state):
    today = datetime.date.today()
    text = lambda lines: ("\n".join(lines) + "\n").encode()
    return {**{f: (HERE / f).read_bytes() for f in CODE},
            "lamps.json": json.dumps(export.lamps(fixtures)[0]).encode(),
            "plan.txt": text(export.plan_lines(fixtures, state, today, DAYS)),
            "sundown.txt": text(export.sundown_lines(state, today, DAYS))}


def push(base, secret, fixtures, state):
    """True = the device got something new and restarts, False = it was up to date. Raises if it can't be done."""
    def ask(path, data=None):
        with urllib.request.urlopen(urllib.request.Request(base + path, data=data), timeout=60) as r:
            return json.loads(r.read())
    c = secrets.token_hex(16)
    hello = ask(f"/hello?c={c}")
    nonce = str(hello["nonce"])
    if not hmac.compare_digest(str(hello["proof"]), sign(secret, "hello", c, nonce)):
        raise ValueError("a device that doesn't know the secret")
    fp = fingerprint(fixtures, state)
    if hello["fp"] == fp:
        return False
    for name, data in files(fixtures, state).items():
        sha = hashlib.sha256(data).hexdigest()
        if not ask(f"/put?name={name}&len={len(data)}&sha={sha}&mac={sign(secret, 'put', nonce, name, len(data), sha)}", data).get("ok"):
            raise ValueError(f"{name} did not arrive whole")
    return bool(ask(f"/commit?fp={fp}&mac={sign(secret, 'commit', nonce, fp)}", b"").get("ok"))
