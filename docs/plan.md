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
- Safety nets: no music for 10 min in RAVE -> Sundown; errors fall back. Lights are StroboCop's alone: Crate Boy has no part in them (sets play in SET).
- Rooms come from each lamp's "room" in DATA/fixtures.json; a new room shows up everywhere by itself. New lamps
  of a known model take that model's colour balance (server.same_model).

## Rules
- Nothing that costs money per use. Local only, no cloud.
- Keep everything possible off AI services: the app sends nothing to Claude or Anthropic and has no button, hint or feature that
  asks to paste or send something there. Everything works without Claude. A chat asks for no photos, files or private details unless
  there is no other way, and says so first. Rather run a check on the home PC than send its data somewhere.
- New ideas go into an existing page, never a new tab.
- Daily light must be dependable; shows may stay a hobby tool.
- Fades are smooth, never a visible jump. A change nobody asked for (a fallback, a timer running out, the source
  changing) takes about 5 seconds; a pick by hand is there at once.
- A recorded set or album plays in the music room unless more rooms are picked for it. Where a lamp hangs (SETUP, HANGS)
  beats what its name says; a far-corner lamp stays out of sets and joins at the big moments.
- Every show follows the music's long shape (crescendos, decrescendos, breaks, sudden stops), not only the beat: albums, DJ sets and
  live music alike.
- An effect is there because of what the music does at that very moment, never as a style repeated.
- Listening shows are CALM by default: the light moves for a reason (the music shifts), not with every hit. A steady pulse
  only where that low beat is the whole track, and slight. No lamp-to-lamp flicking. The app listens to the files
  itself (on the PC); a show file is written without hearing them.
- Another app on the PC may only watch (GET /follow: where a set or album is, what was heard, colours). Off until switched
  on in SET, this PC only, its own key, never titles or audio, never lamp control.
- Whatever was picked last wins: a new scene, look, colour or Start clears anything left on (sync check, freeze, held strobe,
  pause light). A new switch that takes over the lamps goes into Engine.fresh() and into test_the_last_choice_wins.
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
- New Year (0.62, PLAY, newyear.py): a one-minute build-up by the PC's clock, then dark or our own fireworks, with a preview. PC only.
- Sound input: the kick threshold already follows the music (mean + spread of the last second, near the loudest recent bass), and the
  tempo does not depend on it. Only the "too quiet" floor is fixed (GAIN moves it): it could set itself from the input.
- Voice for setting a scene by hand ("couch left 30, couch right 80", "more contrast"). Step 1: a text line on the phone page, spoken with the
  phone keyboard's own microphone, understood here by simple rules. Browsers give a page the microphone only over HTTPS. Step 2: a small
  microphone in the room and speech recognition on our own machine, no cloud.
- HOME (0.63): a Movement box (breathing, shifting focus, golden drift, candlelight) over any scene, and colours that change by
  themselves every 4 minutes. Ideas: candle and fireplace effects, as Hue does; a slow sunset walking through the rooms.
- HOME scenes come in groups (0.63): calm, Party, String lights. Next: party and string-light scenes on the board page too.
  Never flashing, no bright colours side by side; the exception, asked for: Jewel box, Peacock and Flashbulbs (0.64).
- Grey days (idea, not built): a soft fill of daylight in the common rooms when it is dark outside in daytime. Never the bedroom, and
  only after the first tap or wall switch of the day, so it wakes nobody. Knowing how dark it is needs a weather service (it would
  learn the internet address and a rounded position: ask first), a button "Grey day", or better a light sensor
  on the board (nothing leaves home, no PC). Could carry a slow movement.
- The board's Sundown keeps each lamp's usual maximum, so it is a little darker than the PC's early in the evening.
- Bug: until 6 h before sunset "later tonight" on the PC still means last night (sundown_times: early). In winter that is 7:30 to 10:00, and
  test_taking_turns_with_the_m5stack fails in that time. From about 4 h after lights out it should mean the coming evening, as on the board.
- Board page as the everyday home: still without bedtime for good (only tonight), room setups and moods.
  The link holds the board's address: the router should always give it the same one.
