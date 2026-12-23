"""WALKING TEST (experiment, /walk on the phone): does the Wi-Fi signal of the WiZ lamps show where somebody is?

For five minutes it asks every lamp twice a second how strong its Wi-Fi signal is, while somebody walks around and taps the
room they are in. It only asks: no lamp is changed, and nothing in the WiZ app is needed. DATA/motion_test.csv holds
seconds, lamp or "YOU", signal or room; it stays on this PC."""
import csv
import json
import socket
import threading
import time
from pathlib import Path

from drivers.wiz import PORT, lan_broadcasts, lan_socket, norm_mac

DATA = Path(__file__).resolve().parent.parent / "DATA"
SECS = 300
ARRIVE = 3                            # s after a tap that don't count: still on the way


def signal(data, names):
    """(lamp, signal in dB) from what a lamp answered, or None."""
    try:
        r = json.loads(data).get("result") or {}
        lamp = names.get(norm_mac(r.get("mac")))
        return (lamp, int(r["rssi"])) if lamp else None
    except (ValueError, AttributeError, KeyError, TypeError):
        return None


def judge(lines, lamps):
    """What the walk showed. lines = [(s, "YOU", room) or (s, lamp, signal)], lamps = {lamp: room}.
    A lamp follows you if its signal is stronger, weaker or more restless in EVERY visit to its room than in all other rooms."""
    taps = [(t, r) for t, who, r in lines if who == "YOU"]
    end = max((x[0] for x in lines), default=0)
    out = {}
    for lamp, home in lamps.items():
        mine = [(t, v) for t, who, v in lines if who == lamp]
        here, away = [], []
        for (a, room), b in zip(taps, [t for t, _ in taps[1:]] + [end]):
            x = [v for t, v in mine if a + ARRIVE <= t < b]
            if len(x) >= 16:
                (here if room == home else away).append((sum(x) / len(x), sum(abs(p - q) for p, q in zip(x, x[1:])) / (len(x) - 1)))
        if len(here) < 2 or len(away) < 3:
            out[lamp] = None                                   # not enough visits to say anything
            continue
        out[lamp] = any(min(x[k] for x in p) - max(x[k] for x in q) >= least
                        for k, least in ((0, 2.0), (1, 0.5)) for p, q in ((here, away), (away, here)))
    return out


