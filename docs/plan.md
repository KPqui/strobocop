# Plan and state

Shared notes for anyone working on StroboCop. Decisions with reasons live in decisions.md.

## Where it stands (0.51)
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
- Taste: grown-up and atmospheric, psychedelic is welcome, cheap party lights are not. Few colours that belong together, from a chosen
  palette, never the whole rainbow.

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
- String lights: a calm effect for the whole flat, like good fairy lights. Single lamps go softly up and down, or a glow wanders slowly
  through the rooms. Warm white first, then a few chosen palettes. Never flashing, no bright colours side by side.
- The board's Sundown keeps each lamp's usual maximum, so it is a little darker than the PC's early in the evening.
- Bug: until 6 h before sunset "later tonight" on the PC still means last night (sundown_times: early). In winter that is 7:30 to 10:00, and
  test_taking_turns_with_the_m5stack fails in that time. From about 4 h after lights out it should mean the coming evening, as on the board.
- Board page as the everyday home: still without bedtime for good (only tonight), room setups, moods and single lamps.
  The link holds the board's address: the router should always give it the same one.
- Scenes that merge with Sundown (scene colours, Sundown's dimming and bedtime).
- More house effects; cosy spots finer than a room (needs the lamp map).
- Motion light (lab): device/motion.py works out the whole flat from the lamps' own sensing, tests/motion_lab.py compares ways on
  simulated people. Next: a walking test on the phone with real lamps (PLAY, motion_probe.py: Wi-Fi signal only), then wire it into player.py.
- Lamp map (SETUP, PC): where each lamp hangs in each room, listening spots with a facing direction, and which rooms play together.

## ESP32 board: the everyday light without the PC (desktop/app/device)
Goal: everyday light from a phone never goes through the PC: Sundown, vacation, rooms and colours live on the board. The PC stays
the place for shows and setup.
Data: the PC works out a year of evenings and copies them over USB; hand-set rooms live in the board's memory only.
Order: 1. vacation on real lamps, 2. Sundown, 3. phone page and taking turns with the PC. All written; the first setup and the phone page
ran on a real board. New board features arrive over Wi-Fi (device/update.py); device/main.py is the one file that never changes that way.
Can fail: Bluetooth range (one board may not reach every room), memory of small boards, time after a power cut without Wi-Fi.

## Light follows me (plan, waiting for a yes)
Goal: in dim light (late Sundown) the rooms and the corridor somebody walks through get softly a little brighter, then settle back.
Screen: one switch, "Light follows me", in the Tonight panel on HOME. Off by default. No new page.
Light: same colour, a little brighter as the eye sees it, up in about 2 s, down in about 20 s. Only while Sundown is below about a third.
It only ever adds light: a missed or wrong signal never leaves anybody in the dark. After lights out it stays dark.
Rooms set by hand, scenes, shows and vacation are left alone. On the PC first, then the ESP32 board.
Data: who moved where is kept in memory only, never saved or logged.
Reuse: motion.py (the logic) and motion_probe.py (the walking test), both only tried on simulated people.
Can fail, all unmeasured:
- WiZ motion sensors [pause for 30 minutes after a manual change by default](https://www.home-assistant.io/integrations/wiz/), and we
  talk to the lamps all the time. If SpaceSense does the same, it never reports anything while StroboCop runs.
- SpaceSense [reports only through its own light action](https://www.home-assistant.io/integrations/wiz/), which could flash against ours.
- It needs [two WiZ lamps in a room, 2 m apart](https://www.wizconnected.com/en-au/explore-wiz/spacesense): the corridor has too few.
  Way around: judge the corridor from the rooms beside it, or one small motion sensor there.
Order: 1. walking test, also with StroboCop holding the lamps (the test must learn that), 2. pick SpaceSense, the lamps' own Wi-Fi strength
or a sensor from what it shows, 3. build switch and light on the PC, 4. the board.

## Wall tablet (plan, waiting for a yes)
Goal: an old tablet on the wall as the home's control panel: light first, other home pages beside it. It must work with the PC off.
Device: any old tablet with Safari 15.6 or newer, its system left as it is. Our page opens from a home screen icon. Locking the tablet to it
is a choice of whoever uses it; nothing here may need that.
Screens: the board's own page (device/page.html), no second one.
- Wide screen: rooms on the left as big cards, light controls on the right, everything without scrolling. Phones stay as they are.
- A row of tiles on top: Light, and up to four other pages. A tile only opens a page, so one that is down never takes the light with it.
- Rest: after 2 minutes a dark clock with a dim "all off" button. The first tap only wakes it.
Data: names and addresses of the tiles are typed in on the tablet and stay there: not in this repo, not on the board. No accounts, no
trackers, no new service.
Who can use it: anyone standing in front of it. So only light and pages made for guests; "All controls" and private links stay hidden.
Can fail:
- Newer browser functions: a test keeps them out of our pages. Other home pages have to be tried one by one.
- The way back from a tile: old Safari may show no "Done" button. The board page has its own link back (#back=<https address>). To be tried on a real tablet.
- The address of the light page holds its key: it belongs on the tablet only, never into a page that is stored online.
- An old battery that charges all the time can swell: charger on a timer, stop when the screen lifts.
- The board gets a new address: the router should always give it the same one.
- A lost tablet knows the key of the light page: a new key means setting the board up again over USB.
- No more security updates to count on: as few accounts on it as possible.
Order, each step useful by itself:
1. Try: a week with the tablet on a table. Do we use it? If not, stop here.
2. Wide layout, clock at rest.
3. Tiles.
4. On the wall: holder, cable, charger timer.
Later, not now: microphone and voice, showing who is home, motion.
Done when: a tap changes the light within a second with the PC off, a guest needs no explanation, and it is back by itself after a power cut.