- Scenes that merge with Sundown (scene colours, Sundown's dimming and bedtime).
- More house effects; cosy spots finer than a room (needs the lamp map).
- Motion light (lab): device/motion.py works out the whole flat from the lamps' own sensing, tests/motion_lab.py compares ways on
  simulated people. See Light follows me.
- Lamp map (SETUP, PC): where each lamp hangs in each room, listening spots with a facing direction, and which rooms play together.

## Wall switch as the simple remote (plan, waiting for a yes)
Goal: from the wall switches alone, always get a normal warm light, and give the lamps back to StroboCop. Board and PC alike.
- Switched on once: that room has normal light, until something else is picked (replaces the 5 minutes of 0.60).
- Twice: the room goes back to StroboCop (Sundown or the scene), fading in slowly. On the corridor switch: the whole flat.
- Three times on the corridor switch: normal light in the whole flat.
- A pick on any page ends it too. The pages say "wall switch" on the room. On VACATION it still ends after an hour.
- Normal light: one warm white, set in SETUP. Each switched lamp also comes on warm by its own setting, so the switch
  still works with Wi-Fi, router or board gone.
- Can fail: a lamp needs a few seconds to report back, so flips must not be too quick; a power cut must not count.
- First step: measure on one lamp how fast it reports, then fix the timing.

## Sync (plan and state; 3 is in 0.70, the rest 0.71)
Goal: everything meant to happen together reaches every lamp in the same moment, and on the beat.
Found by measurement (simulated lamps and test tracks, not yet real ones):
1. Each lamp had its own 6-per-second timer, so a soft hit reached lamps up to 0.1 s apart. Fix: one clock for all lamps;
   a sudden rise goes to all of them at once.
2. A correction per lamp from its answer times moved lamps against each other (answer time is not light time). Removed;
   only the hand-set delay in SETUP stays.
3. The album beat grid drifted up to 0.25 s within a track. Fix: lock it onto the hits along the track (now ~0.01 s).
4. Busy bass and broken beats could put the beat off. Fix: lean on the loud bass hits for tempo and position.
5. The PC's clock and waits step in 15 ms on Windows, and a slow phone page could stall the lamps. Fix: finer clock and
   waits, frames on the beat lines, the pages never hold up the lamps.
6. The SOFT KICK look let the front lamps go an eighth of a second before the back: too short to read as a wave, it
   looked late. Fix: together. (Looks that clearly alternate or sweep stay.)
Still open (needs the real room): a lamp that reacts late by itself (Wi-Fi or bulb type). SETUP shows each lamp's Wi-Fi
signal and answer time; the WHITE / BLACK lamp test shows who lags; the delay field evens it out.

## ESP32 board: the everyday light without the PC (desktop/app/device)
Goal: everyday light from a phone never goes through the PC: Sundown, vacation, rooms and colours live on the board. The PC stays
the place for shows and setup.
Data: the PC works out a year of evenings and copies them over USB; hand-set rooms live in the board's memory only.
Order: 1. vacation on real lamps, 2. Sundown, 3. phone page and taking turns with the PC. All written; the first setup and the phone page
ran on a real board. New board features arrive over Wi-Fi (device/update.py); device/main.py is the one file that never changes that way.
Can fail: Bluetooth range (one board may not reach every room), memory of small boards, time after a power cut without Wi-Fi.

## Light follows me (experiment on PLAY since 0.57, tried on simulated people only)
Goal: rooms nobody is in go dark, the room somebody walks into gets the light of whatever is on. No app needed to switch lamps.
How: motion_live.py on the PC hears what the lamps notice (SpaceSense, switched on per room in the WiZ app), device/motion.py decides.
A room goes dark (over 5 s) when somebody turned up in another room since, or after an hour without movement; back in 5 s.
Never in the dark by mistake: a room that has not noticed anybody yet keeps its normal light, so the corridor (one lamp, no sensing) stays
lit. Vacation, tests and the board's evenings are left alone. Off after a restart. Who was where is kept in memory only.
Known limits: with two people, somebody who sits very still can end up in the dark while the other one moves about (10 to 25 % of the time in
the simulation). Only while the PC has the lamps.
Not known until tried: do the lamps keep reporting while StroboCop talks to them (it then repeats itself every 30 s instead of 2 s), does
their own light action flash against ours, and how fast are they.
First walk with the Wi-Fi signal alone: one of twelve lamps noticed somebody, after 6 to 7 s. Not enough.
Next: 1. try it, 2. a switch per room and the corridor from the rooms beside it or a small sensor, 3. HOME instead of PLAY, 4. the board.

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

## Shows that understand the whole music (steps 1 and 2 built in 0.73, ears.py + albumshow.py; step 3 open)
Goal: every album show feels made on purpose. Each thing the light does answers something you can hear, on the exact
moment, and fits how much energy the music has right there.

**What the PC listens for** (all on the PC, when an album is added): kick, snare / clap, hats and percussion, the bass
line (which note, how heavy), melody / voice / pads (how bright), chord changes, stereo width, build-ups, drops,
breaks, sudden stops, long swells, and the parts of a track, including which part comes back.
- Demucs (splits a track into drums, bass, voice) was left out: its program is open source, but its trained model is for
  scientific use only. Guessing from the mixed sound with our own rules instead.

**What the light does with it, and why** (reworked after the first real listening: too much blinking)
- Low beat: a slight pulse only where it is the whole track; otherwise none.
- Bass and tune: slow swells (smoothed over seconds), the tune in front, the bass behind, where they lead a part.
- A new part comes in over 4 s; a chord change moves the colour over 3 s. A drop lifts the room once.
- Snare and hats are heard (the lanes show them) but do not blink the lamps.

**Screen:** SET shows "what I heard": one lane per element along the track, so a wrong guess can be seen and named.

**What can fail:** elements that sound alike get mixed up; lamps change cleanly about 6 times a second, so fast hats
become shimmer; three lamps around you limit how much can happen at once; Wi-Fi lamps land a few hundredths of a
second apart by themselves.

**Steps, each tried on the real lamps before the next:** 1. listening + the lanes. 2. the light rules. 3. track by
track, by what is seen and heard. (Not yet heard: chords and parts on real music.)

## Evening-following scenes, lamp ranges (built in 0.76), motion (next)
**1. A scene can follow the evening.** A switch "Follow the evening" beside the scenes on HOME. Colour and movement stay
the scene's own; brightness follows Sundown's curve: full by day, dimming as the evening goes on, out at bedtime.
One switch for whatever scene is on, a single room's too. At bedtime the scene goes out and the lamps are Sundown's
again; a scene picked after bedtime is a night light. "Later tonight" moves bedtime for it too. The M5Stack's page has its own switch for it.

**2. One slider per lamp, two handles: lowest and highest.** Replaces "Usual brightness" (- / +) on HOME. Everything the
app asks of a lamp lands between the two. Off stays off. The lowest counts for everyday light only, so shows can still
go dark. Data: low and high per lamp; today's value becomes the high. Can fail: a high low-end makes dim scenes alike.

**3. Motion.** A switch on HOME that stays on after a restart, and per room: **off after** 5 / 10 / 20 / 60 minutes without
movement, and **on when somebody comes in** (about 7 s late, fine). Whatever scene or mode is on is what lights up. A tap
or wall switch always wins for a while. A room that never reported is never darkened; shows and vacation are left alone.
- Senses: WiZ SpaceSense. Needs 2 or more WiZ lamps in a room, 2 m apart, switched on per room in the WiZ app. People
  sitting still are often missed, so short times will be annoying: start with 20 minutes. A room with one lamp cannot
  sense; a small WiZ motion sensor there would fix that (bought only if wanted).
- Why two: sensing happens on the radio path between two points, not in a lamp. The pair need not be a room: whatever is
  grouped as a room in the WiZ app senses together (two lamps either side of a doorway make a tripwire). StroboCop keeps
  its own rooms and decides which lamps light, one by one if wanted. Not tried yet.
- Own sensing would need extra hardware: an ESP32 board that listens to the lamps' radio (CSI) and judges each
  lamp-to-board path itself. Possible, unproven here, new firmware on a second board; only if the pairing falls short.
- First, a check in the app: walk about and see which rooms report, and whether the WiZ app's own motion action fights
  StroboCop. Not known until tried on the real lamps. Only while the PC has the lamps; the M5Stack comes later.

Order: 2, 1, then the motion check, then the rest of 3 by what the check shows.

**Phones and tablets go through the M5Stack only** (the owner's aim). The PC is for shows to music, albums, setup and
updating the M5Stack. Done in 0.77: Party and String-light scenes with their movement, the movements on top of a scene and
their strength (same on PC and box). Still missing on the M5Stack's page: the lowest / highest sliders, motion. After that: a list of connected phones with Remove
(on the M5Stack; phones would scan the code again), and the PC no longer listening to phones (shows then start at the PC).
Safety: the page is plain HTTP inside the home network, and WiZ lamps obey anyone on that network, so the Wi-Fi password
is the real lock; nothing is reachable from outside unless the router forwards a port.
