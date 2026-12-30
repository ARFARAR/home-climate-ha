# The algorithms of Home Climate

What the integration computes, why, with which numbers, and where it is wrong. You do not need this page to use it: the [guide](docs/getting-started.md) is for that.

Every section carries a mark:

- **in use**: its tests pass, and the version before this one is switched on in one flat since the end of December 2026; the result there has not been measured yet;
- **simulated only**: its tests pass, and nobody has lived with it yet;
- **estimate**: the formula or its numbers are not measured, read the result with doubt.

1. [How a decision is made](#1-how-a-decision-is-made)
2. [Windows on the clock](#2-windows-on-the-clock)
3. [The target of a room](#3-the-target-of-a-room)
4. [The air thermostat](#4-the-air-thermostat)
5. [The thermal model of a room](#5-the-thermal-model-of-a-room)
6. [Fitting the model to history](#6-fitting-the-model-to-history)
7. [Predicting a room](#7-predicting-a-room)
8. [The latest start of a preheat](#8-the-latest-start-of-a-preheat)
9. [Where the sun stands](#9-where-the-sun-stands)
10. [How much sun falls on a facade](#10-how-much-sun-falls-on-a-facade)
11. [Checking the model on the past](#11-checking-the-model-on-the-past)
12. [Heated floors](#12-heated-floors)
13. [The water of a heat pump](#13-the-water-of-a-heat-pump)
14. [The towel rail](#14-the-towel-rail)
15. [The journal of episodes](#15-the-journal-of-episodes)
16. [When something is missing](#16-when-something-is-missing)
17. [The model that learns by itself](#17-the-model-that-learns-by-itself)
18. [What is not done, and why](#18-what-is-not-done-and-why)

The examples are Python as you would type it into its console, with the answers of the code below each line. They are run with the tests of the project, so they cannot differ from what the code does. All houses are invented. They share these lines:

```python
>>> import dataclasses
>>> import datetime
>>> import math
>>> from home_climate.climate import *
>>> from home_climate.episodes import Sample, Subject, observe
>>> from home_climate.forecast import *
>>> from home_climate.thermal import *
>>> clock, UTC = datetime.time, datetime.timezone.utc
```

## 1. How a decision is made

**in use**

Every five minutes, and at once when a setting or an air sensor changes, the integration takes one picture of the house, the *snapshot*: what each device reports, the time, your settings. One function takes the snapshot and a small memory and gives back commands, a new memory and a report:

```math
(\text{snapshot},\ \text{memory}) \longrightarrow (\text{commands},\ \text{memory}',\ \text{report})
```

It has no clock, no network and no Home Assistant inside, so the same input always gives the same output, and all of it can be tested on a computer without a single device.

A command is only the **difference** between what a rule wants and what the device reports. Nothing remembers "I have already sent this". If a command was lost, the next picture shows the difference again, and the command is sent again. If you change a setpoint by hand, it is changed back within five minutes: switch the rule off if you do not want that.

## 2. Windows on the clock

**in use**

A window is `start <= time < end`. It may pass midnight. A window that starts when it ends is empty: that is how a setting you left out has no effect.

```python
>>> inside(clock(23), clock(7), clock(2)), inside(clock(23), clock(7), clock(7))
(True, False)
>>> inside(clock(7), clock(7), clock(7))
False

```

Limit: on the two nights a year when the clock changes, a pause or a run that is measured in hours may be one hour longer or end early.

## 3. The target of a room

**in use** for heating, **simulated only** for cooling

Heating:

| Time | Target |
|---|---|
| day | `heat_day` |
| `night_start` to `day_start` | `heat_night` |
| from the computed start to `day_start` | `heat_day` |
| `preheat_start` to `day_start` | `heat_day` + `preheat_boost` |

The lower line wins. The two preheats have different aims. The computed start ([section 8](#8-the-latest-start-of-a-preheat)) is there to have the room at its day setpoint in time, so it never asks for more. The boost inside your own window is extra heat you decided to store, for example at a cheap night tariff, so it is never taken earlier than you said.

A preheat that has begun lasts until day start, even if a later forecast says that it could have waited: a unit that starts and stops all night helps nobody. The one exception is a [learned model](#17-the-model-that-learns-by-itself) that may control: it puts a preheat off when there is at least half an hour to spare.

Cooling: `cool`, plus the (negative) `precool_boost` from `precool_start` to `day_start`. Nothing here is computed from the forecast.

A bedroom of 22 °C by day and 19 °C by night, with its own preheat window from 05:30 with a boost of 1 °C, and a start of 04:30 computed for this night:

```python
>>> settings = Settings(night_start=clock(23), day_start=clock(7), preheat_start=clock(5, 30),
...                     precool_start=clock(5), preheat_boost=1, precool_boost=-2)
>>> def ask(hour, minute=0, air=20.0, panel=20.0, mode=Mode.HEATING, memory=Memory()):
...     bedroom = Room(heat_day=22, heat_night=19, cool=25, preheat=True, air=Reading(air, age=60), panel=panel,
...                    unit=Unit(setpoint=20, low=16, high=30), preheat_start=clock(4, 30))
...     now = datetime.datetime(2026, 1, 16, hour, minute)
...     return decide(Snapshot(now, mode, settings, {"bedroom": bedroom}), memory)
>>> [ask(*time).report["bedroom"].target for time in ((22, 0), (2, 0), (4, 45), (5, 45), (7, 0))]
[22, 19, 22, 23, 22]
>>> [ask(hour, mode=Mode.COOLING).report["bedroom"].target for hour in (6, 12)]
[23, 25]

```

Limits: setpoints are whole degrees, because that is what many units take. There is one schedule for all rooms and all days of the week; a setting may be an entity, so an automation of yours can change it.

## 4. The air thermostat

**in use**

Most units regulate by their own thermometer: in the unit under the ceiling, or in a wall panel. It may be a degree or two away from the air you feel. If you give the room an air sensor, the integration decides by that sensor whether the room needs heat, and then *talks the unit into it* with the only thing it commands, a setpoint.

**First, the call.** With the target $T^*$, the air $T_a$ and the hysteresis $h$, heating:

```math
\text{call} = \begin{cases} \text{on} & T_a \le T^* - h \\ \text{off} & T_a \ge T^* \\ \text{as before} & \text{between} \end{cases}
```

A call changes at most once per *dwell*. Cooling is the mirror image: on at $T^* + h$, off at $T^*$.

**Second, the setpoint.** Let $T_p$ be the temperature the unit regulates by. While the room calls for heat, the setpoint must be clearly above $T_p$, or the unit stops by itself; while it does not call, clearly below. A setpoint less than the *margin* beyond $T_p$ on the right side is moved to

```math
\text{round}(T_p) + \text{push} \quad\text{(calls)} \qquad\qquad \text{round}(T_p) - \text{push} \quad\text{(does not call)}
```

One that is already beyond it is left alone, so the unit does not get a new number every few minutes. In the end the setpoint is kept inside the range the unit itself reports.

```python
>>> Tuning()
Tuning(hysteresis=0.2, dwell=600.0, push=2, margin=1, stale=7200.0)

```

| Constant | Value | Why |
|---|---|---|
| hysteresis | 0.2 °C | more than the noise of a common air sensor, less than one feels |
| dwell | 600 s | spares the unit short runs |
| push | 2 °C | the unit then neither stops nor starts by itself |
| margin | 1 °C | the closest a setpoint may be to the panel and still count as clear |
| stale | 7200 s | many sensors report only changes and are silent this long in steady air |

The target is 22 °C. The air is at 21.8, but the panel, in a warm corner, shows 22.6. A setpoint of 22 would leave the unit off. The room calls, and the unit gets 23 + 2 = 25:

```python
>>> cold = ask(12, air=21.8, panel=22.6)
>>> cold.report["bedroom"]
RoomReport(target=22, call=True, by_air=True, setpoint=25, skipped=None)

```

Five minutes later the air is at 22.0. The dwell is not over, so nothing changes; five more minutes, and the call ends. The unit gets 23 − 2 = 21:

```python
>>> [ask(12, minute, air=22.0, panel=22.7, memory=cold.memory).report["bedroom"].setpoint for minute in (5, 10)]
[25, 21]

```

Limits:

- Without a fresh reading of the air or of the panel the unit gets the plain target and regulates by itself, as it did before you installed this.
- A unit that only goes up to 26 °C cannot be made to heat while its panel shows more than about 25 °C.
- The setpoint you see on the unit is not the temperature of the room. That confuses guests.
- **Power and mode are never commanded.** A unit that is off stays off.

## 5. The thermal model of a room

**estimate**: one number for each effect cannot describe a room exactly

A room is treated as one lump with one temperature $T$. Four things change it, in °C per hour:

```math
\frac{dT}{dt} = \underbrace{\text{loss}\,(T_{out} - T)}_{\text{walls, windows, air}} + \underbrace{\text{heat}\cdot u}_{\text{the unit}} + \underbrace{\text{sun}\cdot G}_{\text{the windows}} + \underbrace{\text{base}}_{\text{all the rest}}
```

| Symbol | Unit | Meaning |
|---|---|---|
| `loss` | 1/h | how much of the difference to the outdoor air is lost in an hour |
| `heat` | °C/h | what the running unit adds |
| $u$ | 0 to 1 | the share of the time the unit runs |
| `sun` | °C/h per W/m² | what the sun on the facade adds |
| $G$ | W/m² | the sun on the room's facades, [section 10](#10-how-much-sun-falls-on-a-facade) |
| `base` | °C/h | people, computers, warm neighbours |

$1/\text{loss}$ is the *time constant*: the hours in which a room without any heat would lose 63 % of its difference to the outdoor air.

The model is computed in steps of a quarter of an hour, each with the rate at its beginning:

```math
T_{k+1} = T_k + \Delta t \cdot \left(\text{loss}\,(T_{out,k} - T_k) + \text{heat}\,u_k + \text{sun}\,G_k + \text{base}\right)
```

A room at 21 °C, 1 °C outside, the unit runs, 100 W/m² of sun: 0.012 · (1 − 21) + 1.5 + 0.002 · 100 + 0.05 = 1.51 °C per hour, so after a quarter of an hour

```python
>>> model = Model(loss=0.012, heat=1.5, sun=0.002, base=0.05, error=math.nan)
>>> [round(room, 4) for room in predict(model, 21.0, [Drive(outdoor=1.0, heating=1.0, sun=100.0)], hours=0.25)]
[21.3775]

```

Limits, all of them real:

- Air warms in minutes, walls in hours. One lump knows only the mean of both, so the first half hour of a preheat goes faster than the model says, and the last goes slower.
- `heat` is one number. With a heat pump it depends on the water temperature, and that on the weather.
- Wind, open windows and doors, and a neighbour who goes on holiday are not in it.
- The numbers are yours to give, and nothing changes them. A finer model that learns its own stands beside this one: [section 17](#17-the-model-that-learns-by-itself).

## 6. Fitting the model to history

**simulated only**: the tool finds the numbers of invented rooms; the flat this comes from still runs on numbers estimated by hand

[`tools/climate_fit.py`](tools/climate_fit.py) looks for the four numbers that explain the recorded history best. From each step comes one equation, with the rate that was seen on the left:

```math
\frac{T_{k+1} - T_k}{\Delta t} = \text{loss}\,(T_{out,k} - T_k) + \text{heat}\,u_k + \text{sun}\,G_k + \text{base} + \varepsilon_k
```

The numbers with the smallest $\sum \varepsilon_k^2$ are found with the normal equations, by elimination with pivoting. Each column is first scaled to the length 1, so that watts and shares of an hour are treated alike.

Two rules keep it honest.

**A gap is a gap.** A step is used only if all its values and the next temperature are known. Nothing is interpolated, and nothing missing is read as zero.

**What never changed is not known.** If the unit never ran in the period, no history can tell how strong it is. The answer is then `None`, not 0. If two causes always moved together, or fewer than 96 usable steps are left (one day of quarter hours, the least that holds a whole daily cycle), the fit refuses.

Two invented days, the unit on from 5 to 7, and the same two days with the unit off:

```python
>>> def two_days(runs):
...     drives = [Drive(outdoor=3 * math.sin(step / 15), heating=float(runs and 20 <= step % 96 < 28),
...                     sun=max(0.0, 300 * math.sin((step % 96 - 32) / 10))  if 32 <= step % 96 < 64 else 0.0)
...               for step in range(192)]
...     rooms = [21.0, *predict(model, 21.0, drives, hours=0.25)]
...     return [Step(room, drive.outdoor, drive.heating, drive.sun) for room, drive in zip(rooms, drives)]
>>> fitted = fit(two_days(runs=True), hours=0.25)
>>> [round(value, 4) for value in (fitted.loss, fitted.heat, fitted.sun, fitted.base)], fitted.steps
([0.012, 1.5, 0.002, 0.05], 191)
>>> print(fit(two_days(runs=False), hours=0.25).heat)
None
>>> fit(two_days(runs=True)[:60], hours=0.25)
Traceback (most recent call last):
home_climate.thermal.NotEnoughData: 59 usable steps, 96 needed

```

The tool fits on the first three quarters of the period and predicts the last quarter, six hours at a time. Next to the error of these predictions it prints the error of the simplest guess, "the temperature does not change". A model that is no better than that is not worth using.

Limits:

- The sensor decides what is fitted. One in an outer wall describes the wall.
- A week in which the unit ran all the time cannot tell `heat` from `base`.
- The tool takes the sun from a weather model, the integration computes it from the clouds ([section 10](#10-how-much-sun-falls-on-a-facade)). The two do not agree exactly, and `sun` carries the difference.
- Least squares believes every number. A sensor that was in the sun for an hour a day spoils the result without a warning.

## 7. Predicting a room

**in use**, with an **estimate** for a model

The weather of each step is the forecast hour that covers it, the sun is taken at the middle of the step. During the night the room does not fall freely: its thermostat holds the night setpoint. So after each step

```math
T_{k+1} \leftarrow \max(T_{k+1},\ \text{setpoint in force at step } k)
```

An invented room at 22 °C, −5 °C outside, the night setpoint 19 °C; the room after each hour of the night:

```python
>>> plain = Model(loss=0.02, heat=1.7, sun=0.0, base=0.0, error=math.nan)
>>> home = Place(latitude=50.0, longitude=10.0)
>>> evening = datetime.datetime(2026, 1, 15, 23, tzinfo=UTC)
>>> weather = [Hour(evening + hours * HOUR, outdoor=-5.0, cloud=80.0) for hours in range(8)]
>>> rooms = trajectory(plain, 22.0, evening, 32, weather, [0.0] * 32, home, [], hold=19.0)
>>> [round(room, 1) for room in rooms[3::4]]
[21.5, 20.9, 20.4, 19.9, 19.4, 19.0, 19.0, 19.0]

```

If the forecast does not cover a step, there is no prediction, and the status says so. An unknown cloud cover is never taken for a clear sky.

Limit: the thermostat of the model is perfect. It lifts a room that is below its setpoint at once, while a real one needs time. Late in the evening, in a room that has not reached its day setpoint yet, the prediction is too warm.

## 8. The latest start of a preheat

**in use**, with an **estimate** for a model

The question is: *when, at the latest, must the unit start so that the room is at its day setpoint at day start?*

1. Predict the room to day start without a preheat. That is `free`. Is it at the target? Then nothing is needed.
2. Try the last quarter of an hour before day start: from the temperature the room will have then, heat without a pause. Is the target reached?
3. If not, try one step earlier, and so on. The first start that works is the latest one.
4. If even heating from now on is not enough, start now, and say that it is not `reachable`.

```math
\text{start} = \max\,\{\, t \ :\ T(\text{day start} \mid \text{full heat from } t) \ge T^* \,\}
```

Trying the starts one by one is slower than solving an equation, but there are at most 96 of them in a day, and it works with any weather and any sun.

The same room as above:

```python
>>> morning = evening + 8 * HOUR
>>> made = plan(plain, 22.0, evening, morning, 22.0, weather, home, [], hold=19.0)
>>> made.free, made.needed, f"{made.start:%H:%M}", made.reachable
(19.0, True, '04:30', True)

```

Check it by hand. During the preheat the room is at about 20.5 °C, so it loses 0.02 · 25.5 = 0.51 °C per hour, and the unit adds 1.7: together about 1.2 °C per hour. At 04:30 the room is at 19.2 °C. The missing 2.8 °C take about 2.4 hours, and there are 2.5. A quarter of an hour later is too late:

```python
>>> def ready(hours):
...     steps = round(hours / STEP_HOURS)
...     return trajectory(plain, rooms[-steps - 1], morning - hours * HOUR, steps, weather, [1.0] * steps, home, [])[-1]
>>> round(ready(2.5), 1), round(ready(2.25), 1)
(22.2, 21.7)

```

The plan is made anew in every round from the present temperature and the last forecast. Only its start is used, in the target of [section 3](#3-the-target-of-a-room). If you also set a `preheat_start`, the earlier of the two begins the preheat. So **to let a mild night start later than a fixed hour, leave `preheat_start` out**; the price is that without a forecast, for example without internet, there is then no preheat at all.

`python3 tools/demo.py` simulates two such nights and compares them with a fixed hour.

Limits: heating only. A plan is as good as its model, see [section 11](#11-checking-the-model-on-the-past). It does not know that a heat pump may be busy with the hot water.

## 9. Where the sun stands

**in use**, compared with Home Assistant's own `sun.sun` at one place: within 0.5°

The low-precision formulas of the *Astronomical Almanac*. With $n$ the days since noon UTC on 1 January 2000:

```math
\begin{aligned}
L &= 280.460° + 0.9856474°\,n && \text{mean longitude} \\
g &= 357.528° + 0.9856003°\,n && \text{mean anomaly} \\
\lambda &= L + 1.915°\sin g + 0.020°\sin 2g && \text{ecliptic longitude} \\
\varepsilon &= 23.439° - 0.0000004°\,n && \text{tilt of the Earth's axis} \\
\alpha &= \operatorname{atan2}(\cos\varepsilon\sin\lambda,\ \cos\lambda), \quad \delta = \arcsin(\sin\varepsilon\sin\lambda) && \text{right ascension, declination} \\
H &= 280.46062° + 360.98564737°\,n + \text{longitude} - \alpha && \text{hour angle}
\end{aligned}
```

and from these, at the latitude $\varphi$, the direction to the sun:

```math
\begin{aligned}
\text{up} &= \sin\varphi\sin\delta + \cos\varphi\cos\delta\cos H \\
\text{north} &= \cos\varphi\sin\delta - \sin\varphi\cos\delta\cos H \\
\text{east} &= -\cos\delta\sin H
\end{aligned}
```

The elevation is the angle of *up* above the other two, the azimuth the angle from north over east. At 50° north and 10° east, near noon on the longest and the shortest day, and on a March morning:

```python
>>> for when in ((2026, 6, 21, 11, 22), (2026, 12, 21, 11, 18), (2026, 3, 20, 8, 0)):
...     elevation, azimuth = position(datetime.datetime(*when, tzinfo=UTC), home)
...     print(f"elevation {elevation:.1f}°, azimuth {azimuth:.1f}°")
elevation 63.4°, azimuth 180.1°
elevation 16.6°, azimuth 180.0°
elevation 23.3°, azimuth 121.1°

```

You can check the first two: at noon the elevation is 90° − latitude ± the tilt of the axis, 40° + 23.4° and 40° − 23.4°.

Limit: the bending of light by the air, about half a degree at the horizon, is left out.

## 10. How much sun falls on a facade

**estimate**: textbook formulas, never compared with a measurement here. No irradiance sensor is used

**A clear sky** (Haurwitz, 1945), with the elevation $\gamma$ of the sun:

```math
G_0 = 1098\,\sin\gamma\ e^{-0.057/\sin\gamma}\quad\text{W/m² on level ground}
```

**Clouds** (Kasten and Czeplak, 1980), with $N$ the covered share of the sky, 0 to 1:

```math
G = G_0\,(1 - 0.75\,N^{3.4}) \qquad\qquad D = G\,(0.3 + 0.7\,N^2)
```

$D$ is the diffuse part that comes from the whole sky. The rest comes straight from the sun.

**The facade**, vertical, facing the azimuth $a_f$, with the sun at the azimuth $a$. A wall sees half of the sky and half of the ground, and the ground reflects a fifth, the usual value for a town and for grass:

```math
G_f = \frac{G - D}{\sin\gamma}\,\max\!\left(0,\ \cos\gamma\,\cos(a - a_f)\right) + \frac{D}{2} + \frac{0.2\,G}{2}
```

A south facade with the sun at 30° in the south-south-east, under a clear, a half covered and an overcast sky:

```python
>>> [round(facade_irradiance(30.0, 150.0, cloud, 180.0)) for cloud in (0, 50, 100)]
[637, 512, 73]
>>> print(facade_irradiance(30.0, 150.0, None, 180.0))
None

```

A room with windows on several facades gets the sum, each weighed by its share of the glass.

Limits:

- Balconies, trees, the house across the street, blinds and curtains are not known.
- "Half covered" by thin high clouds or by thick low ones is the same number.
- The formulas come from measurements at particular places. They were not adjusted to yours.

What does not depend on the angles, such as the glass and the size of the room, is in the coefficient `sun`. What does depend on them stays an error.

## 11. Checking the model on the past

**in use**

The integration keeps a trace of the last 48 hours: the room, whether the unit heated, the outdoor air, the clouds. From every quarter of an hour of the trace it predicts 1, 3 and 6 hours ahead, with the heating and the weather that were recorded, and compares with the temperature that was recorded:

```math
e_i = T^{predicted}_i - T^{recorded}_i \qquad \text{mean abs} = \frac{1}{n}\sum |e_i| \qquad \text{bias} = \frac{1}{n}\sum e_i
```

`mean_abs` tells how far off the model is, `bias` in which direction: above zero, the room was colder than predicted. A stretch with a gap in it is not counted, and with no stretch at all the answer is "none", not 0.

A room that really loses 0.02 per hour, judged by a model that believes 0.015:

```python
>>> trace = [Point(evening + step * STEP, room, heating=False, outdoor=-5.0, cloud=80.0)
...          for step, room in enumerate(trajectory(plain, 22.0, evening, 32, weather, [0.0] * 32, home, []))]
>>> believed = Model(loss=0.015, heat=1.7, sun=0.0, base=0.0, error=math.nan)
>>> for hours, error in backtest(believed, trace, home, [], (1.0, 3.0, 6.0)).items():
...     print(f"{hours:g} h: mean_abs {error.mean_abs:.2f}, bias {error.bias:+.2f}, count {error.count}")
1 h: mean_abs 0.12, bias +0.12, count 28
3 h: mean_abs 0.37, bias +0.37, count 20
6 h: mean_abs 0.72, bias +0.72, count 8

```

**What to expect.** In the flat this comes from, an early model with numbers estimated from a single night missed by about 1 °C six hours ahead. An error of 1 °C in a room that warms by 1.2 °C per hour moves the start by most of an hour.

Limit: the check uses the weather that came, a plan uses the weather that was forecast. So a plan is worse than its check.

## 12. Heated floors

**in use**

A floor is slow and often on a cheap tariff at night. It should be warm at the *end* of the cheap window, and not at two in the morning. With the target $T^*$, the floor now $T$ and its rate $r$ in °C per hour:

```math
\text{start} = \text{end} - \frac{\max(T^* - T,\ 0)}{r} - \text{margin}, \qquad \text{not before the window opens}
```

**The rate is learned**, once for each run. If the floor rose from $T_0$ to its highest reading $T_1$ in $t$ hours:

```math
r' = \tfrac{1}{2}\,r + \tfrac{1}{2}\,\frac{T_1 - T_0}{t}
```

rounded to 0.1 and kept between 0.5 and 10. So one odd night moves it only halfway. The numbers of a room are learned in another way: [section 17](#17-the-model-that-learns-by-itself).

```python
>>> FloorTuning()
FloorTuning(rate=3.0, fallback_hours=4.0, min_rise=3.0, min_learn_seconds=900.0, rate_min=0.5, rate_max=10.0, learn_weight=0.5)

```

| Constant | Value | Why |
|---|---|---|
| rate | 3 °C/h | assumed before the first lesson |
| fallback_hours | 4 h | heating time of a floor whose temperature is unknown |
| min_rise | 3 °C | less is mostly the step and the lag of the sensor: not a lesson |
| min_learn_seconds | 900 s | a shorter run tells about the sensor, not about the floor |
| rate_min, rate_max | 0.5, 10 °C/h | slower would need more than any window has, faster than a heating mat can be |
| learn_weight | 0.5 | the share of the last run in the new rate |

The window is 00:00 to 07:00, the margin 15 minutes, the target 28 °C, and the floor is at 22 °C. Six degrees at 3 °C per hour are two hours, so the start is 04:45. The floor is then at 28 °C at 06:15, after 1.5 hours: 4 °C per hour. The new rate is 3.5:

```python
>>> cheap = FloorSettings(clock(0), clock(7), margin_minutes=15)
>>> house = Settings(clock(23), clock(7), clock(7), clock(7), 0, 0, floors=cheap)
>>> def floor(hour, minute, value, on, memory=Memory()):
...     bathroom = Floor(target=28, value=value, unit=FloorUnit(on, setpoint=28, high=35))
...     now = datetime.datetime(2026, 1, 16, hour, minute)
...     return decide(Snapshot(now, Mode.HEATING, house, {}, {"bathroom": bathroom}), memory)
>>> waiting = floor(0, 30, 22.0, on=False)
>>> f"{waiting.floors['bathroom'].start_at:%H:%M}", waiting.commands
('04:45', ())
>>> started = floor(4, 45, 22.0, on=False, memory=waiting.memory)
>>> started.commands
(SetFloor(rule='floors', floor='bathroom', on=True, degrees=28),)
>>> warm = floor(6, 15, 28.0, on=True, memory=started.memory)
>>> warm.floors["bathroom"].state, warm.floors["bathroom"].rate
('done', 3.5)

```

At the end of the window the floor is switched off, **whoever switched it on**. A floor you switch on later in the day is left alone.

Limits: the rate does not know about the weather, and the rule does not know the season: in summer switch it off. A floor that cannot reach its target in the window is still switched off at its end. A target may be at most 35 °C; an entity that shows more counts as missing, and the floor is not heated; one that is already on is still switched off at the end of the window. Only you know what your covering stands.

## 13. The water of a heat pump

**in use** for heating; cooling and the alert are **simulated only**

Some heat pumps offer an *offset* of the leaving water: a few degrees more or less than their weather curve asks for. Warmer water at night makes all units of the house stronger and stores heat while electricity is cheap. It also makes a heat pump less efficient. Whether it pays depends on your tariff; the integration does not compute that.

The rule is the simplest here: your offset inside the season's window, 0 outside, kept in the range the pump reports.

**The alert.** If the pump stops answering while the last offset seen was not 0, and no window is open, the offset may be stuck for days. You are told once, and the message goes away when the pump is back.

```python
>>> windows = WaterSettings(heating=WaterWindow(clock(0), clock(6), 3), cooling=WaterWindow(clock(0), clock(0), 0))
>>> def pump(hour, mode, offset, memory=Memory()):
...     rules = Settings(clock(23), clock(7), clock(7), clock(7), 0, 0, water=windows)
...     state = Water(mode, offset, low=-10, high=10)
...     return decide(Snapshot(datetime.datetime(2026, 1, 16, hour), Mode.HEATING, rules, {}, water=state), memory)
>>> night = pump(1, Mode.HEATING, 0)
>>> night.commands
(SetWaterOffset(rule='water', value=3),)
>>> raised = pump(2, Mode.HEATING, 3, night.memory)
>>> silent = pump(7, None, None, raised.memory)
>>> [type(command).__name__ for command in silent.commands]
['Alert']
>>> pump(8, None, None, silent.memory).commands
()

```

Limits: an alert is not repeated, even if its message was lost. For cooling, colder water means condensation: see the [guide](docs/getting-started.md#11-the-water-of-a-heat-pump).

## 14. The towel rail

**in use**

A temperature and humidity sensor lies on the rail, under the towel. A wet towel makes the air around the sensor damp. If it is damper than the rest of the home, the rail heats until it is warm enough, rests, and looks again.

**Why the plain humidity is not enough.** Relative humidity depends on temperature. A sensor on a warm rail shows a low number even under a wet towel. So the reading is also converted to what the *same amount of water* would show at the temperature of the hall. The saturation pressure of water vapour comes from the Magnus formula:

```math
e_s(T) = 6.112\ \text{hPa}\cdot \exp\frac{17.62\,T}{243.12 + T} \qquad\qquad RH_{hall} = RH_{rail}\cdot\frac{e_s(T_{rail})}{e_s(T_{hall})}
```

The towel is **wet** when

- the reading is above the hall's humidity by more than `margin`; or
- it is not below the hall's, and the converted reading is above the hall's by more than `margin_warm`; or
- the hall's humidity is unknown, and the reading is above `fallback`.

The rail goes **on** when the towel is wet, the rail is at `low` or colder, and it has rested. It goes **off** at `high`, at 50 °C whatever `high` says, after two hours in one go, or when the sensor is missing or silent for an hour.

```python
>>> RailTuning()
RailTuning(safety=50.0, stale=3600.0, max_on=7200.0, rest=1800.0)

```

| Constant | Value | Why |
|---|---|---|
| safety | 50 °C | a limit no setting can raise |
| stale | 3600 s | a sensor that may have fallen off or run flat is not trusted |
| max_on | 7200 s | the longest run, in case the sensor does not lie on the rail |
| rest | 1800 s | lets the sensor show the damp of the towel again |

The rail is at 29 °C and shows 50 %, the hall is at 23 °C and 45 %. The plain difference is only 5 %. Converted, the towel's air would show about 71 % in the hall:

```python
>>> from home_climate.climate.rail import _saturation
>>> round(_saturation(29)), round(_saturation(23)), round(50 * _saturation(29) / _saturation(23))
(40, 28, 71)
>>> towel = RailSettings(low=30, high=40, margin=10, margin_warm=10, fallback=65)
>>> def rail(humidity, rested):
...     rules = Settings(clock(23), clock(7), clock(7), clock(7), 0, 0, rail=towel)
...     state = Rail(Reading(29.0, 60), Reading(humidity, 60), hall_temperature=23.0, hall_humidity=45.0, on=False,
...                  changed_ago=rested)
...     return decide(Snapshot(datetime.datetime(2026, 1, 16, 9), None, rules, {}, rail=state), Memory()).rail
>>> rail(50.0, rested=3600)
RailReport(wet=True, wanted=True, skipped=None)
>>> rail(50.0, rested=600).wanted, rail(44.0, rested=3600).wet
(False, False)

```

Limits: the safety limit works through Home Assistant, a radio sensor and a plug. Each of them can fail. It does not replace the thermostat and the fuse in the rail itself.

## 15. The journal of episodes

**in use**: it only records

An *episode* is one attempt to bring something to its target: a room, a floor. It opens when the value is at least 0.5 °C short of the target, which is more than the thermostat's own hysteresis, and ends as

- `reached`: the value is at the target;
- `abandoned`: the device was switched off, or the target moved away;
- `timeout`: twelve hours have passed.

A gap in the data neither opens nor ends one. The episode keeps when and where it began, how it ended, how long it took, and the conditions at its start and on average: outdoor air, clouds, sun, and what you add under `journal`.

```python
>>> def look(opened, minute, room):
...     sample = Sample(now=datetime.datetime(2026, 1, 16, 5, minute), conditions={"outdoor": -4.0}, actions={},
...                     subjects={"bedroom": Subject(value=room, target=22.0, on=True, heating=True)})
...     return observe(opened, sample)
>>> opened, finished = look({}, 0, 20.5)
>>> list(opened), finished
(['bedroom'], ())
>>> opened, finished = look(opened, 55, 22.0)
>>> [(episode.outcome, episode.reached_after / 60, episode.conditions_mean) for episode in finished]
[('reached', 55.0, {'outdoor': -4.0})]

```

The action `home_climate.episodes` returns them. They are for you, to see how fast each room warms under which conditions. The learning of [section 17](#17-the-model-that-learns-by-itself) does not use them: it keeps its own record of every five minutes.

## 16. When something is missing

**in use**

- **Missing is never zero.** `unavailable`, `unknown` and a text where a number should be are all "not known". A rule that lacks a value starts nothing for that room or device, and the status says which value it lacks. What heats by the clock or up to a limit is ended when that clock or limit is missing: a floor this rule has started, and the rail.
- **The devices are the truth.** See [section 1](#1-how-a-decision-is-made).
- **One failure stays one failure.** A device that does not answer costs its own command, not those of the others. If the journal or the forecast fails, the rules go on without it.
- **No internet, no forecast.** The last forecast counts for six hours, then there is no computed start. The rest works without internet, as long as your devices do.
- **Shadow.** A rule whose switch is off computes everything and commands nothing. Its commands are in the status with `executed: false`.

The bedroom without its air sensor, and without its unit:

```python
>>> def without(**missing):
...     whole = dict(heat_day=22, heat_night=19, cool=25, preheat=True, air=Reading(21.0, age=60), panel=22.6,
...                  unit=Unit(setpoint=20, low=16, high=30))
...     noon = datetime.datetime(2026, 1, 16, 12)
...     return decide(Snapshot(noon, Mode.HEATING, settings, {"bedroom": Room(**whole | missing)}), Memory())
>>> without(air=None).commands  # the plain target: the unit regulates by itself
(SetRoomSetpoint(rule='rooms', room='bedroom', degrees=22),)
>>> silent = without(unit=None)
>>> silent.commands, silent.report["bedroom"].skipped
((), 'unit unreachable')

```

## 17. The model that learns by itself

**simulated only**

The model of [section 5](#5-the-thermal-model-of-a-room) is one lump: warm the room, and all of it is warm. That fits a quick unit. With a radiator or a warm floor it starts hours too early, because the walls and the unit itself have to be warmed too, and later give that heat back. This section is about a finer model, and about how its numbers are found without you.

### The room

Two temperatures, the air $T$ and the walls $T_m$, and the heat $e$ that really leaves the unit, from 0 to 1. With $u$ what the unit is asked for:

```math
\frac{de}{dt} = \frac{u - e}{\text{lag}} \qquad\qquad q = \text{heat}\cdot e\cdot\frac{T_{water} - T}{20}
```

```math
\frac{dT}{dt} = \text{exchange}\,(T_m - T) + \text{loss}\,(T_{out} - T) + 0.8\,q + \text{sun}\cdot G + \text{base} + d
```

```math
\frac{dT_m}{dt} = \text{ratio}\,\bigl(\text{exchange}\,(T - T_m) + 0.2\,q + \text{sun}\cdot G\bigr)
```

| Symbol | Unit | Meaning |
|---|---|---|
| exchange | 1/h | how fast air and walls come together |
| ratio | – | the heat the air stores as a share of what the walls store |
| lag | h | the delay of the unit |
| heat | °C/h | the unit at full heat; with a water sensor: at water 20 °C warmer than the air. Without one the last factor of $q$ is 1 |
| loss, sun, base | as in [section 5](#5-the-thermal-model-of-a-room) | |
| $d$ | °C/h | what nobody told the model: guests, cooking, a door. It fades within about an hour |

It is computed in steps of five minutes. A radiator that heats for two hours and is then switched off:

```python
>>> from home_climate import inertia
>>> radiator = inertia.RoomModel(exchange=0.9, loss=0.10, ratio=0.12, sun=0.0015, heat=4.5, lag=0.8, base=0.0)
>>> state = inertia.State(air=20.0, mass=20.0, emitter=0.0, unexplained=0.0)
>>> for step in range(1, 49):
...     state = inertia.advance(radiator, state, inertia.Moment(
...         room=None, heating=1.0 if step <= 24 else 0.0, outdoor=0.0, sun=0.0, water=None))
...     if step % 12 == 0:
...         print(f"{step // 12} h: air {state.air:.1f}, walls {state.mass:.1f}, unit gives {state.emitter:.0%}")
1 h: air 19.9, walls 20.0, unit gives 71%
2 h: air 20.7, walls 20.1, unit gives 92%
3 h: air 20.1, walls 20.2, unit gives 26%
4 h: air 19.2, walls 20.2, unit gives 8%

```

After an hour of heating the air is no warmer than before. A model without the delay expects the warmth at once.

### Where the walls are

Nobody measures them. A Kalman filter follows the air: at each reading it corrects the air, the walls and $d$ by fixed shares of the difference between what it expected and what it read. It looks at the last two days. If the air sensor is silent it goes on without correcting. If the weather, the unit or the water are not known for more than an hour, it starts anew.

### How the numbers are found

- **By predicting hours ahead.** From every sixth hour of the history the model runs freely for eight hours, with the heating and the weather that were recorded, and is compared with the recorded air every hour. A fit that looks only one step ahead seems good and is wrong for hours.
- **With bounds.** One miss counts only up to 1.6 °C: a party may not outweigh the other days. Each number is held inside a range of possible rooms, and weakly drawn to usual values, for what the history does not tell.
- **From three beginnings** in the first lesson, a quick, a middle and a slow unit; the best result counts. Later lessons begin with the model in use.

The numbers are not physical constants of your room. Several sets predict equally well. Compare predictions, not numbers.

### The exam

After six days with data, and then every two days:

1. a new model is learned without the newest two days;
2. it and the one in use predict these two days, six hours ahead;
3. only if the new one is better it is taken, and learned again with all days.

It is **usable** when its mean error in the exam is at most 0.5 °C and not above that of the numbers you gave, if you gave any. If your numbers could not be examined, it is not usable. A lesson counts for a week, and only for the devices it was learned with: name another unit or air sensor and the room begins anew, another water sensor or other facades and it needs a new lesson, after a new water sensor with days that have its water. If it is not usable, the integration goes on as if there were none.

| Name | Value | Why |
|---|---|---|
| history | 16 days | two weeks and the exam: older days belong to another season |
| least history | 3 usable days, 6 h with heating, 6 h without | less cannot tell the unit from the walls |
| usable error | 0.5 °C, 6 h ahead | above it the start can be an hour off |
| open window | a fall of 0.5 °C within 15 minutes | until an hour after the lowest reading, three hours at most; not learned from. The fall in the half hour after a unit has stopped is not one |

Outside the heating season nothing is learned: a unit that cools is not one that rests.

### The start of a preheat

As in [section 8](#8-the-latest-start-of-a-preheat): the latest quarter of an hour that is early enough, with the forecast. The water is taken as it was in the last six hours of heating, because that of a unit at rest cools down and says nothing of the preheat. The same room, 22 °C at 23:00, −3 °C outside, night setpoint 19, 22 °C wanted at 07:00, with three units that differ only in their delay:

```python
>>> eleven = datetime.datetime(2027, 1, 15, 23, tzinfo=UTC)
>>> frost = [inertia.Moment(room=None, heating=None, outdoor=-3.0, sun=0.0, water=None)] * 96
>>> warm = inertia.State(air=22.0, mass=21.5, emitter=0.0, unexplained=0.0)
>>> for name, lag in (("fan coil", 0.1), ("radiator", 0.8), ("floor", 2.0)):
...     made = inertia.plan(dataclasses.replace(radiator, lag=lag), warm, eleven, eleven + 8 * HOUR, 22.0,
...                         frost, [19.0] * 96)
...     print(f"{name}: {made.start:%H:%M}")
fan coil: 03:45
radiator: 03:00
floor: 01:15

```

The plan is made anew every five minutes. The first one that says "now" begins the preheat; if a later one finds at least half an hour to spare, the preheat is put off again. Without that, one noisy plan is enough to start a slow room hours too early.

### What it brought in simulations

36 invented rooms with walls, people, clouds and wrong forecasts; two weeks to learn, then the mornings on which the room could be ready at all. The simulated rooms are more complicated than the model, but they are still not a home. Their simulator is not part of this repository:

| Ready within 30 minutes of 07:00 | One lump, fitted to the same weeks | This model |
|---|---|---|
| fan coil | 97 % | 81 % |
| radiator | 0 %, about 2½ hours early | 77 % |
| warm floor | 1 %, about 2½ hours early | 84 % |

**With a quick unit the simple model is as good or better.** That is why the exam compares the two.

Limits: heating only. The water of the hours ahead is not forecast. One unit for each room. A room that is weak for its losses can still be late: in the simulation 22 % of the mornings with a radiator were more than half an hour late. And **nobody has lived with it yet**.

## 18. What is not done, and why

- **No PID controller.** A PID needs an output it can turn up and down smoothly. All we have is a setpoint in whole degrees for a unit that already contains a controller of its own. A second one on top would fight it.
- **No forecast for cooling.** The model has no number for how strongly a unit cools, and in summer the sun matters most, which is the least certain part of the model. The precool window is fixed.
- **No learned number without an exam, and no control by one without your word.** A fit over a bad week gives bad numbers without a warning. So learned numbers have to predict two days they have not seen, and until you write `learning: control` they are only shown.
- **No share of each device.** The method describes [how to tell devices apart](docs/method.md#6-every-device-by-itself). The integration knows one unit for each room; two that always run together are learned as one.
- **No holding of a temperature by looking ahead.** We tried it with the learned model on simulated rooms. A radiator was within ±0.3 °C more often and within ±0.5 °C less often, a floor and a fan coil were within ±0.3 °C less often. The simple thermostat stays.
- **No use of an irradiance sensor.** It would be better than the cloud formula for the present. For a plan it does not help: tomorrow has no sensor.
- **An outdoor sensor replaces only the present value.** The hours ahead always come from the weather forecast.
- **No prices, no optimum.** You say when electricity is cheap. Nothing here computes what a night costs, and we have not measured whether any of this saves money.
- **No power, no mode, no fan speed of room units.** Only setpoints. What the integration never does cannot go wrong.
- **No frost protection.** Do not rely on Home Assistant for that.
