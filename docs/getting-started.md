# Home Climate, step by step

This guide takes you from "there is an air conditioner in my Home Assistant" to a bedroom that is warm when you get up. You need no programming. Plan half an hour for the installation, one day for watching, and a week for the numbers of your rooms, most of which is waiting.

1. [How it thinks](#1-how-it-thinks)
2. [What you need](#2-what-you-need)
3. [Find your entities](#3-find-your-entities)
4. [Install it and describe one room](#4-install-it-and-describe-one-room)
5. [A day in the shadow](#5-a-day-in-the-shadow)
6. [Switch on one room](#6-switch-on-one-room)
7. [Warm up before you get up](#7-warm-up-before-you-get-up)
8. [Start the preheat by the forecast](#8-start-the-preheat-by-the-forecast)
9. [Let the tool estimate the numbers](#9-let-the-tool-estimate-the-numbers)
10. [Heated floors](#10-heated-floors)
11. [The water of a heat pump](#11-the-water-of-a-heat-pump)
12. [The towel rail](#12-the-towel-rail)
13. [Summer](#13-summer)
14. [Automations on top](#14-automations-on-top)
15. [When something does not work](#15-when-something-does-not-work)
16. [Switch off, go back, remove](#16-switch-off-go-back-remove)
17. [Words used here](#17-words-used-here)

**This is an early version. Most of the key functions have been checked, the newest have not been used by anybody yet**: see the [warning in the README](../README.md). If a step does not match what you see, please [tell us](https://github.com/ARFARAR/home-climate-ha/issues).

**The numbers in this guide are examples.** The forecast is only as good as the numbers of *your* rooms, and those come from your own history: steps 8 and 9.

Up to step 6 nothing in your home changes: the integration only watches and tells you what it would do.

**Do not rely on it to keep pipes from freezing.** Home Assistant can stop, a sensor can run flat. The frost protection built into your heating stays on, always.

## 1. How it thinks

```
  what it looks at                    what it decides                     what it commands

  air sensor of the room   ----+
  setpoint of the unit     ----+
  clock and your settings  ----+--->  How warm should it be now?   --->   a setpoint for the unit
  weather forecast         ----+      Does the room need heat?            (only if it differs)
  numbers of your room     ----+      When must heating begin?
```

Every five minutes it looks at the home and compares what should be with what is. If the unit already has the right setpoint, nothing is sent.

Three things are good to know from the start:

- **It moves the setpoint, nothing else.** An air conditioner has its own thermometer, often under the ceiling, where it is warmer than in your bed. If the air at your sensor is too cold and the unit thinks it is warm enough, the integration sets the unit a few degrees higher, until the air is right. So the unit may show 25 while you asked for 22. That is not a mistake.
- **A unit that is off stays off.** You, or an automation of yours, switch it on and choose heating or cooling.
- **It puts back what you change.** If you change the setpoint on the unit, the integration sets its own again within five minutes. To change the temperature, change the setting; to be left alone, switch the rule off.

## 2. What you need

- **Home Assistant 2026.12 or newer, set to degrees Celsius.** In a home set to °F it refuses to start.
- **A unit with a setpoint**: an air conditioner, a convector, a radiator thermostat, that is in Home Assistant as an entity whose name begins with `climate.`. The brand does not matter. It has to take whole degrees and show its setpoint.
- **An air sensor in the room**, a temperature sensor at the height of your bed or your chair, away from the sun, the unit, the window and the outer wall. You can start without one, but then the unit regulates by its own thermometer as before, and there is no preheat by forecast.
- For the forecast: **a weather entity with an hourly forecast**, and history of some days.

Heated floors, a heat pump and a towel rail are optional. Leave them for later.

## 3. Find your entities

Every device in Home Assistant has names such as `climate.bedroom`. The integration needs them exactly as they are.

1. Open *Developer tools > States*.
2. Type `climate.` into the filter of the entities. Find the unit of your room and look at its attributes on the right:

   | Attribute | What to look for |
   |---|---|
   | `temperature` | the setpoint. Missing? The unit may be off: switch it on and look again |
   | `current_temperature` | what the unit itself measures. Missing? Then you need `panel` in the profile, see the [README](../README.md#every-key) |
   | `min_temp`, `max_temp` | the range. The integration never leaves it |
   | `hvac_action` | `heating`, `idle` and so on. Without it the check of the forecast stays empty and [nothing is learned](#let-it-learn-by-itself); everything else works |

3. Find your air sensor the same way: it begins with `sensor.`, and its state is a number.
4. Find your weather: it begins with `weather.`.

Write the names down. This guide uses an invented home: `climate.bedroom`, `sensor.bedroom_air_temperature` and `weather.home`.

**Look for others who command the unit.** Do you have an automation, a schedule, a scene, or a timer in the app of the manufacturer that sets the temperature of this unit? Write it down too. You will switch it off in step 6. Two regulators on one unit fight: each puts back what the other did.

## 4. Install it and describe one room

**From the Marketplace** (it is part of Home Assistant; before 2026.11 it was the add-on known as HACS). You need to be an administrator and to have a free GitHub account.

1. *Settings > Marketplace*. The first time, read the warning and accept it.
2. *Add from link*, in the upper right corner.
3. Paste `https://github.com/ARFARAR/home-climate-ha` and choose *Add*. If Home Assistant asks you to connect GitHub, follow the steps it shows. If it asks for the type, choose the integration.
4. Open *Home Climate* in the list and choose *Install*, then *Install* again.
5. Restart Home Assistant if it asks for it.

**By hand**, if you prefer: on the page of this project on GitHub choose *Code*, then *Download ZIP*, unpack it, and copy the folder `custom_components/home_climate` into the folder `custom_components` next to your `configuration.yaml` (create it if it is not there). The result must be `custom_components/home_climate/manifest.json`. Then restart Home Assistant.

Now add it: *Settings > Devices & services > Add integration*, search for *Home Climate*, confirm. It has nothing to ask yet, and its status says `not_configured`.

**Describe one room.** Open the options of the integration (the gear icon or *Configure*) and paste this into the field *Profile of the house*, with your names:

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
```

It says: we are heating. The night is from 23:00 to 07:00. The bedroom should have 22 °C by day and 19 °C at night, measured by the air sensor.

Three rules for the text:

- **Times always in quotes**, `"07:00"`.
- The spaces at the start of the lines matter. Copy the example and change the words.
- Setpoints are whole degrees: 21 or 22, not 21.5.

If something is wrong, the form says where, and keeps your text. What it cannot notice is a wrong name: if you write the sensor of the kitchen, the bedroom is regulated by the kitchen.

## 5. A day in the shadow

The new entity `sensor.home_climate_status` now says `shadow`: the integration decides, but commands nothing. Open it in *Developer tools > States* and read its attributes:

```text
rooms:
  bedroom:
    target: 22          how warm it should be now
    call: true          the room asks for heat
    by_air: true        decided by your air sensor
    setpoint: 25        what the unit should be set to
    skipped: null       no reason to skip this room
    unit:
      setpoint: 22      what the unit is set to
      low: 16
      high: 30
commands:
  - rule: rooms
    room: bedroom
    degrees: 25
    executed: false     only shown: the switch is off
```

In words: the air is below 22, the unit thinks it is warm enough, so it would get 25.

**Leave it for a day and a night**, and then ask yourself these questions. *History* shows the past of `sensor.home_climate_bedroom_air_target`, `binary_sensor.home_climate_bedroom_call` and `sensor.home_climate_bedroom_correction`.

| Question | If not |
|---|---|
| Is `target` 22 by day and 19 at night? | check the times. Is the time zone of Home Assistant right? |
| Is `call` on when you find it too cold, and off when it is warm? | the sensor is in the wrong place, or it is the wrong one |
| Is `by_air` true all day? | the sensor is silent for more than two hours at a time: its battery, its radio, or it is one that reports rarely |
| Is `skipped` always `null`? | it says what is missing. A unit that is unreachable for a minute now and then does no harm |
| Is `setpoint` always a number you would dare to set? | check `unit`: is it the right device? |

In the shadow `call` may stay on for hours: the room does not get the heat it asks for. That is as it should be.

## 6. Switch on one room

1. **Switch off everything else that commands this unit**: the automations, schedules and timers from step 3.
2. Switch the unit on, in heating.
3. Turn on `switch.home_climate_rooms_control`.
4. The unit gets its setpoint at once, and the status is now `ok`. Look at `commands`: `executed` is `true`, and five minutes later the list is empty, because there is nothing left to send.

Stay near for the first hour. The air should move towards the target, and the unit should stop when it is there. The room will swing a little around the target, because the unit is only asked for heat below 21.8 °C, and the warm unit still gives heat after it has stopped.

One switch covers all rooms of the profile. That is why you should describe only one room at first. When it has run well for two or three days, add the next.

**The setpoint jumps back and forth?** Then somebody else is still commanding the unit. Turn off the switch and find it: *Settings > Devices & services*, open the unit, and look at its *Activity*.

## 7. Warm up before you get up

At 07:00 the day begins, and only then does the unit start to heat. To find the room warm, add a **preheat** to the schedule:

```yaml
schedule:
  night_start: "23:00"
  day_start: "07:00"
  preheat_start: "05:30"
  preheat_boost: 0
```

From 05:30 the target is the day setpoint. How early is right? Look at the history of one morning: how long did the room need from the night to the day setpoint?

`preheat_boost` adds whole degrees inside this window. It makes sense if electricity is cheaper at night: with a boost of 1 the room is a degree warmer at 07:00, and that heat lasts into the morning. Otherwise leave it at 0.

A room that is not used in the morning does not need it: write `preheat: false` in that room.

A fixed hour has a weakness: it is too early on a mild night and too late on a cold one. If that does not bother you, stop here. Many homes need nothing more.

## 8. Start the preheat by the forecast

The integration can compute the start itself: from the temperature in the room now, the forecast for the night, and a few **numbers about the room**. The weather it knows; the numbers it needs from you.

This works for heating only, and it needs the air sensor.

### The two numbers that matter

- `loss`: how fast the room cools. The part of the difference to the outdoor air that it loses in one hour. The smaller it is, the better the room keeps its heat.
- `heat`: how fast the unit warms it, in °C per hour, if nothing were lost.

You can read both from **one winter night** in the history of your air sensor. Choose a night when nobody opened a window, in which the unit did not heat for some hours and then heated without a pause. Only the hours without sun count.

An example. It was 3 °C outside all night:

| Time | Room | |
|---|---|---|
| 00:00 | 21.6 °C | the unit does not heat |
| 06:00 | 20.4 °C | it begins to heat |
| 08:00 | 23.0 °C | it is still heating, the sun is not up yet |

**Loss.** From 00:00 to 06:00 the room lost 1.2 °C in 6 hours:

- per hour: 1.2 / 6 = 0.2 °C
- the room was at 21.0 °C on average, so the difference to the outdoor air was 21.0 − 3 = 18 °C
- `loss` is 0.2 / 18 = 0.0111

**Heat.** From 06:00 to 08:00 it gained 2.6 °C in 2 hours:

- per hour: 2.6 / 2 = 1.3 °C. But meanwhile it also lost heat
- the room was at 21.7 °C on average, the difference was 18.7 °C, so it lost 0.0111 · 18.7 = 0.21 °C per hour
- `heat` is 1.3 + 0.21 = 1.51

Now write it into the profile. The section `weather` is new, and `preheat_start` is gone:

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
      model:
        loss: 0.0111
        heat: 1.51
weather:
  forecast: weather.home
```

Why is `preheat_start` gone? If it is there, **the earlier of the two begins the preheat**. With it, the forecast can only start earlier than your hour. Without it, a mild night also starts later. The price: when there is no forecast, for example because the internet is down, there is no preheat, and heating begins at 07:00. If a cold morning would be bad for you, keep a late `preheat_start`, such as `"06:15"`, as a safety net.

### Read the plan

In the status, under `forecast`. This is the plan of the room above at 23:00, with 21.9 °C in the room and a night of −8 °C ahead; the errors are invented:

```text
bedroom:
  target: 22
  ready_at: "2027-01-16T07:00:00+01:00"
  free: 19.36           how warm it would be at 07:00 without a preheat
  needed: true
  start: "2027-01-16T05:00:00+01:00"
  reachable: true       false: even heating from now on is not enough
  skipped: null
  errors:
    "1": {mean_abs: 0.12, bias: 0.05, count: 188}
    "3": {mean_abs: 0.31, bias: 0.14, count: 180}
    "6": {mean_abs: 0.7, bias: 0.4, count: 168}
```

The start is computed anew every five minutes and moves with the weather. Once the preheat has begun, it goes on until `day_start`. Only a learned model that may control puts it off again, when there is at least half an hour to spare.

**Trust it as far as its errors are small.** `errors` compares the model with what really happened in the last two days: 1, 3 and 6 hours ahead. `mean_abs` is how far off it was, `bias` in which direction, `count` how often it could be checked. In the flat this was made for, numbers from a single night missed by about 1 °C six hours ahead. That can move the start by most of an hour.

| What you see over some days | What to change, in small steps |
|---|---|
| ready too late, `bias` above zero: the room was colder than predicted | raise `loss` a little; if it happens only while heating, lower `heat` |
| ready too early, `bias` below zero | the other way round |
| good at night, wrong by day | the sun: see below |

### The sun

By night the sun does not matter. By day it does, and a sunny afternoon still warms the evening. If you give the model a number for the sun, it has to know where your windows look.

**The direction** of a facade is the direction you look when you stand inside and look straight out of the window: north 0, east 90, south 180, west 270.

- *With a map*: open a satellite map with north at the top, find your building, and imagine an arrow that leaves the window at a right angle. An arrow to the right is 90, one down and to the right 135, one down 180.
- *With the compass of a phone*: hold the phone flat, its upper edge towards the outside. Keep away from steel frames, radiators and loudspeakers, they turn the needle. Step out on the balcony if you can, and compare with the map.

Ten degrees more or less make little difference as long as the sun stands in front of the window.

**The share** is the part of the room's glass on that side. A corner room with a window of 3 m² to the south-east and one of 1 m² to the south-west has 3 / 4 = 0.75 and 1 / 4 = 0.25. The shares add up to 1.

The strength of the sun, `sun`, is hard to read from the history by hand. Leave it to the tool of the next step, or leave it out: then the facades are not needed either.

## 9. Let the tool estimate the numbers

With a week or more of history, `tools/climate_fit.py` finds all four numbers at once: also `sun`, and `base`, the warmth of people, computers and neighbours. **So far it has been proven only on simulated rooms**, so compare what it says with your estimate by hand. They should be of the same size.

You need a computer in your network with **Python 3.12 or newer** ([python.org](https://www.python.org/downloads/)) and the ZIP of this project from GitHub, unpacked.

1. **A key to your history.** In Home Assistant click your name, then *Security*, and create a *long-lived access token* at the bottom. Save it in a file `token.txt`, alone, without anything else. Whoever has this file can control your home: delete the file and the token when you are done.
2. **The rooms**, in a file `rooms.json` in the same folder:

   ```json
   {"rooms": {
     "bedroom": {
       "air": "sensor.bedroom_air_temperature",
       "unit": "climate.bedroom",
       "facades": [{"azimuth": 135, "share": 0.75}, {"azimuth": 225, "share": 0.25}]
     }
   }}
   ```

3. **Run it** in a terminal in the unpacked folder, with the address of your Home Assistant. On Windows write `py` instead of `python3`:

   ```
   python3 tools/climate_fit.py --url http://homeassistant.local:8123 --token-file token.txt --rooms rooms.json
   ```

It reads the history of these entities and the past weather, changes nothing, and ends with a block such as this one:

```text
# for the profile: rooms > bedroom > forecast
model:
  loss: 0.01130
  heat: 1.480
  sun: 0.001900
  base: 0.0400
```

Copy the numbers into the profile, together with the `facades`:

```yaml
rooms:
  bedroom:
    forecast:
      facades:
        - {azimuth: 135, share: 0.75}
        - {azimuth: 225, share: 0.25}
      model:
        loss: 0.0113
        heat: 1.48
        sun: 0.0019
        base: 0.04
```

**Is the result any good?** Look at two columns of the table above the block. `check °C` is how far the model missed in a part of the history it had not seen. `no change °C` is how far you would miss by saying "the temperature stays as it is". If the first is not clearly smaller, do not use the numbers.

| It says | What to do |
|---|---|
| `not enough data` | wait some days. Home Assistant keeps ten days of history unless you changed that; ask for fewer with `--days 5` |
| `heat is unknown` | the unit never heated in this time, or it heated all the time. Try after a colder, or a milder, week |
| `loss came out as …`, `heat came out as …` | something else moved the room: open windows, a stove, another heater, a sensor in the sun. Try another week |
| `the token is not accepted` | the file must hold the token alone |

**What leaves your home.** The tool asks Open-Meteo.com for the weather of these days. It sends your coordinates rounded to two decimals, about a kilometre, the directions of the windows and the number of days. The free service is for non-commercial use; look at its [terms](https://open-meteo.com/en/terms). Weather data by Open-Meteo.com, CC BY 4.0. If you do not want that, stay with the estimate by hand.

### Let it learn by itself

The integration can also find the numbers without you. It has a second, finer model that knows two things the four numbers cannot say: the walls store heat, and a radiator or a floor answers late. **It is new and has been tried in simulated rooms only.** So at first it only shows what it would do.

You need the air sensor, the `weather` section, and a unit that tells `hvac_action` in its attributes. This is all, the `model` is optional:

```yaml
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

Leave out `water` if you have no such sensor, and `facades` if you do not know them; the facades matter for a sunny room, the water where it is not always equally warm. If you add the water later, the room has to collect about five days with it first. Then wait. In the status, under `forecast` and the name of the room, look at `learned`:

| You see | It means |
|---|---|
| `state: collecting` | it needs six days with heating, or something is missing: read `reason` |
| `state: learned` | it passed its exam. `error` is how far it was off on the newest two days, six hours ahead; `rival` is the same for the numbers you gave |
| `state: not usable` | it is off by more than 0.5 °C, or your own numbers are better or could not be checked, or the last lesson is more than a week old. `reason` and an empty `rival` tell which. It tries again every two days |
| `used` | whether its plan begins the preheat |
| `window_open: true` | the air fell too fast: this hour teaches nothing |

Compare its `start` with yours for some mornings, and with what you feel. If it is right more often, write `learning: control`. If you then do not like it, write `shadow` again; what it has learned stays.

It learns only in the heating season, and only the beginning of the preheat depends on it. It never changes a setpoint, a limit or a switch.

### When the seasons change

The numbers **you** wrote are never changed automatically. Repeat this when the seasons change or when you change something: new windows, another fan speed, another water temperature.

## 10. Heated floors

A heated floor is slow. This rule heats it in a window you choose, usually that of the cheap night tariff, as late as possible, so that it is warm when the window ends.

> **What does your floor stand?** Wood, vinyl and glue are damaged by heat, some of them for good. Ask whoever laid the floor, or read the papers of the covering. Set the same limit in the thermostat of the floor itself: it works also when Home Assistant does not.

```yaml
floors:
  cheap_start: "00:00"
  cheap_end: "07:00"
  margin_minutes: 15
  floors:
    bathroom:
      unit: climate.bathroom_floor
      target: 27
```

- The first night the integration assumes that the floor warms by 3 °C per hour. It then learns the rate of your floor, a little with each night.
- At the end of the window the floor is switched off, **also if you switched it on yourself during the night**. If Home Assistant is down at that moment, or the thermostat does not answer, it stays on until that is over: one more reason for the limit in the thermostat. A floor you switch on later in the day is left alone.
- `target` is the temperature `climate.bathroom_floor` shows. If there is a sensor in the floor itself, name it as `probe`.
- This rule does not know the season. Turn its switch off in summer.

Watch it for a night first: the status shows under `floors` when it would start, `start_at`. Then turn on `switch.home_climate_floors_control`.

## 11. The water of a heat pump

Only for you if your heat pump has a **number** in Home Assistant that shifts the temperature of its water, often called *leaving water offset*: 0 is normal, 3 means three degrees warmer.

```yaml
water:
  offset: number.heat_pump_water_offset
  heating: {start: "00:00", end: "06:00", value: 3}
```

Inside the window the water is warmer, so the units and floors heat faster, and the house stores some heat. Outside the window the shift is always put back to 0. If the pump cannot be reached when the window is over, you get a message: the shift may still be on.

- Warmer water makes a heat pump work harder for the same heat. It pays only if the night is clearly cheaper. The integration does not compute that for you.
- Do not heat floors above the limit of their covering: warmer water reaches them too.
- The numbers of your rooms from step 8 were taken with a certain water temperature. If you change it, `heat` changes.

> **Cooling: take care.** Water that is too cold makes pipes, ceilings and floors wet, first inside the walls, where you do not see it. Do not write a `cooling` window with a negative value unless the system has a dew point protection and somebody who knows it agrees. This part has been tried only in tests.

If your home changes between heating and cooling, `mode` must be the entity that shows which one it is, see step 13.

## 12. The towel rail

For an electric towel rail on a switched plug, with a small temperature and humidity sensor **lying on the rail under the towel**. A wet towel makes the sensor damp: the rail heats, rests, and looks again until the towel is dry.

```yaml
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
```

It means: a towel is wet if it is 10 % damper than the hall. Heat then, but only if the rail is below 30 °C, and stop at 40 °C.

- **Electricity in a bathroom is work for an electrician.** The plug must be made for the power of the rail, and must be where no water gets.
- The rail stops at 50 °C whatever you write, after two hours in one go, and when the sensor is silent for an hour. All of that works through Home Assistant. It does not replace the rail's own thermostat.
- Are the numbers right for your sensor? Hang up a wet towel, then a dry one, and compare `humidity` with that of the hall in the history.
- After a long shower the whole bathroom is damp. The rail may then heat for a dry towel.

Under `rail` the status shows `wet` and `wanted`. When they are right for two days, turn on `switch.home_climate_rail_control`.

## 13. Summer

If the same units cool in summer, give each room a setpoint for it:

```yaml
rooms:
  bedroom:
    cool: 25
```

And tell the integration which season it is. Either write `mode: cooling` by hand, or name an entity that shows `heating` or `cooling` (or `heat` and `cool`), for example the mode of a heat pump:

```yaml
mode: select.heat_pump_mode
```

You can make such an entity yourself: *Settings > Devices & services > Helpers > Create helper > Dropdown*, with the two options `heating` and `cooling`.

- The integration does not change the mode of the units. Do that yourself, and do it together with `mode`: a unit in heating under a rule that thinks it is cooling does the opposite of what you want.
- `precool_start` and `precool_boost` (a negative number, such as −2) cool a room a little more in the early morning until `day_start`. This is a fixed window. **There is no forecast for cooling.**
- Turn off the rule of the floors.
- All of the cooling has been tried only in tests. Begin again with a day in the shadow, as in step 5.

## 14. Automations on top

Use entities instead of numbers for what you want to change often. Make a helper: *Settings > Devices & services > Helpers > Create helper > Number*, from 16 to 25 in steps of 1, and name it *Bedroom day*. Then write its name in the profile:

```yaml
rooms:
  bedroom:
    heat_day: input_number.bedroom_day
```

Now it can be on your dashboard, and an automation can change it. Lower by day when nobody is at home:

```yaml
alias: Bedroom cooler when everybody has left
triggers:
  - trigger: state
    entity_id: zone.home
    to: "0"
    for: "01:00:00"
actions:
  - action: input_number.set_value
    target:
      entity_id: input_number.bedroom_day
    data:
      value: 19
```

You need a second one that sets it back when somebody comes home.

A unit that is off stays off, so an open window is easy:

```yaml
alias: Bedroom unit off while the window is open
triggers:
  - trigger: state
    entity_id: binary_sensor.bedroom_window
    to: "on"
    for: "00:02:00"
actions:
  - action: climate.turn_off
    target:
      entity_id: climate.bedroom
```

And a message when the integration cannot decide:

```yaml
alias: Home Climate needs attention
triggers:
  - trigger: state
    entity_id: sensor.home_climate_status
    to: "incomplete"
    for: "00:30:00"
actions:
  - action: notify.my_phone
    data:
      message: "{{ state_attr('sensor.home_climate_status', 'reason') }}"
```

Do not let an automation set the **setpoint of a unit** that a rule commands. Change the setting instead.

## 15. When something does not work

Look at `sensor.home_climate_status` first. It usually says it.

| What you see | What to do |
|---|---|
| The status is `not_configured` | the profile is empty, or has no room, floor, water or rail |
| The status is `shadow`, and nothing happens | the switches are off: step 6 |
| The status is `incomplete` | the schedule is not complete, and no room gets a command. `reason` names the setting that is missing: usually a helper that was renamed, or a boost outside its range. The units keep their last setpoint; floors, water and rail go on |
| `skipped: unit unreachable` | the unit is `unavailable` in Home Assistant, or does not tell its range. Look at its own integration |
| `skipped: unit reports no setpoint` | many units show none while they are off or only ventilate. Switch the unit on, in heating |
| `skipped: pump mode unknown` | the entity of `mode` shows something else than heating or cooling |
| `skipped: setpoint missing` | `cool` is not in the profile while cooling, or a helper shows no whole number between 5 and 35 |
| `by_air` is `false` | the room has no `air` in the profile, or there is no fresh value from the air sensor or from the unit's own thermometer. The unit gets the plain target and regulates by itself |
| `executed` is `false` although the switch is on | the command failed; the reason is in *Settings > System > Logs*. It is tried again in five minutes |
| The unit shows 25, and I asked for 22 | right so, see step 1. Look at `sensor.home_climate_bedroom_air_target` for what you asked for |
| The setpoint jumps back and forth | something else commands the unit: step 6 |
| The room gets too warm | the sensor is in a cold place, or the unit gives heat long after it stops. Is `preheat_boost` above 0? |
| The room stays too cold although `call` is on | the unit does all it can, or it is off, or its highest setpoint is too low. The integration cannot make a unit stronger |
| No plan, `skipped: no air reading` | as for `by_air` |
| No plan, `skipped: no forecast` | the weather entity has no hourly forecast, or the internet was down for more than six hours |
| `errors` have `count: 0` | wait a day. If it stays so, the unit does not tell `hvac_action`, or your model has `sun` and the weather entity no cloud cover |

**Asking for help.** Open [an issue](https://github.com/ARFARAR/home-climate-ha/issues) and add the attributes of the status, or the diagnostics: *Settings > Devices & services > Home Climate*, three dots, *Download diagnostics*. **Look through them first**: they hold the names of your rooms and devices, and the times you get up and go to bed. Change what you do not want to publish.

## 16. Switch off, go back, remove

- **Pause a rule:** turn off its switch. Then **look at the unit**: it keeps the last setpoint it was given, and that may be 25 or 19. Set it to what you want. The same goes for the shift of the water, the floor and the towel rail.
- **Go back to your old automations:** turn off the switch first, and only then turn the automations on.
- **Update:** Home Assistant offers new versions like its other updates. Restart afterwards. The switches stay as they were.
- **Remove:** pause all rules as above; *Settings > Devices & services > Home Climate*, three dots, *Delete*; then remove it in the Marketplace, or delete the folder `custom_components/home_climate`. Your units work as before. What it has recorded stays in the folder `.storage` next to your `configuration.yaml`, in the files whose names begin with `home_climate`; you may delete them while Home Assistant is stopped.

## 17. Words used here

| Word | Meaning |
|---|---|
| azimuth | a direction in degrees of the compass: north 0, east 90, south 180, west 270 |
| call | the room asks for heat, or for cold in summer |
| entity | one thing in Home Assistant: a unit, a temperature |
| episode | one time a room or a floor was brought to its target, kept in the journal |
| forecast, plan | what the weather will be, and when heating has to begin because of it |
| helper | an entity you make yourself, to hold a number or a time |
| hysteresis | the small gap between "too cold" and "warm enough", so that a unit does not start and stop all the time |
| model | the numbers that describe how a room warms and cools |
| offset, shift | degrees added to the usual water temperature of a heat pump |
| panel | the thermometer the unit itself regulates by |
| preheat, precool | heating or cooling before the day begins |
| profile | your description of the home |
| rule | one of four parts: rooms, floors, water, rail. Each has its own switch |
| setpoint | the temperature a unit is set to |
| shadow | the rule decides and shows it, but commands nothing |
| target | the temperature the room should have now |