class Walk:
    def __init__(self):
        self.on, self.lines, self.lamps, self.room, self.result, self.t0 = False, [], {}, None, None, 0

    def start(self, fixtures):
        if self.on:
            return
        fx = [f for f in fixtures if f.get("mac") and (f.get("driver") == "wiz" or str(f.get("model", "")).upper().startswith("WIZ"))]
        names = {norm_mac(f["mac"]): f.get("name") or f["id"] for f in fx}
        self.lamps = {f.get("name") or f["id"]: f.get("room") or "music" for f in fx}
        self.lines, self.room, self.result, self.t0, self.on = [], None, None, time.monotonic(), True
        threading.Thread(target=self.listen, args=(names, self.t0), daemon=True).start()

    def listen(self, names, t0):
        ask = json.dumps({"method": "getPilot", "params": {}}).encode()
        try:
            with lan_socket() as so:
                so.settimeout(0.1)
                nets, due = lan_broadcasts(), 0
                while self.on and self.t0 == t0 and time.monotonic() - t0 < SECS:
                    if time.monotonic() >= due:
                        due = time.monotonic() + 0.5
                        for bc in nets:
                            try:
                                so.sendto(ask, (bc, PORT))
                            except OSError:
                                pass
                    try:
                        x = signal(so.recvfrom(4096)[0], names)
                    except (socket.timeout, OSError):
                        continue
                    if x:
                        self.lines.append((round(time.monotonic() - t0, 2), *x))
        finally:
            if self.t0 == t0:
                self.stop()

    def tap(self, room):
        if self.on and room in self.lamps.values() and room != self.room:
            self.room = room
            self.lines.append((round(time.monotonic() - self.t0, 2), "YOU", room))

    def stop(self):
        if not self.on:
            return
        self.on, lines = False, sorted(self.lines)
        self.result = judge(lines, self.lamps)
        try:
            with open(DATA / "motion_test.csv", "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows([["t", "who", "signal or room"]] + lines)
        except OSError as ex:
            print("walking test not saved:", ex)

    def state(self):
        now = time.monotonic() - self.t0
        return {"on": self.on, "left": max(0, round(SECS - now)) if self.on else 0, "room": self.room, "result": self.result,
                "rooms": sorted(set(self.lamps.values())), "lamps": self.lamps,
                "heard": len({x[1] for x in self.lines[-400:] if x[1] != "YOU" and x[0] > now - 6}) if self.on else 0}


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Walking test</title>
<style>body{margin:0;background:#0d1018;color:#f3ecdf;font:400 18px/1.4 system-ui,sans-serif}main{max-width:480px;margin:auto;padding:18px 16px;display:grid;gap:16px}
h1{font:600 26px Georgia,serif;margin:0;color:#e9d3a8}p{margin:0;color:#b9b3a8}#rooms{display:grid;gap:10px}button{font:inherit;color:inherit;background:#1d1a24;border:1px solid #5b4a30;border-radius:14px;min-height:60px;padding:8px}
#rooms button{min-height:92px;font-size:24px}.on{background:#d8b483!important;color:#1b1510}#t{font-size:40px;color:#e9b872}[hidden]{display:none!important}a{color:#e9b872}</style>
<main><h1>Do the lamps notice me?</h1><p id="say" role="status"></p><b id="t" hidden></b><div id="rooms"></div><button id="go">Start, 5 minutes</button><div id="res"></div><a href="/?all=1">Back to StroboCop</a></main>
<script>const $=i=>document.getElementById(i);let S={};
async function ask(q){try{const r=await fetch('/walk/state'+(q||''),{method:q?'POST':'GET'});if(!r.ok)throw 0;S=await r.json();draw()}catch(e){$('say').textContent='No answer from StroboCop on the PC.'}}
const cap=x=>x[0].toUpperCase()+x.slice(1);
function draw(){const m=S.left/60|0;$('t').hidden=!S.on;$('t').textContent=m+':'+String(S.left%60).padStart(2,'0');$('go').textContent=S.on?'Stop':S.result?'Try again':'Start, 5 minutes';
$('say').textContent=S.on?(S.room?`You are in: ${cap(S.room)}. Stay about 30 seconds, then go on. Tap the next room when you walk in. `:'Tap the room you are in now. ')+(S.heard?`${S.heard} of ${Object.keys(S.lamps).length} lamps answer.`:'Waiting for the lamps ...'):S.result?'':'Walk through the rooms, about 30 seconds each, every room at least twice. No lamp is changed.';
if($('rooms').childElementCount!=(S.on?S.rooms.length:0))$('rooms').replaceChildren(...(S.on?S.rooms:[]).map(r=>{const b=document.createElement('button');b.textContent=cap(r);b.dataset.r=r;b.onclick=()=>ask('?room='+encodeURIComponent(r));return b}));
for(const b of $('rooms').children)b.className=b.dataset.r==S.room?'on':'';
const R=S.on?null:S.result;$('res').replaceChildren();if(R){const e=Object.entries(R),ok=e.filter(x=>x[1]).length,no=e.filter(x=>x[1]===null).length,add=t=>{const p=document.createElement('p');p.textContent=t;$('res').append(p)};
add(!e.length?'No WiZ lamps are set up.':no==e.length?'Too few visits or answers to say anything. Visit every room at least twice.':`${ok} of ${e.length} lamps followed you.`+(ok&&ok<3?' One or two can be chance.':''));
for(const [l,x] of e)add(`${cap(S.lamps[l])}, ${l}: ${x===null?'too few visits':x?'followed you':'no sign'}`)}}
$('go').onclick=()=>ask(S.on?'?stop=1':'?start=1');ask();setInterval(()=>document.hidden||ask(),1000);</script></html>"""
