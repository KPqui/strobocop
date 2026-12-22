# Decisions

## One MASTER brightness (0.40)
Decided: one value for all lamps in every mode instead of one per page. How it behaves: README, MASTER.

## Field check (December 2026)
Compared with the official docs of Philips Hue, WiZ, WLED, Home Assistant and QLC+; StroboCop was checked in the running app
(simulator). "Not found" means the docs searched did not say, not that the tool lacks it.

| Basic control | Who documents it | StroboCop |
|---|---|---|
| Brightness over everything | [WLED](https://kno.wled.ge/features/settings/), [QLC+ (Grand Master)](https://docs.qlcplus.org/v5/virtual-console/slider) | there since 0.40 |
| Look lived in while away | [Hue](https://www.philips-hue.com/en-us/support/release-notes/ios), [WiZ](https://faq.wizconnected.com/hc/en/3-wiz/faq/219-vacation-mode/) | there |
| Defined light after a restart | [Hue](https://www.philips-hue.com/en-us/support/release-notes/ios), [WLED](https://kno.wled.ge/features/settings/) | there, once the PC is logged in |
| Brightness per room | [Hue](https://www.philips-hue.com/en-us/support/release-notes/ios) | partly: rooms only on / off, level per lamp in ADVANCED |
| Save your own scene | [WiZ](https://faq.wizconnected.com/hc/en/3-wiz/faq/213-creating-a-scene/), [Home Assistant](https://www.home-assistant.io/docs/scene/), [WLED (presets)](https://kno.wled.ge/features/settings/) | missing: five fixed scenes |
| Soft change between lights | [WLED (750 ms by default)](https://kno.wled.ge/features/settings/), [Home Assistant](https://www.home-assistant.io/actions/light.turn_on/) | partly: Sundown and on / off are soft, scenes jump |
| Sleep timer and wake-up light | [Hue](https://www.philips-hue.com/en-gb/explore-hue/blog/home-automation), [WLED](https://kno.wled.ge/interfaces/json-api/) | partly: Sundown and a sleep fade, no wake-up light |
| Schedules without a PC | [WiZ (stored in the lamps)](https://faq.wizconnected.com/hc/en/7-wiz-v2/faq/620-what-happens-to-schedules-if-my-internet-goes-down/) | missing: needs the PC |

### Open questions (no answer yet, nothing built)
| # | Question | Recommendation | Effort | Can wait until after the trip |
|---|---|---|---|---|
| 1 | HOME warns when a lamp can't be reached (own finding, not compared) | yes | small | no |
| 2 | Brightness slider per room | yes | medium | yes |
| 3 | Save your own scenes | yes | medium | yes |
| 4 | Scenes fade in about a second instead of jumping | yes | small | yes |
| 5 | Wake-up light | only if wanted | medium | yes |
| A | Lamps keep a simple evening light without the PC | yes, look into it | large | yes |
| B | Control from outside the home | no: new exposure to the internet | large | yes |
| C | Phone shows only HOME, ADVANCED stays on the PC (it is wider than a phone screen) | yes | small | yes |
