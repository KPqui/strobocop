# Plan and state

Shared notes for anyone working on StroboCop. Decisions with reasons live in decisions.md.

## Where it stands (0.42)
- HOME is the start page: room tiles with live lamps, one-tap room / lamp on-off, quick lights, ROOM MOODS
  (Cook = work light for 3 h, Dinner, Movie, Read, Night light), Tonight (Sundown curve, bedtime, level, warmth),
  scenes (Sundown first), Lights to the music (triangle, TAP, 1, input, sync check), Away (vacation).
- PLAY / SETUP are the old full controls (ADVANCED).
- Safety nets: no music for 10 min in RAVE -> Sundown; Crate Boy stop / pause hands the lamps back; errors fall back.
- Rooms come from each lamp's "room" in DATA/fixtures.json; a new room (e.g. bedroom) shows up everywhere by itself.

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
- Hidden house effects from HOME: la-ola round the flat, ramp-up spin crescendo, a "roulette" that lights spots
  round the flat and settles on one cosy spot.
- Wall tablet in the hallway (with its mic) as the home control panel.
- Always-on ESP32 for schedules with the PC off.
