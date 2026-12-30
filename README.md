# Home Climate for Home Assistant

**A draft of a climate control module, to be adapted to your own heating.** It is a Home Assistant integration whose aim is a stable temperature in every room, the one you set. For that it takes into account the air in the room, the weather and its forecast, the sun in your windows, the heat the room loses, and how strong and how slow your devices are. It needs the signals of your sensors, and it works best when you also let it control the devices that heat.

It depends on no brand and no bus: any `climate` entity that takes a setpoint will do. One source of such entities is our integration for the HDL Buspro bus, [hdl-buspro-ha](https://github.com/ARFARAR/hdl-buspro-ha).

[What it takes into account](#what-it-takes-into-account) · [What it needs from you](#what-it-needs-from-you) · [Install and set up](#install-and-set-up) · [Every setting](#every-key) · [Step-by-step guide](docs/getting-started.md) · [The method](docs/method.md)

> [!WARNING]
> **Early version. Most of the key functions have been checked and work; the newest have not been used by anybody yet.**
>
> - **Checked:** the rules for rooms, floors, water and towel rail and the preheat by forecast pass their automatic tests, and in simulation they give the same commands as the version before, apart from some safety fixes.
> - That version is switched on in one flat since the end of December 2026. How well it holds the temperature there has not been measured yet, and this release itself has not run in a real home.
> - Cooling has been tried only in tests.
> - The preheat by forecast needs numbers about your room. With numbers from a single night, an early model missed by about 1 °C six hours ahead.
> - The model that learns these numbers by itself is new in 0.2 and has seen **simulated rooms only**. It shows what it would do and changes nothing until you allow it.
> - The installation steps follow the documentation of Home Assistant and have not been walked through from start to end.
>
> Every rule is off until you switch it on. Watch for a day what it would do, then start with one room. Details: [What works](#what-works). Reports of what works and what does not are [welcome](https://github.com/ARFARAR/home-climate-ha/issues).

## What it takes into account

| Parameter | Where it comes from | What it is used for |
|---|---|---|
| Air temperature of the room | your sensor | whether the room needs heat or cold now; every forecast; learning |
| Temperature the unit itself measures, its setpoint and its range | the `climate` entity | which setpoint makes the unit start or stop |
| Wanted temperature by day and by night, and the hours of both | your settings | the target of every moment |
| Heating or cooling season | your setting, or the mode of a heat pump | which setpoint of a room counts, whether it is preheated, and which window of the water. **Heated floors do not know the season: turn their switch off in summer** |
| Outdoor temperature, now and for the hours ahead | the weather entity; for the present also your own sensor | how much heat the room will lose until morning |
| Clouds, and the position of the sun | the weather entity; computed from the place and the time | how much sun there is |
| Direction of the windows, and the share of glass on each side | your settings | the sun of this one room |
| Heat loss of the room | learned, or your number | how fast it cools |
| Strength of the unit | learned, or your number | how fast it warms the room |
| Delay of the unit: a fan coil answers at once, a floor after hours | learned | how early to begin |
| Heat stored in the walls | learned | the same |
| Temperature of the water in the unit | your sensor, optional | the unit is stronger with warmer water |
| Constant warmth of people and appliances | learned, or your number | the balance of the room |
| Sudden fall of the air temperature, as with an open window | recognized by itself | such hours are not learned from |
| Warming rate of a heated floor, and the hours of the cheap tariff | learned; your settings | when a floor has to start |
| Humidity at the towel rail and in the hall | your sensors | whether the towel is still wet |

The weather, the sun and the learned numbers decide **when the heating for the morning begins**. During the day a room is regulated by its air sensor and its target.

**Not used yet:** the opening of valves, fan speeds, ventilation, the share of each device where a room has several, and any forecast for cooling. [The method](docs/method.md#6-every-device-by-itself) describes how to do it. It is where this project is going.

## What it needs from you

**Signals.** The more good sources it has, the better it can predict, and the better it can regulate. Good means: a sensor in the right place, that reports often, without gaps. One bad sensor does more harm than a missing one.

| Signal | Needed? | Without it |
|---|---|---|
| a `climate` entity of the unit, with a setpoint in whole degrees | yes, for a room | the room cannot be controlled |
| air temperature sensor in the room | strongly advised | the unit regulates by its own thermometer; no forecast, no learning |
| `hvac_action` of the unit: whether it heats at this moment | for learning | nothing is learned |
| weather entity with an hourly forecast | for the forecast and for learning | the preheat begins at a fixed hour, if you give one |
| water temperature | optional | the unit counts as equally strong at all times |
| outdoor temperature sensor | optional | the value of the weather entity is used |

**Control of the devices, if you can.** It learns by watching, so it can begin while your present thermostat still does the work. But to *keep* the temperature it has to command the units: only then can it start them in time and correct the setpoint. Rooms, floors, water and towel rail each have a switch for that, and all of them are off at first. The switch of the rooms counts for every room you describe, so describe one at first.

**Your own data.** Every room loses heat, catches the sun and answers its heating in its own way, so it has to be trained on yours. The numbers in the examples are invented; with them the forecast is wrong for you. There are three ways: let it [learn them by itself](docs/getting-started.md#let-it-learn-by-itself), estimate them [by hand from one night](docs/getting-started.md#8-start-the-preheat-by-the-forecast), or [with the tool](docs/getting-started.md#9-let-the-tool-estimate-the-numbers) from a week or more.

**Patience.** The first lesson comes after six days of heating with data, the next ones every two days. New numbers are taken only if they predict two days they have not seen better than the old ones. [How that works](ALGORITHMS.md#17-the-model-that-learns-by-itself).

**And adapting.** This is not a finished product that knows your home. It is a base to build into your own smart home and to tune there. How close it can keep a room to its temperature depends on your devices and sensors; [the method](docs/method.md) says what is realistic and how to measure it. Every formula, with an example you can check, is in [ALGORITHMS.md](ALGORITHMS.md).

## Before you start

- **Frost.** Do not rely on Home Assistant to keep pipes from freezing. The protection built into your heating must stay on.
- **Floors.** Wood, vinyl and glue stand only so much heat. Ask whoever laid the floor, and set the limit in the floor's thermostat too.
- **Condensation.** Colder water in summer makes pipes, floors and units wet. Do not lower it without a dew point protection in the system.
- **One regulator for each unit.** An automation or a schedule that sets the same unit will fight this one. Switch it off first.

## What works

| Rule | What it needs | What it commands | Status |
|---|---|---|---|
| `rooms` | a `climate` entity with a setpoint; better with an air sensor | the setpoint, in whole degrees | heating: tested, switched on in one flat since the end of December 2026. Cooling: simulated only |
| preheat by forecast, a part of `rooms` | an air sensor, a weather entity with an hourly forecast, four numbers about the room | the beginning of the preheat | tested, switched on in one flat since the end of December 2026 with estimated numbers |
| preheat by the learned model, a part of `rooms` | the same without the numbers, a unit that tells `hvac_action`, and six days of patience | the beginning of the preheat, only with `learning: control` | simulated only |
| `floors` | a `climate` entity of a floor thermostat | on, off and the setpoint | tested, switched on in one flat since the end of December 2026 |
| `water` | a `number` entity that shifts the leaving water of a heat pump | the shift | heating: tested, switched on in one flat since the end of December 2026. Cooling: simulated only |
| `rail` | a switched plug, a temperature and humidity sensor on the rail | the plug | tested, switched on in one flat since the end of December 2026 |

"Tested" means by its automatic tests. The version switched on in that flat is the one before this release, and its results have not been measured yet.

What you should know before you choose it:

- A unit that is **off stays off**. Rooms get only setpoints: no power, no mode, no fan speed.
- The outdoor temperature comes from the weather forecast. A sensor of your own can replace only the value of this moment.
- The sun is computed from its position and the cloud cover. No irradiance sensor is used.
- The numbers you write in the profile are never changed. The learned model stands beside them, and the status shows both.
- With your numbers a room has one warming rate, although with a heat pump it depends on the temperature of the water. The learned model knows the water, if you name the sensor.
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

## Install and set up

The short way. The [step-by-step guide](docs/getting-started.md) explains each step for beginners.

**1. Check Home Assistant.** Version 2026.12 or newer, set to degrees Celsius; in a home set to °F the integration refuses to start. The time zone and the location of your home have to be right (*Settings > System > General*): the hours of the day and the position of the sun come from them.

**2. Install the files**, in one of two ways:

- **Marketplace** (built into Home Assistant, the successor of HACS): *Settings > Marketplace > Add from link*, enter `https://github.com/ARFARAR/home-climate-ha`, *Add*; open *Home Climate* in the list, *Install*; restart Home Assistant if it asks for it.
- **By hand**: copy `custom_components/home_climate` into `config/custom_components`, restart Home Assistant.

**3. Add the integration**: *Settings > Devices & services > Add integration > Home Climate*.

**4. Find the names of your entities** in *Developer tools > States*: the unit (`climate.…`), the air sensor (`sensor.…`), the weather (`weather.…`) and, if you have it, the sensor of the water.

**5. Describe one room.** Open the options of the integration and paste this into the field *Profile of the house*, with your names:

```yaml
mode: heating
schedule:
  night_start: "23:00"
  day_start: "07:00"
rooms:
  bedroom:
    unit: climate.bedroom
    air: sensor.bedroom_air_temperature
    heat_day: 22
    heat_night: 19
    forecast:
      facades:
        - {azimuth: 135, share: 1}
      water: sensor.heat_pump_leaving_water
      learning: shadow
weather:
  forecast: weather.home
```

| Setting | What to write |
|---|---|
| `mode` | `heating` or `cooling`, or the entity that shows the season |
| `night_start`, `day_start` | when the night begins, and when the room has to be warm. In quotes |
| `heat_day`, `heat_night` | the temperatures you want, in whole degrees |
| `facades` | where the windows look, in degrees of a compass (90 east, 180 south, 270 west), and the share of the glass on that side. Leave it out if you do not know it |
| `water` | leave it out if you have no such sensor |
| `learning` | `shadow`: learn and only show the plan |

If your floors, a heat pump or a towel rail should be controlled too, add them later: [every key](#every-key).

**6. Watch for a day.** Nothing is commanded yet. `sensor.home_climate_status` shows in its attributes what each rule would do, and why.

**7. Hand over the room.** Switch off every automation and schedule that sets the same unit, switch the unit on in heating, and turn on `switch.home_climate_rooms_control`. Give it two or three days, then add the next room.

**8. Let it learn.** After six days with heating look at `forecast`, your room, `learned` in the status. When it says `learned` and its `start` was right for some mornings, write `learning: control`: from then on the learned model decides when the preheat begins. Until then this room has no preheat, unless you give a fixed `preheat_start` or your own numbers in `model`. A fixed `preheat_start` goes on counting, and the earlier of the two begins: take it out then, or keep a late one for the days without a forecast.

To go back, turn the switch off. The unit keeps its last setpoint, and you or your old automation command it again. A floor, the shift of the water and the towel rail also stay as they are at that moment: **look whether one is still on, and switch it off yourself**.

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
| `learning` | `shadow`: learns and only shows its plan. `control`: a learned plan that passed its exam begins the preheat in place of the plan by `model`. `none`: does not learn | `shadow` |
| `water` | a sensor of the temperature of the water in the room's unit, for the learned model | the unit counts as equally strong at all times |
| `facades`: `azimuth`, `share` | where the windows look, in degrees of a compass (0 north, 90 east, 180 south), and the part of the room's glass there. The shares add up to 1 | needed if `sun` is above 0 |
| `model`: `loss`, `heat`, `sun`, `base` | [the numbers of the room](#the-numbers-of-a-room) | only the learned model makes a plan. In a `model`, `loss` and `heat` are needed, the others are 0; with `learning: none` the `model` is needed |
| **`floors`** | heated floors by name, in its own `floors`. They heat in summer too: turn their switch off then | no such rule |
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

Or give no numbers and let the integration [learn by itself](docs/getting-started.md#let-it-learn-by-itself).

## What it creates

| Entity | What it shows |
|---|---|
| `sensor.home_climate_status` | `ok`, `shadow` (no rule is switched on), `incomplete` (a setting is missing without which no room can be decided) or `not_configured`; the attributes hold the decision for every room and device, its reason, and the forecast |
| `switch.home_climate_rooms_control`, `…_floors_control`, `…_water_control`, `…_rail_control` | lets the rule command. One for each rule you described |
| `sensor.home_climate_<room>_air_target` | the temperature the room should have now |
| `binary_sensor.home_climate_<room>_call` | whether the room asks for its unit |
| `sensor.home_climate_<room>_correction` | how far the setpoint sent to the unit is from the target |

The last three exist for rooms with an `air` sensor.

Useful in the attributes of the status: under `rooms`, `skipped` says why a room gets no decision; under `commands`, `executed` says whether a command was sent or only shown; under `forecast`, `start` is the computed start, `errors` tells how far the model was from what happened, 1, 3 and 6 hours ahead, and `learned` holds the learned model: its state, its error and its plan.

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
- `inertia`: the model with walls and a slow unit, how it learns, and its exam.
- `episodes`: the journal. `profile`: reads the profile.
- The other files of `custom_components/home_climate` are the Home Assistant shell. It decides nothing.

These folders are pure: no network, no clock, no Home Assistant. The tests need only Python:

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
