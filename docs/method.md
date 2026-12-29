# A method for keeping a room at its temperature

This page is about the method, not about buttons. It works with any heating, any sensors and any controller that can set a temperature; Home Climate is one implementation of it. Where the integration does something, the page says so. Where it does not yet, it says that too.

**Everything here has to be trained on the data of your own home.** Numbers from another home, also those in the examples, do not fit yours. The more good sources you connect (air, outdoors, sun, water, valves, fans, ventilation), the closer the predictions can get, and with them the control. Take it as a starting point for your own system.

- To install and use the integration: [the step-by-step guide](getting-started.md).
- The formulas, with examples you can run: [ALGORITHMS.md](../ALGORITHMS.md).

1. [The idea](#1-the-idea)
2. [Everything that moves the temperature](#2-everything-that-moves-the-temperature)
3. [Measure the right thing](#3-measure-the-right-thing)
4. [Describe the room](#4-describe-the-room)
5. [Turn it into four numbers](#5-turn-it-into-four-numbers)
6. [Every device by itself](#6-every-device-by-itself)
7. [Control in four layers](#7-control-in-four-layers)
8. [Check it, and correct the numbers](#8-check-it-and-correct-the-numbers)
9. [How close can it get](#9-how-close-can-it-get)
10. [A sheet for your room](#10-a-sheet-for-your-room)

## 1. The idea

A common thermostat looks at one number, the temperature now, and reacts when it is already wrong. A room answers late: walls store heat for hours, a radiator goes on giving heat after it was shut, the sun comes around the corner at ten.

So the method is to **know what will act on the room and to act before it does**:

1. write down everything that brings heat into the room and takes it out;
2. measure how strongly each of them acts in *this* room;
3. compute where the temperature is going with the weather that is forecast;
4. let the right device act, as late as possible, but not later;
5. compare the computation with what really happened, and correct it.

## 2. Everything that moves the temperature

| What | How it acts | Where you get it | In Home Climate |
|---|---|---|---|
| **Outdoor temperature** | the room loses heat in proportion to the difference | weather forecast; a sensor outside for the present | forecast, a sensor can replace the present value |
| **Heat loss of the room** | how fast that happens: windows, outer walls, roof, ventilation | from a night without heating | `loss` |
| **Position of the flat** | which walls see the sun, and when | a map or a compass | `facades`, azimuth and share of the glass |
| **Position of the sun** | how high and from where, at every minute of the year | computed from date, time and coordinates | computed |
| **Clouds** | how much of the sun arrives | weather forecast | forecast |
| **Glass, blinds, balconies** | how much of that gets inside | seen in the history of sunny days | together in `sun`; blinds and shade are not known to it |
| **Heating or cooling unit** | how fast it changes the room, [each device by itself](#6-every-device-by-itself) | from an hour of heating | one `heat` for the room; nothing yet for cooling |
| **Delay of the unit** | an air unit answers in minutes, a radiator in half an hour, a floor in hours | seen in the history | learned, in the second model |
| **People, computers, cooking, neighbours** | a small steady gain, with peaks | what is left over | the steady part in `base` |
| **Walls and furniture** | store heat and give it back for hours | seen in the history | learned, in the second model; the first has one number for air and walls |
| **Wind, open windows, doors** | sudden losses | a window sensor | not in the model; learning leaves out hours in which the air falls suddenly; an automation can switch the unit off |
| **Price of electricity** | when heat should be stored | your contract | windows on the clock and boosts you choose |
| **Humidity** | limits how cold water and surfaces may get in summer | a humidity sensor | only for the towel rail |

If your room does something you cannot explain, go through this table from the top. The answer is usually in the first six lines.

## 3. Measure the right thing

A controller is never better than its sensor.

- **Measure the air where people are**: at the height of a bed or a chair, away from the sun, the unit, the window and the outer wall. The thermometer in the unit or in a wall panel measures the unit or the wall. It may be a degree or two off and hours late.
- **Two sensors, two jobs.** The air sensor decides what the room needs. The unit's own thermometer only tells how to make the unit obey: its setpoint is moved above or below its own reading.
- **Know how often it reports.** Many battery sensors speak only when something changes. Silence for an hour may be normal; silence for a day is a flat battery. Decide from which age on you no longer believe it, and what happens then.
- **A missing value is not zero.** Whoever reads an unreachable outdoor sensor as 0 °C heats in July.

## 4. Describe the room

Four things, once, on paper.

**Which way the windows look.** Stand inside and look straight out: north is 0°, east 90°, south 180°, west 270°. A satellite map is more reliable than a phone near steel.

**How the glass is shared.** A corner room with 3 m² to the south-east and 1 m² to the south-west has the shares 0.75 and 0.25.

**What this means over the day.** In the northern half of the world:

| Windows to | When the sun heats | What to expect |
|---|---|---|
| east | the first hours of the morning | a preheat that ends just when the sun arrives is too much on a clear day |
| south | the middle of the day, strongest in winter, spring and autumn, when the sun is low | the room can overheat while it freezes outside |
| west | late afternoon and evening | warm evenings; in summer the hardest rooms to keep cool |
| north | almost never directly | the steadiest rooms, they follow the outdoor air |

**What stores heat.** Concrete and stone: slow to warm, slow to cool. Drywall and carpets: quick both ways. It decides how early a preheat has to start and how long stored heat lasts.

## 5. Turn it into four numbers

The simplest model that is still useful says how fast the temperature changes, in °C per hour:

```math
\frac{dT}{dt} = \text{loss}\,(T_{out} - T) + \text{heat}\cdot u + \text{sun}\cdot G + \text{base}
```

with $u$ the share of the time the unit runs and $G$ the sun on the facades in W/m². Each number can be seen by itself, if you look at the right hours:

| Number | Look at | Compute |
|---|---|---|
| `loss` | a night without heating | °C lost per hour, divided by the mean difference to the outdoor air |
| `heat` | hours of heating without a pause, before sunrise | °C gained per hour, plus what was lost meanwhile |
| `sun` | clear days against overcast ones, the unit off | °C per hour gained, divided by the W/m² on the facade |
| `base` | what is left when the other three are right | usually close to zero |

The guide does the [first two with a worked example](getting-started.md#8-start-the-preheat-by-the-forecast). With a week or more of history, [a least-squares fit](../ALGORITHMS.md#6-fitting-the-model-to-history) finds all four together. Do both: if the results are far apart, something is wrong with the week or with the sensor.

`1 / loss` is worth knowing by itself. It is the time constant, the hours in which a room without heat would lose 63 % of its difference to the outdoor air. A room with 40 hours hardly notices a cold night. One with 15 hours needs the forecast.

### Inertia: where the heat waits

The equation above treats the room as one lump. A real room has two stores and a delay, and most surprises come from them:

- **the air** and light things: little heat, minutes;
- **the mass**, walls, floor slab, heavy furniture: most of the heat, hours to days;
- **the unit itself**: a radiator or a floor is still warm when it is already off.

That is why air that was warmed quickly falls back quickly when the unit stops: the walls are still cold and drink the heat. And why a room that was warm for days hardly notices an hour without heating.

A model that knows this has two temperatures, the air $T$ and the mass $T_m$, and the heat $e$ that really leaves the unit:

```math
\begin{aligned}
\frac{dT}{dt} &= \text{exchange}\,(T_m - T) + \text{loss}\,(T_{out} - T) + \text{heat}\cdot e + \text{sun}\cdot G + \text{base} + d \\
\frac{dT_m}{dt} &= \text{ratio}\cdot\text{exchange}\,(T - T_m) + \dots \\
\frac{de}{dt} &= \frac{u - e}{\text{lag}}
\end{aligned}
```

`ratio` is the heat capacity of the air side divided by that of the mass, `lag` the delay of the unit. The dots are the parts of the sun, the heating and the loss that act on the mass directly. $d$ is what nobody told the model: guests, an open door, a wrong forecast.

You can see the new numbers in the history: `lag` is roughly the time from switching on until the air clearly rises; the steep fall in the first hour after heating is the exchange with the mass; the slow fall after it is the loss of the whole room.

The mass has no sensor. Its temperature is estimated from how the air behaves, step by step, usually with a Kalman filter. This way of modelling buildings is called *grey-box*; a known description is Bacher and Madsen, [*Identifying suitable models for the heat dynamics of buildings*](https://orbit.dtu.dk/en/publications/identifying-suitable-models-for-the-heat-dynamics-of-buildings/), Energy and Buildings 43 (2011).

Two things we learned in simulations, before writing any of it into the integration:

- **What is unexplained must fade.** If $d$ is kept constant for the hours ahead, the finer model predicts six hours worse than the simple one. If it fades within about an hour, it predicts clearly better.
- **Do not guess these numbers.** With guessed values the finer model was worse than the simple one. It needs a fit to your history.

**Home Climate has both since version 0.2**: one lump with the numbers you give, and [a model with walls and a slow unit](../ALGORITHMS.md#17-the-model-that-learns-by-itself) that learns its own. The second has been tried in simulations only. There it was much better for radiators and floors, and no better for fan coils.

**The numbers belong to a season.** Warmer water in the radiators raises `heat`; leaves on the trees lower `sun`. Repeat the measurement when the season changes.

## 6. Every device by itself

One number `heat` is enough for a room with one unit. Many rooms have more: a fan coil, a radiator with a valve, a warm floor, ventilation, a window. If each has its own numbers, you can say **what each of them adds to the temperature right now**, how fast it answers, and which one to use.

> This section describes the method. It has been tried on simulated rooms only. **Home Climate knows one unit for each room**; it learns by itself since version 0.2, but it does not tell several devices apart yet.

### What each device does

The strength of a device is rarely constant. Most of the change is known and need not be learned: how far the valve is open, how fast the fan turns, how warm the water is. Put what is known into the formula, and learn only the one number in front of it, the *effectiveness* $k$:

| Device | Heat it gives, in °C per hour | Record |
|---|---|---|
| fan coil | $k\cdot \text{speed}\cdot (T_{water} - T)$ | fan speed, water temperature |
| radiator with a valve | $k\cdot \text{opening}\cdot (T_{water} - T)$, delayed by `lag` | opening of the valve, water temperature |
| warm floor | the same with a longer `lag`, most of it into the mass | valve or relay, water temperature |
| electric heater | $k\cdot \text{power}$ | the power, from a metering plug |
| air conditioner | $k\cdot \text{running}$, a second $k$ for cooling | mode, power if there is a meter |
| ventilation | $k\cdot \text{flow}\cdot (T_{supply} - T)$ | the stage, temperature of the supply air, or outdoors if unknown |
| open window | $k\cdot (T_{out} - T)$ while open | a contact on the window |

The same formulas cool when the water or the air is colder than the room. `speed`, `opening` and `flow` are shares from 0 to 1. Half open is seldom half the heat: if the maker gives a curve, use it.

The room then follows from the sum, with the loss, the sun and the mass of the last section:

```math
\frac{dT}{dt} = \text{exchange}\,(T_m - T) + \text{loss}\,(T_{out} - T) + \text{sun}\cdot G + \sum_i k_i\, s_i\, \Delta T_i + \text{base} + d
```

with $s_i$ what device $i$ does, after its own delay, and $\Delta T_i$ its temperature difference.

### Learn them apart

All numbers are fitted together to the history of one air sensor. Whether that works is decided **not by the mathematics but by how the devices were used**:

- **Devices that always run together cannot be told apart.** If the radiator and the floor start at five every morning, the history only knows what they do as a pair. The fit may still predict such days, but the shares it gives to each device are invented.
- **A device that never changes cannot be seen.** Ventilation that always runs at the same stage looks exactly like a larger heat loss.
- **Devices with different rhythms separate well**, and a few test nights improve it further.

A test night, for a home where everything usually runs together:

1. Choose a night without guests, with doors and windows closed. There is no sun to confuse the result.
2. Let one device run for an hour, then leave everything off for an hour. Then the next device. A floor needs longer, for both.
3. Do it on three nights, in a different order, so that no device always gets the coldest hour.
4. Stay inside the limits you always have: the covering of the floor, the dew point when cooling, the frost protection. Stop if the room gets uncomfortable.

### Do not trust the first answer

- **Ask days the fit has not seen**, best of all days on which the devices were used *differently*. A model that only repeats its own habits passes every other check.
- **The error the fit states for itself is too small.** It assumes that the formulas are right, and they are only close. A large one is a clear warning; a small one is no proof.
- **Check a share directly**: leave one device off for an evening and compare the room with what the model says would have happened.
- **Leave out hours with missing values.** Do not fill them in.

### Let it learn by itself

The numbers change: leaves fall, a filter fills with dust, the water gets warmer. So the fit should not be done once but go on by itself, with the data the home collects anyway:

1. **Record** every five minutes: the air, what each device does, the water, the weather, the sun. Keep some weeks.
2. **Every few days, fit again** to the last two weeks or so. Older days are forgotten; that is how the numbers follow the season.
3. **Hold an exam.** Fit without the newest two days, then let the old and the new numbers predict them. Take the new ones only if they are better. A week with visitors and open windows then does no harm.
4. **Keep the numbers inside what is physically possible**, and keep the last good set to return to.
5. **Watch the error of the predictions.** If it jumps and stays high, something in the home has changed. Look at which number moves when the fit catches up: that is the device to look at.
6. **Learning changes the numbers, never the limits.** The highest temperature of a floor, the frost protection and the dew point are not for an algorithm to learn.

Home Climate does steps 1 to 4 and 6 for the one unit of a room, [with these numbers](../ALGORITHMS.md#the-exam). Watching the devices, step 5, is still yours.

In our simulations the predictions were useful after three days and improved slowly for about two weeks; after that there was little left to learn. "Better every day" is therefore true for the beginning. Later the gain is that the numbers stay right. When we made a fan coil 40 % weaker in the middle of the simulation, the error jumped, and within two weeks the fit had found the new strength, without being told what had happened.

### Use them

**What did each device contribute?** Compute the last hours twice, once as they were and once without the device. The difference is its share. Do the same with the sun or the ventilation, and you have a balance of the room: so much from the floor, so much from the sun, so much lost through the air.

The **weight** of a device is its share divided by the sum of the shares of all devices that heat (or cool) at that time. The weights add up to 1, whatever the weather does. Take the mean over a week, and you see which device really carries the room. A weight alone is no praise: a floor with 0.7 may just have been on for longer. Compare the effectiveness for that.

**Which device should do the work?**

| The room needs | Use | Because |
|---|---|---|
| the same heat for many hours | the slow device with the cheapest heat, usually the floor | its delay does not matter then |
| a correction now | the quick one, a fan coil or an air unit | a floor would answer when it is over |
| heat before a known hour | the slow one early, the quick one for the rest | each starts its own `lag` ahead |
| less heat, the sun is coming | the slow one off first, hours ahead | it goes on heating after it is off |

**What does it cost?** The effectiveness says how much a device warms the room, not how much energy it takes. For that you need a meter: °C gained for each kWh. A heat pump gives more heat for each kWh with cooler water.

**When a number changes, look at the device.** If the effectiveness of a fan coil falls over weeks while the water is as warm as before, its filter may be full; a radiator may have air in it.

## 7. Control in four layers

Each layer answers one question. Keep them apart: then each can be tested, switched off and understood by itself.

**Layer 1: what should the temperature be now?** Day, night, the season, a boost while electricity is cheap. Only the clock and your wishes, no physics.

**Layer 2: how is it held there?** By the air sensor, with three rules that prevent most trouble:

- a small gap between "too cold" and "warm enough", larger than the noise of the sensor;
- a shortest time between two changes, to spare the unit;
- a setpoint clearly on the right side of the unit's own reading, or the unit does as it likes.

**Layer 3: when must it begin?** Compute the room to the moment when it has to be ready, without heating. If that is too cold, try the start a quarter of an hour before that moment, then half an hour, and so on. The first start that works is the right one: late enough not to waste, early enough to be ready. [How it is done](../ALGORITHMS.md#8-the-latest-start-of-a-preheat).

**Layer 4: is heat better taken at another time?** Store it in the walls or in a floor while it is cheap, or leave room for the sun: a south room that will get four hours of sun should not be at its upper limit at nine in the morning.

Home Climate has layers 1 to 3 for heating, and the first half of layer 4 as windows and boosts you set yourself. **It does not yet hold a room back for the coming sun**, and layer 2 reacts to the air of now and not to a prediction. For cooling it has layers 1 and 2.

And two rules for all layers:

- **Ask the device, do not remember.** Compare what should be with what the device reports, every few minutes, and send only the difference. Lost commands then repair themselves.
- **Fail quietly.** Without a forecast, use the clock. Without the air sensor, let the unit regulate by itself. Without anything, do nothing.

## 8. Check it, and correct the numbers

A model that was never compared with reality is an opinion.

1. **Watch before you act.** Let the controller compute for a day without commanding, and read what it would have done.
2. **Predict the past.** Take a recorded day, start the model at each quarter of an hour, and compare 1, 3 and 6 hours later. [The integration does this all the time](../ALGORITHMS.md#11-checking-the-model-on-the-past) and shows the error.
3. **Read the sign of the error.**

   | The room was | mostly at night | mostly on sunny days | mostly while heating |
   |---|---|---|---|
   | colder than computed | `loss` is too small | `sun` is too large | `heat` is too large |
   | warmer than computed | `loss` is too large | `sun` is too small | `heat` is too small |

4. **Change one number, a little, and wait some days.** Weather and visitors make single days worthless.
5. **Compare with the simplest guess**, "the temperature stays as it is". A model that does not beat it is not worth its trouble.

## 9. How close can it get

±0.5 °C around the target is a sensible aim for the hours when the target does not change. ±0.3 °C is possible in a favourable room. **No method can promise either for all of the time**, and it helps to know why:

- **Only heating, and a sunny day.** When the sun brings more than the room loses, heating can only be off. The room gets warmer, by whole degrees behind large windows. What helps is outside the controller: blinds *outside* the glass, cooling, or fresh air.
- **A unit at its limit.** On the coldest days it may run without a pause and still not be enough.
- **A slow unit.** A heavy floor answers in hours. It cannot follow a cloud that passes. It is good for the steady part, together with something quick for the rest.
- **An event nobody announced.** Ten guests or an open window change the air within minutes.
- **The change from night to day.** While the room is on its way between two setpoints it is at neither. A room that must be within ±0.3 °C day and night needs one setpoint for both.
- **The sensor itself.** Common home sensors are off by some tenths of a degree. ±0.3 °C on the display is not ±0.3 °C in the room.

What you can do, in the order of what it usually brings: put the sensor in the right place; keep the sun out before it comes in; choose a smaller difference between night and day; get the four numbers right; only then tune the controller.

We have not measured over a season how closely Home Climate holds a room, so we give no figure for it. If you do, [tell us](https://github.com/ARFARAR/home-climate-ha/issues): the kind of unit, the direction of the windows, and the share of the time within ±0.5 °C.

## 10. A sheet for your room

Copy it, one for each room.

```text
Room                      ______________________
Wanted by day / night     ____ °C / ____ °C        ready at  ____:____

Air sensor                where: ________________   reports every ____ min
Unit                      kind: _________________   range ____ to ____ °C
  answers after           ____ min                  goes on after it stops: ____ min

Windows    direction 1    ____ °    ____ m²         share ____
           direction 2    ____ °    ____ m²         share ____
           shade          balcony / trees / house opposite, from ____ to ____ o'clock
           blinds         none / inside / outside

From one night            loss  ______ per hour     1 / loss = ____ hours
From one preheat          heat  ______ °C per hour
Other devices             kind: _________________   effectiveness ______   lag ____ min
                          kind: _________________   effectiveness ______   lag ____ min
From sunny days           sun   ______
Left over                 base  ______

Error after 1 / 3 / 6 h   ____ / ____ / ____ °C     date ____________
```
