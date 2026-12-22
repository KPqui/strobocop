# Decisions

## One MASTER brightness (0.40)
Decided: one value for all lamps in every mode instead of one per page. How it behaves: README, MASTER.

## Field check (December 2026)
Studied: Philips Hue, WiZ, WLED, Home Assistant (HA), and for shows QLC+, SoundSwitch, LedFx. StroboCop was checked in the running
app (simulator). "Not found" means the pages searched did not say, not that the tool lacks it.

### 1. Kind and level
A home light controller for one household with mixed lamps (Govee Bluetooth, WiZ Wi-Fi), plus a music light show. Level: daily light
must be as dependable as a bought app; the show part may stay a hobby tool.

### 2. Reuse first
| Exists already | Covers | Verdict |
|---|---|---|
| WiZ app: [presence simulation](https://faq.wizconnected.com/hc/bs/7-wiz-v2/faq/779-presence-simulation/), [schedules kept in the lamps](https://faq.wizconnected.com/hc/en/7-wiz-v2/faq/620-what-happens-to-schedules-if-my-internet-goes-down/) | vacation and schedules for WiZ lamps, without a PC | Fixed times, WiZ only. **Best backup for a power cut**: a plain evening schedule, no code. Not its Vacation routine: with motion sensors it can [flash all lamps](https://faq.wizconnected.com/hc/en/7-wiz-v2/faq/565-default-monitoring-routines-and-how-to-configure-them/) |
| HA: [WiZ built in](https://www.home-assistant.io/integrations/wiz/), Govee bulbs over Bluetooth only through [community add-ons](https://github.com/Brady-Woods/hass-govee-ble-local) | rooms, scenes, schedules, backups, away light (community) | Could honestly replace the daily-light half. Needs a computer that is always on, and setup work |
| [LedFx](https://github.com/LedFx/LedFx) | music effects, mainly LED strips with WLED | No WiZ or Govee bulb support found |
| [SoundSwitch](https://inmusicsupport.freshdesk.com/en/support/solutions/articles/69000847413-how-do-i-setup-philips-hue-lighting-) | shows for DJ sets, also Hue | No WiZ or Govee support found |

The mix of lamps with recorded-set shows was not found in one finished tool. Our own code is justified there, less so for daily light.

### 3 and 4. Baseline and comparison
| Area | Good tools have | StroboCop |
|---|---|---|
| Core job | on / off, colour, white, rooms, scenes, evening automation, away light | there |
| Main controls | one overall brightness ([WLED](https://kno.wled.ge/features/settings/), [QLC+](https://docs.qlcplus.org/v5/virtual-console/slider)) | there |
| | brightness per room ([Hue](https://www.philips-hue.com/en-us/support/release-notes/ios)) | partly: on / off per room, level per lamp in ADVANCED |
| | own scenes ([WiZ](https://faq.wizconnected.com/hc/en/3-wiz/faq/213-creating-a-scene/), [HA](https://www.home-assistant.io/docs/scene/), [WLED](https://kno.wled.ge/features/presets/)) | missing: five fixed scenes |
| | soft changes ([WLED](https://kno.wled.ge/features/settings/), [HA](https://www.home-assistant.io/actions/light.turn_on/)) | partly: scenes jump |
| | wake-up light ([Hue](https://www.philips-hue.com/en-gb/explore-hue/blog/home-automation), [WLED](https://kno.wled.ge/interfaces/json-api/)) | missing; going to sleep is there |
| Feedback and state | shows lamps it can't reach ([Hue](https://www.philips-hue.com/en-us/support/article/why-isnt-the-third-light-on-my-bridge-on/000005)); lost lamps are a common complaint ([1](https://community.smartthings.com/t/philips-hue-lights-suddenly-unreachable/44512), [2](https://uk.trustpilot.com/review/www.wizconnected.com?page=2)) | missing on HOME (it shows them lit), there in ADVANCED |
| | says when the app itself is gone | partly: small text, HOME still shows the old scene |
| Mistakes and undo | one way back to normal ([QLC+ stop all](https://www.qlcplus.org/downloads/4.14.3/QLC+_4.14.3_user_manual.pdf)) | there: Sundown. Step-by-step undo: not found elsewhere, not needed |
| First use | lamps found and added inside the app ([WLED in LedFx](https://github.com/LedFx/LedFx)) | partly: opens a command window, Govee by hand |
| Data and backup | save and restore all settings ([WLED](https://kno.wled.ge/features/settings/), [HA](https://www.home-assistant.io/common-tasks/general/backups/)) | partly: automatic copy on the same PC only |
| Failure | defined light after power loss ([Hue](https://www.philips-hue.com/en-us/support/release-notes/ios), [WLED](https://kno.wled.ge/features/settings/)) | partly: only once someone has logged in to the PC |
| Speed | changes feel immediate | there in the simulator, real lamps not measured |
| Access | phone and PC | there; ADVANCED is wider than a phone screen |
| | care with flashing light ([WCAG: at most three flashes a second](https://www.w3.org/WAI/WCAG22/Understanding/three-flashes-or-below-threshold.html)) | partly: warning for one effect only, none at the show's Start |
| Privacy | works locally | there: no account, no cloud, phone needs a key |
| | control from outside | not needed: opens the home network ([WLED warns against it too](https://kno.wled.ge/advanced/access-over-internet/)) |

### 5. Missing basics (nothing built, no answer yet)
| # | What | Why standard | Effort | When |
|---|---|---|---|---|
| 1 | HOME says which lamps can't be reached | feedback, most common trouble | small | before the trip |
| 2 | HOME says clearly when StroboCop itself is not running | feedback | small | before the trip |
| 3 | Flashing-light warning at the show's Start | safety | small | later |
| 4 | Scenes fade in about a second | WLED, HA | small | later |
| 5 | Save and restore settings as a file | WLED, HA | small | later |
| 6 | Brightness per room | Hue | medium | later |
| 7 | Save your own scenes | WiZ, HA, WLED | medium | later |
| 8 | Add lamps inside the app | first use | medium | later |
| 9 | ADVANCED fits a phone | access | medium | later |
| 10 | Wake-up light | Hue, WLED | medium | later, only if wanted |

### 6. Strategic choices (no answer yet)
| | Question | Recommendation |
|---|---|---|
| A | Keep daily light in StroboCop, or move it to Home Assistant and keep StroboCop for shows? | Keep for now, decide after the trip and before building 6, 7, 8 and 10 |
| B | Only for this household, or also for other people? | This household: then 8 can stay simple |
