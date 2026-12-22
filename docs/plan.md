# Plan and state

Shared notes for anyone working on StroboCop. Decisions with reasons live in decisions.md.

## Where it stands (0.50)
- BASIC pages in the brass look: HOME, PLAY, MUSIC. ADVANCED (old full controls) and SETUP sit beside them.
- HOME: whole flat and rooms on/off; a closed room is just its switch, an opened room shows lamps, quick lights,
  ROOM SETUPS (which lamps are on, found by lamp-name words: bedroom couch reading / bed reading, kitchen reading /
  cosy with "main" out) and ROOM MOODS (Cook, Dinner, Movie, Read, Night light). Tonight (Sundown), scenes.
- PLAY: house tricks over the whole flat (engine._house: WAVE la-ola, SPIN crescendo, ROULETTE that lands on a
  room; server.house_result keeps that room in a cosy glow, the rest off) and Away (vacation).
- MUSIC: live strip (start, level vs threshold, kick, BPM, bars-to-change ring, TAP, 1, input, change
  both/patterns/colours/alternate, 8/16/32/64 bars, play now / cue next), picked patterns (CALM/GROOVE/PEAK) left,
  picked colours right, "edit selection" dialog (= rotation lists, rotate.picked), live buttons: Build-up (hit
  BUILD TO NEXT, drops on the 1 of the next rotation change), Strobe, Trippy (psy WHEEL), Blackout. "More" holds
  the mood triangle, punch, rooms taking part, sync check and the link to recorded sets.
- Safety nets: no music for 10 min in RAVE -> Sundown; Crate Boy stop / pause hands the lamps back; errors fall back.
- Rooms come from each lamp's "room" in DATA/fixtures.json; a new room shows up everywhere by itself. New lamps
  of a known model take that model's colour balance (server.same_model).

## Rules
- Nothing that costs money per use. Local only, no cloud.
- New ideas go into an existing page, never a new tab.
- Daily light must be dependable; shows may stay a hobby tool.
- Fades are smooth, never a visible jump.

## Next: page structure (two levels, same pages)
One global switch BASIC / ADVANCED. Every page exists in both:
1. DIRECT: colour and intensity per lamp or room.
2. EFFECT: moods, scenes, Sundown (the default).
3. MUSIC: input level, BPM, patterns, triangle, a live view of the lamps; fill / build-up / strobe buttons.
4. PERFORMANCE: playing recorded sets for the listening spots.
5. SETUP: calibration and editing only; never in BASIC.
BASIC should feel like an easy-mode lighting director: lots happening, few simple controls, room to get better.
Look: BASIC = warm brass "light world", ADVANCED = its pixel retro-future "shadow world".

## Later
- Scenes that merge with Sundown (scene colours, Sundown's dimming and bedtime).
- More house effects; cosy spots finer than a room (needs the lamp map).
- Wall tablet in the hallway (with its mic) as the home control panel.
- Motion light (lab): device/motion.py works out the whole flat from the lamps' own sensing, tests/motion_lab.py compares ways on
  simulated people. Next: a walking test with real lamps (MotionTest.bat), then wire it into player.py.
- Lamp map (SETUP, PC): where each lamp hangs in each room, listening spots with a facing direction, and which rooms play together.

## ESP32 board: the everyday light without the PC (desktop/app/device)
Goal: everyday light from a phone never goes through the PC: Sundown, vacation, rooms and colours live on the board. The PC stays
the place for shows and setup.
Data: the PC works out a year of evenings and copies them over USB; hand-set rooms live in the board's memory only.
Order: 1. vacation on real lamps, 2. Sundown, 3. phone page and taking turns with the PC. All written; the first setup and the phone page
ran on a real board. New board features arrive over Wi-Fi (device/update.py); device/main.py is the one file that never changes that way.
Can fail: Bluetooth range (one board may not reach every room), memory of small boards, time after a power cut without Wi-Fi.
