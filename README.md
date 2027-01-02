# STROBOCOP · UNIT SC-808

Local light control for KP's room: Govee bulbs driven straight from the PC over Bluetooth.
No Govee app, no cloud, no account. A PC app plus a phone remote with the same controls.

- **MOOD**: lighting curves over the evening (intensity, warmth, colour) with soft drift and breathing.
- **RAVE**: follows the music. FX layers per fixture group (stab, flag run, chase, pulse, strobe, drift),
  triggered by kick / snare / hat / bar, synced across fixtures serial, parallel, bounce or random,
  with phase spread and stab-to-smooth decay. Executors for hits (white hit, blackout, ...).

## Run it (Windows)

1. Download this repo (green **Code** button > Download ZIP) and unzip it somewhere, e.g. `Documents\Strobocop`.
2. Double-click `desktop\Strobocop.bat`. The first start installs Python parts (a few minutes).
   When you start it by hand and GitHub has a newer version, it shows its number and one line on what changed and
   installs it only if you press **Y**. The hidden start at Windows sign-in never updates. Your settings in `desktop\DATA`
   are never touched.
3. Windows Firewall asks about Python: allow **Private networks** only. That lets your phone connect at home.
4. The control page opens in your browser. The **PHONE REMOTE** box shows a link: open it on your phone
   (same Wi-Fi) and "Add to Home Screen". The link holds a pairing key, so other devices on the
   network can't control the lights without it.

It starts in **simulator** mode: nothing is sent to bulbs until `desktop\DATA\fixtures.json` is set up.

## Connect the bulbs

