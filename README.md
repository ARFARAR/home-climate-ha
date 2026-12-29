# Home Climate for Home Assistant

A Home Assistant integration that decides the setpoints of the heating and cooling you already have. It regulates a room by the air you feel instead of the thermometer in the unit, warms it up before you get up, and computes from the weather forecast when that has to begin. It also takes care of heated floors, the water temperature of a heat pump and a towel rail.

It depends on no brand and no bus: any `climate` entity that takes a setpoint will do. One source of such entities is our integration for the HDL Buspro bus, [hdl-buspro-ha](https://github.com/ARFARAR/hdl-buspro-ha).

> [!WARNING]
> **Early version: some parts have not been used by anybody yet.**
>
> - This release was rearranged for publication. It passes its automatic tests, but has not yet run in a real home; the version before it did, in one flat, for a few nights of one heating season.
> - Cooling has been tried only in tests.
> - The preheat by forecast needs numbers about your room that **you** give. With numbers from a single night, an early model missed by about 1 °C six hours ahead.
> - The installation steps follow the documentation of Home Assistant and have not been walked through from start to end.
>
> Every rule is off until you switch it on. Watch for a day what it would do, then start with one room. Details: [What works](#what-works). Reports of what works and what does not are [welcome](https://github.com/ARFARAR/home-climate-ha/issues).

## A starting point for your own home

This is not a finished product that knows your home. It is a base to build into your own smart home and to tune there.

- **It has to be trained on your data.** Every room loses heat, catches the sun and answers its heating in its own way. The numbers in the examples are invented; with them the forecast is wrong for you. Take yours from your own history: [by hand from one night](docs/getting-started.md#8-start-the-preheat-by-the-forecast), or [with the tool](docs/getting-started.md#9-let-the-tool-estimate-the-numbers) from a week or more.
- **The more good sources it has, the better it can predict**, and the better the prediction, the better it can regulate heating and cooling. Good means: a sensor in the right place, that reports often, without gaps. One bad sensor does more harm than a missing one.
- **What this version uses:** the air sensor of the room, the unit, the hourly weather forecast with clouds, the direction of the windows, an outdoor sensor for the present. The fit is started by you; only the warming rate of the floors is learned automatically.
- **What it does not use yet:** the opening of valves, fan speeds, ventilation, the water temperature, the inertia of walls and units, the share of each device, and learning that goes on by itself. [The method](docs/method.md#6-every-device-by-itself) describes how to do it. So far it has been tried in simulations only, and it is where this project is going.

**New to this? Start with the [step-by-step guide](docs/getting-started.md).** It leads from the entities you have to the first room under control. This page is the short reference.

**Looking for the method and not for the software?** [How to keep a room at its temperature](docs/method.md): what acts on a room (weather, direction of the windows, sun, heat loss), how to measure it in yours, how to control by it, and how close one can get. It works with any devices. Every formula, with an example you can check, is in [ALGORITHMS.md](ALGORITHMS.md).

## Before you start

- **Frost.** Do not rely on Home Assistant to keep pipes from freezing. The protection built into your heating must stay on.
- **Floors.** Wood, vinyl and glue stand only so much heat. Ask whoever laid the floor, and set the limit in the floor's thermostat too.
- **Condensation.** Colder water in summer makes pipes, floors and units wet. Do not lower it without a dew point protection in the system.
- **One regulator for each unit.** An automation or a schedule that sets the same unit will fight this one. Switch it off first.

## What works

| Rule | What it needs | What it commands | Status |
|---|---|---|---|
| `rooms` | a `climate` entity with a setpoint; better with an air sensor | the setpoint, in whole degrees | heating: used daily in one flat. Cooling: simulated only |
| preheat by forecast, a part of `rooms` | an air sensor, a weather entity with an hourly forecast, four numbers about the room | the beginning of the preheat | used in one flat for a few nights, with estimated numbers |
| `floors` | a `climate` entity of a floor thermostat | on, off and the setpoint | used daily in one flat |
| `water` | a `number` entity that shifts the leaving water of a heat pump | the shift | heating: used daily in one flat. Cooling: simulated only |
| `rail` | a switched plug, a temperature and humidity sensor on the rail | the plug | used daily in one flat |

"Used daily" means: since recently, and in one heating season only.

What you should know before you choose it:

- A unit that is **off stays off**. Rooms get only setpoints: no power, no mode, no fan speed.
- The outdoor temperature comes from the weather forecast. A sensor of your own can replace only the value of this moment.
- The sun is computed from its position and the cloud cover. No irradiance sensor is used.
- The numbers of a room are not adjusted automatically. [A tool](#the-numbers-of-a-room) estimates them from your history. Only the warming rate of the floors is learned.
- The model has one warming rate for each room, although with a heat pump it depends on the temperature of the water.
- For cooling there is a fixed window and no forecast.
- We have not measured whether it saves energy or money, and promise nothing.

### A night, simulated

![Two simulated nights: with the fixed start the room is ready too early on the mild night and too late on the cold one; the computed start is on time on both](docs/night.svg)

**This is a simulation and not a measurement.** The invented room follows the same model the start is computed with, and the weather comes exactly as forecast, so the computed start is right by construction. In a real home both are wrong by some amount. The numbers of the picture, from `python3 tools/demo.py`:

```text
Invented room, day setpoint 22 °C at 07:00, night setpoint 19 °C. A simulation, not a measurement.

night       outdoor         preheat      start  at 07:00  hours heated
mild night  9 to 7 °C       fixed hour   05:00  22.0 °C            1.0
mild night  9 to 7 °C       by forecast  05:45  22.0 °C            1.0
cold night  -6 to -11 °C    fixed hour   05:00  21.3 °C            2.1
cold night  -6 to -11 °C    by forecast  04:15  22.0 °C            2.5
```

The gain is comfort: ready in time on the cold night. On the mild one the heat is about the same.

## Install

Needs Home Assistant 2026.12 or newer, set to degrees Celsius. In a home set to °F it refuses to start.

**Marketplace** (built into Home Assistant, the successor of HACS): *Settings > Marketplace > Add from link*, enter `https://github.com/ARFARAR/home-climate-ha`, *Add*; open *Home Climate* in the list, *Install*; restart Home Assistant if it asks for it.

**By hand**: copy `custom_components/home_climate` into `config/custom_components`, restart Home Assistant.

Then *Settings > Devices & services > Add integration > Home Climate*, and describe your home in its options.

### Safe by default

- **Every rule has a switch, and it is off at first.** While it is off, the rule is in *shadow*: it computes everything and commands nothing.
- The status sensor shows what each rule would do, and why.
- A mistake the integration can see in the profile, such as an unknown key or one unit in two rooms, is refused with its place. It cannot see that you wrote the wrong entity.

## Describe your home

The options of the integration have a field for a profile in YAML. Every section is optional; a rule exists when its section does. **Write times in quotes**: some YAML readers take `23:00` for a number.

```yaml
mode: select.heat_pump_mode
schedule:
  night_start: "23:00"
  day_start: "07:00"
  preheat_start: "05:30"
  preheat_boost: 1
  precool_start: "05:00"
  precool_boost: -2
rooms:
  bedroom:
    unit: climate.bedroom
    air: sensor.bedroom_air_temperature
    heat_day: 22
    heat_night: 19
    cool: 25
    forecast:
      facades:
        - {azimuth: 135, share: 0.7}
        - {azimuth: 225, share: 0.3}
      model: {loss: 0.012, heat: 1.5, sun: 0.002, base: 0.05}
  study:
    unit: climate.study
    panel: sensor.study_wall_temperature
    heat_day: input_number.study_day
    heat_night: 18
    preheat: false
floors:
  cheap_start: "00:00"
  cheap_end: "07:00"
  margin_minutes: 15
  floors:
    bathroom:
      unit: climate.bathroom_floor
      target: 27
water:
  offset: number.heat_pump_water_offset
  heating: {start: "00:00", end: "06:00", value: 3}
rail:
  plug: switch.towel_rail
  temperature: sensor.towel_rail_temperature
  humidity: sensor.towel_rail_humidity
  hall_temperature: sensor.hall_temperature
  hall_humidity: sensor.hall_humidity
  low: 30
  high: 40
  margin: 10
  margin_warm: 10
  fallback: 65
weather:
  forecast: weather.home
journal:
  wind: weather.home#wind_speed
notify: notify.my_phone
```

A **setting** is a number or a time, or the entity that holds it: `22`, `input_number.study_day`, or an attribute after a hash, `weather.home#temperature`. With an entity you can change the setting from a dashboard or an automation. **The ranges below hold for both.** A number outside its range is refused when you save the profile; an entity that shows one later counts as missing, and its room, floor or rule starts nothing until it shows a sensible value again. What is on is still ended: a floor at the end of its window, or at once when the times of the window are missing, and the rail when a setting of it is missing. If a time or a boost of `schedule` is missing, no room gets a command and the status is `incomplete`; the other rules go on.

### Every key

| Key | Meaning | If left out |
|---|---|---|
| `mode` | `heating`, `cooling`, or an entity that shows `heating`, `cooling`, `heat` or `cool`. With any other state the rooms get no commands | needed with `rooms` |
| **`schedule`** | the clock of all rooms | needed with `rooms` |
| `night_start`, `day_start` | when the night setpoint begins and ends | needed |
| `preheat_start` | from here to `day_start` the rooms are heated to the day setpoint plus the boost | no fixed preheat |
| `preheat_boost` | whole °C, 0 to 10, added inside that window | 0 |
| `precool_start`, `precool_boost` | the same for cooling; the boost is −10 to 0 | no precooling |
| **`rooms`** | rooms by name: small letters, digits, underscores | no such rule |
| `unit` | the `climate` entity that is commanded | needed |
| `heat_day`, `heat_night` | setpoints for heating, whole °C, 5 to 35 | `heat_night` is `heat_day`; a room that is only cooled needs neither |
| `cool` | setpoint for cooling, whole °C | the room is not cooled |
| `air` | the sensor of the air the room is regulated by | the unit gets the plain setpoint and regulates by itself |
| `panel` | the temperature the *unit* regulates by, if it is not its own | `current_temperature` of the unit |
| `preheat` | `false`: the night setpoint holds until `day_start` | `true` |
| `forecast` | computes when the preheat of this room begins; needs `air`, `heat_day` and `weather` | no computed start |
| `facades`: `azimuth`, `share` | where the windows look, in degrees of a compass (0 north, 90 east, 180 south), and the part of the room's glass there. The shares add up to 1 | needed if `sun` is above 0 |
| `model`: `loss`, `heat`, `sun`, `base` | [the numbers of the room](#the-numbers-of-a-room) | `loss` and `heat` are needed, the others are 0 |
| **`floors`** | heated floors by name, in its own `floors` | no such rule |
| `cheap_start`, `cheap_end` | the only time floors are heated by this rule | needed |
| `margin_minutes` | how long before the end a floor should be warm, 0 to 240 | needed |
| `target` | whole °C at the end of the window, 5 to 35. **Mind what the floor covering stands** | needed |
| `probe` | a sensor in the floor | the thermostat's own temperature |
| **`water`** | shifts the leaving water of a heat pump | no such rule |
| `offset` | the `number` entity that is commanded | needed |
| `mode` of `water` | an entity with the pump's own mode | the `mode` of the house |
| `heating`, `cooling`: `start`, `end`, `value` | the window of a season and the shift in °C, −10 to 10; 0 outside the window | the shift is 0 in that season; one of the two is needed |
| **`rail`** | an electric towel rail | no such rule |
| `plug` | the `switch` entity that is commanded | needed |
| `temperature`, `humidity` | the sensor that lies on the rail under the towel | needed |
| `hall_temperature`, `hall_humidity` | the air of the home to compare with | only `fallback` counts |
| `low`, `high` | °C at which the rail may start and has to stop, at most 50 | needed |
| `margin`, `margin_warm` | % of humidity above the hall that count as wet: as read, and converted to the temperature of the hall | needed |
| `fallback` | % that count as wet when the humidity of the hall is unknown | needed |
| **`weather`** | the weather | needed by `forecast` of a room |
| `forecast` of `weather` | a `weather` entity with an hourly forecast | needed |
| `outdoor`, `cloud` | sensors for the present outdoor temperature and cloud cover in % | those of the weather entity |
| **`journal`** | more conditions to record with each episode, name and entity | outdoor air, clouds and sun |
| **`switches`** | your own `input_boolean` or `switch` for a rule, as `rooms: input_boolean.climate_rooms` | the integration makes a switch |
| **`notify`** | the action that sends an alert to a phone | alerts are shown in Home Assistant only |

`preheat_start` and `forecast` work together: **the earlier of the two begins the preheat.** If a mild night should begin later than a fixed hour, leave `preheat_start` out. Then there is no preheat when there is no forecast.

### The numbers of a room

`loss` is the share of the difference to the outdoor air that the room loses in an hour, `heat` how many °C per hour the running unit adds. The guide shows [how to read both from one night](docs/getting-started.md#8-start-the-preheat-by-the-forecast). With a week or more of history the tool does it, on any computer in your network with Python 3.12 or newer:

```
python3 tools/climate_fit.py --url http://homeassistant.local:8123 --token-file token.txt --rooms rooms.json
```

It only reads. It ends with a `model:` block for each room, or says why there is none. So far it has been proven on simulated rooms only.

## What it creates

| Entity | What it shows |
|---|---|
| `sensor.home_climate_status` | `ok`, `shadow` (no rule is switched on), `incomplete` (a setting is missing without which no room can be decided) or `not_configured`; the attributes hold the decision for every room and device, its reason, and the forecast |
| `switch.home_climate_rooms_control`, `…_floors_control`, `…_water_control`, `…_rail_control` | lets the rule command. One for each rule you described |
| `sensor.home_climate_<room>_air_target` | the temperature the room should have now |
| `binary_sensor.home_climate_<room>_call` | whether the room asks for its unit |
| `sensor.home_climate_<room>_correction` | how far the setpoint sent to the unit is from the target |

The last three exist for rooms with an `air` sensor.

Useful in the attributes of the status: under `rooms`, `skipped` says why a room gets no decision; under `commands`, `executed` says whether a command was sent or only shown; under `forecast`, `start` is the computed start and `errors` tells how far the model was from what happened, 1, 3 and 6 hours ahead.

The action `home_climate.episodes` returns the journal: every time a room or a floor was brought to its target, with the conditions and the time it took. Try it in *Developer tools > Actions*:

```yaml
action: home_climate.episodes
data:
  since: "2027-01-15 05:30:00"
```

## Privacy

Everything is computed in your Home Assistant. The integration opens no connection of its own: it asks the weather entity you already have for its forecast.

`tools/climate_fit.py` runs only when you start it. It asks [Open-Meteo.com](https://open-meteo.com/) for the past weather and sends it your coordinates rounded to two decimals, about a kilometre, the directions of your windows and the number of days. Weather data by Open-Meteo.com, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The free service is for non-commercial use: check its [terms](https://open-meteo.com/en/terms).

## How it is built

- `climate`: what each device should be doing now. One pure function takes a picture of the home and returns commands.
- `thermal`: the model of a room, its fit and its predictions. `forecast`: the sun, the preheat, the check against the past.
- `episodes`: the journal. `profile`: reads the profile.
- The other files of `custom_components/home_climate` are the Home Assistant shell. It decides nothing.

The five folders are pure: no network, no clock, no Home Assistant. The tests need only Python:

```
python3 -m unittest
```

They also run every example of [ALGORITHMS.md](ALGORITHMS.md). The tests of the shell, `python3 -m pytest tests/ha`, need `pytest-homeassistant-custom-component`; without Home Assistant they are skipped.

## Acknowledgements

The formulas come from:

- B. Haurwitz, 1945: the global radiation under a clear sky;
- F. Kasten and G. Czeplak, 1980: how clouds dim and scatter it;
- the *Astronomical Almanac*: the low-precision position of the sun;
- the Magnus formula: the saturation pressure of water vapour, with the constants 6.112 hPa, 17.62 and 243.12 °C.

## License

[MIT](LICENSE). No warranty of any kind: you use it at your own risk.