1. Close the Govee app on your phone (it can hold the Bluetooth connection).
2. In the `desktop` folder, open a command window (type `cmd` in Explorer's address bar) and run
   `app\.venv\Scripts\python.exe app\ble_probe.py`. Each lamp blinks, then tries red, green and blue;
   you answer y/n after each and type a name. Govee sensors are skipped.
3. It writes `desktop\DATA\fixtures.json`. Start `Strobocop.bat` again: it replaces the running copy
   and drives the real lamps.

## Layout

```
desktop/Strobocop.bat        launcher (sets up Python the first time)
desktop/app/updater.py       asks before installing a newer version (app/WHATSNEW: its one line, set with every VERSION)
desktop/app/server.py        local web server + show loop (40 fps)
desktop/app/engine.py        MOOD curves and RAVE layer engine -> one colour per fixture
desktop/app/audio.py         kick detection from PC sound (loopback) or a mic
desktop/app/drivers/         sim (no hardware) and govee_ble
desktop/app/static/          the control page (PC and phone)
desktop/DATA/                your settings, pairing key, log (not in git)
desktop/app/ble_probe.py     finds bulbs, tests them, writes DATA/fixtures.json
```

## SUNDOWN

Press **☾ SUNDOWN** in the header to turn it on. Every evening it then takes over the lamps by itself, whatever mode you are in:
it starts fading in (default 30 min) before sunset, owns the lamps by the time it is dark, then goes from daylight white through
incandescent and candle to dark red at bedtime, and fades out over 20 minutes after bedtime. It is one continuous curve, with no steps at the colour stops.
Touching any control after bedtime brings your lights back. The lamps have a dimmest level, so the very last moment is a tiny step to off.

## MASTER

One brightness (1-100 %) for all lamps in every mode, at the top of every page and the same in all open windows. It is applied last
and kept after a restart. Each mode's own settings (Sundown's EVENING LEVEL, WORK LEVEL, a look's RANGE) only shape that mode below it.
- BLACKOUT and ALL OFF stay dark whatever MASTER says; moving it never switches lights on.
- VACATION and the sync check use at least 40 %. When the lamps fall back to SUNDOWN by themselves, a lower MASTER is raised to 40 %.
- The mark at 85 % is the usual light. SUNDOWN is as bright there as its warm colour allows early in the evening and gets darker towards
  bedtime. Above the mark the white LEDs join in: brighter, but whiter. After 3 hours it goes back to the mark.
- QUICK LIGHT follows it too, but never goes below a faint glow. Lamp tests ignore it: they measure the lamp.

## VACATION

HOME > Away. The flat looks lived in: someone seems to move through the rooms, and every evening is different (cooking, film,
home late, out for a while, quiet). QUIET / NORMAL / BUSY sets how often something changes. *Preview an evening in 90 seconds*
plays tonight on the lamps, tap again for the next days. Picking a scene or starting a show ends VACATION. If everything was
switched off while it is on, the lamps come back after an hour.

## Running unattended

- An error in a mode: after 5 s the lamps go back to SUNDOWN (or its factory curve). A show with no music does so after 10 min.
- A crash: STROBOCOP starts itself again within seconds. A restart of the PC: it starts at login, keeps VACATION if it was on,
  and starts with SUNDOWN instead of a show. After a power cut the lamps stay dark until someone
  logs in to Windows on the PC.
- Settings are saved as a whole, with a last good copy (`state.json.bak`, `fixtures.json.bak`).
- Tests: `python -m pytest desktop/tests`

## SUNDOWN, VACATION and simple light control without the PC (new, not yet tried on a real device)

A small ESP32 board with Bluetooth (for example an M5Stack Atom Lite) can run the everyday light by itself: no PC, no cloud.
Plug it in and double-click `desktop\app\SetupDevice.bat`. It asks which board and which Wi-Fi, writes MicroPython and a year of
evenings, plays a 90 s preview, and shows a QR code for the phone page. Once is enough: after that STROBOCOP keeps it up to date
over Wi-Fi. Only a new Wi-Fi password or a new board needs the setup again.
- **Updates:** while STROBOCOP runs, new versions, lamps and SUNDOWN changes reach the board by themselves within a few minutes, never
  during a show. Every file is signed with a secret that was written over USB. A version that doesn't run is taken back after three tries.
- **Phone page** (home Wi-Fi only, needs the key from the link; PLAY > Away shows the link by number): pick a room or all, then
  brightness, any colour from a circle, white, scenes, slow colour change, a sleep timer, lights out earlier or later tonight, back to
  Sundown, or vacation lights. It is what the phone link and its QR code open, and it needs no PC; "All controls" leads to STROBOCOP
  while the PC is on. A link saved before 0.51 goes through the PC: scan the QR code once more. A room set by hand returns to
  Sundown after 12 h. WiZ lamps are all told at the same moment; Bluetooth lamps one after the other.
- **With STROBOCOP running on the PC** whoever touches the lights last has them: a tap on the phone page takes the lamps, a change in
  STROBOCOP takes them back. When STROBOCOP quits, the board goes on at once; after a crash or power cut of the PC, after about 45 s.
  A bedtime moved for tonight, there or here, counts on both. Rooms set by hand on the phone page stay when the PC is switched on.
- **Without the router** it goes on by itself with the Bluetooth lamps. WiZ lamps and the phone page need the Wi-Fi.
- Shows to the music stay on the PC.
- Time comes from Wi-Fi, or from the board's battery clock if it has one. With neither, evenings shift by as long as the power was gone.
- After a power cut it carries on by itself. A lamp out of reach is skipped and tried again; a hanging board restarts itself.
- **Hand the lamps to the WiZ app** (PC HOME page and the M5Stack page): neither sends the lamps anything, until you
  take them back there (the M5Stack's button takes them back too).
- Hold the button half a second: on / off. Green = working, orange = a lamp doesn't answer, blue = time not confirmed, dark = off.
- Both pages must also run on Safari 15.6 (old tablets).
- Lamp addresses and the Wi-Fi password are only on the PC and, readable, on the board. The page is plain HTTP inside the home Wi-Fi.
- Wall switch: off, wait two to five seconds, on = that room has light for 5 minutes in the look of SUNDOWN, whatever else is on. On VACATION: full
  white for an hour. WiZ lamps only, with the PC or the board, during shows too.
- VACATION has no TV flicker, so the bulbs get few commands. Uses MicroPython and aioble (both MIT).

## An album with its own light

ADVANCED > SET on the PC: paste the album's folder, ADD ALBUM, LOAD, PLAY. The PC listens to the files itself (tempo, loudness,
new sounds); nothing is sent anywhere. The copy is\nnever louder than full level, and a folder with a mix and its single tracks gives both to pick from. A `lightshow.json` in the folder (see `desktop/app/albumshow.py`) says which colours and
movements each track gets; without it the album plays in slow red embers. A continuous mix (one file) gets its parts from a
`"start": "4:05"` on each track in that file, or from the single tracks beside it (the PC finds them). The converted copy lives in `desktop\DATA\albums`.

## If the phone page does not open

1. The phone must be on the home Wi-Fi, with any VPN off (Proton VPN: turn on "Allow LAN connections").
2. The address starts with `http://`, not `https://` (in Brave: turn off "Always use secure connections" for it).
3. Try `http://strobocop.local` on a phone that opened it under that name once.
4. Otherwise the router handed out new numbers: in the router's app, find "strobocop" and use its number, or scan the QR code in
   SETUP > TESTS & PHONE again.
5. For good: in the router, give "strobocop" and the PC a fixed address. Then no link ever changes.

Light without any page: switch the lamp off at the wall, wait 2 to 5 seconds, switch it on.

## Who can get in

- Nothing is reachable from the internet: no cloud, no open router port. Do not forward ports to the PC or the board.
- In the home Wi-Fi, the PC page and the board page need the key from their link. Whoever has the link has full control.
- On the PC itself no key is needed, but websites in its browser are refused.
- The lamps themselves have no lock: WiZ bulbs obey anyone in the Wi-Fi, Govee bulbs anyone in Bluetooth range.

## App window

STROBOCOP opens in its own window (Edge or Chrome in app mode, no tabs or address bar). Closing the window leaves it
running in the background; the icon next to the clock opens it again or quits it.

## RAVE

Effects work like a lighting desk: a FORM (bump, pulse, sine, ramp, random, hold) runs on the beat clock and is spread
over a group's lamps by PHASE, with WIDTH, WINGS, BLOCKS, ODD/EVEN and CHASE STEP. Colours come from a PALETTE, kept
separate from the look, so any look works with any colours. Layers stack HTP (highest level wins).
There are ten test looks in LOOKS: KICK BUMP, PING PONG, ODD / EVEN, OFFBEAT, CLAP 2 & 4, CENTRE OUT, COLOUR WAVE,
BREATHE, WASH + SPARKLE and WAVE + KICK.
Buttons: STAB, STROBE, BUILD (an 8-bar riser that drops by itself), DROP, NEXT COLOUR, FREEZE, WHITE HIT, BLACKOUT.

Tempo and beat are found automatically (AUTO): StroboCop looks at the last 8 s of bass and finds the repeat that fits best, so a missed kick or a hi-hat doesn't throw it. It locks within about 5 s of a steady kick and follows tempo changes. TAP is optional: it marks beat one; tapping 3 or more times sets the tempo and switches to MANUAL.
*Lamp delay compensation* runs the show slightly ahead, so hits land on the beat.

Audio: PC SOUND (what the PC plays) or INPUT (any interface, e.g. a Scarlett: pick the device and the channel your mic is on).
The square next to AUDIO INPUT flashes on every detected kick.

## Lamp speed (Bluetooth bulbs are slow)

Govee Bluetooth bulbs crossfade into every change by themselves and follow only a few changes a second.
LAMP TEST steps from 1 to 8 changes a second. Note the fastest rate where each lamp still shows clean colours,
then set it under LAMPS & GROUPS → LAMP SPEED. RAVE then gives each lamp changes only on a note grid it can
follow at the current BPM, so looks, STROBE and BUILD all stay clean and the lamps stay together.

## Not done yet

- The full mockup UI (curve editor, FX matrix, pixel fonts). The current page is a working control surface.
- Phone as microphone: browsers only allow the mic on HTTPS, so this needs a local certificate step.
- Matter for the H600Cs, if Bluetooth turns out too slow for them.

## Rotation

In RAVE, ROTATION plays a set of looks and colours in turn. Tick the looks and the colours you want, pick 4/8/16/32/64 bars and NEXT (in order) or RANDOM, and switch ROTATION ON. Changes land on the phrase line, counted from beat one, and the panel shows how many bars are left. Tapping a look by hand still works; the rotation carries on from it at the next phrase.

## Auto DJ

On by default in RAVE when a sound input is running. No steady beat for 2 bars (breakdown) → the ambient look (TIDE unless you pick another DEEP look). Kicks back (two in a row, the drop) → the look from before, at once, with an optional white flash. Silence → the lights fade to dark over 16 bars in one smooth curve, and fade back in over 4 bars when sound returns. The rotation waits while the ambient look holds.

## Screens (0.11)

PLAY is for during a set: the stage with the lamps glowing live, look tiles with a small moving preview of each look,
colours, the phrase ring with NOW (red) and NEXT (green), AUTO DJ status and the pads. Tiles: PLAY NOW switches at once,
CUE NEXT turns a look green and it plays on the next phrase (GO NOW: right away). BUILD and DROP land on the next 1.

SETUP is for before the set: LOOK EDITOR (the look drawn as one line per lamp), COLOURS, ARRANGE, ROTATION & AUTO DJ,
LAMPS & GROUPS, SOUND INPUT, SUNDOWN (the evening light curve) and TESTS.

## Arrange

A sequence of sections (look + colours + 2-64 bars) played in order, like a sequencer. It starts on the bar you switch it on
and loops. Mark a section DROP and every drop (DROP pad, or AUTO DJ hearing the kicks come back) jumps there on the 1.
ARRANGE wins over ROTATION. 24 preset looks: 12 DEEP, 12 DRIVE.
