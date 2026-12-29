#!/usr/bin/env python3
"""One winter night in an invented room, twice: preheated from a fixed hour, and from the start the forecast gives.

  demo.py                      print a mild and a cold night
  demo.py --svg night.svg      and draw them

A simulation and not a measurement: the room follows the same model the start is computed with, and the weather comes
exactly as forecast, so the computed start is right by construction. In a real room both are wrong by some amount.
Needs Python 3.12 or newer and nothing else.
"""
import argparse
import dataclasses
import datetime
import html
import importlib
import math
import pathlib
import sys
import types

INTEGRATION = "home_climate"
INTEGRATION_DIR = pathlib.Path(__file__).resolve().parent.parent / "custom_components" / INTEGRATION

if INTEGRATION not in sys.modules:  # an empty package: the integration's own __init__ needs Home Assistant
    _package = types.ModuleType(INTEGRATION)
    _package.__path__ = [str(INTEGRATION_DIR)]
    sys.modules[INTEGRATION] = _package

_forecast = importlib.import_module(f"{INTEGRATION}.forecast")
_thermal = importlib.import_module(f"{INTEGRATION}.thermal")

# The invented house. The sun is not up between the two hours, so where it stands and its windows change nothing.
MODEL = _thermal.Model(loss=0.02, heat=1.7, sun=0.002, base=0.05, error=math.nan)
PLACE = _forecast.Place(latitude=50.0, longitude=10.0)
FACADES = (_forecast.Facade(azimuth=180.0, share=1.0),)
DAY_SETPOINT, NIGHT_SETPOINT = 22.0, 19.0  # °C
ZONE = datetime.timezone(datetime.timedelta(hours=1))
NIGHT_START = datetime.datetime(2026, 1, 15, 23, tzinfo=ZONE)
DAY_START = datetime.datetime(2026, 1, 16, 7, tzinfo=ZONE)
FIXED_START = datetime.datetime(2026, 1, 16, 5, tzinfo=ZONE)
CLOUD = 80.0  # % of the sky; matters by day only

STEP, STEP_HOURS, HOUR = _forecast.STEP, _forecast.STEP_HOURS, _forecast.HOUR
STEPS = (DAY_START - NIGHT_START) // STEP
FIXED, COMPUTED = "fixed hour", "by forecast"


@dataclasses.dataclass(frozen=True)
class Night:
    """The weather of a night: °C at its start and what each hour takes."""

    name: str
    outdoor: float
    cooling: float


NIGHTS = (Night("mild night", outdoor=9.0, cooling=0.25), Night("cold night", outdoor=-6.0, cooling=0.75))


@dataclasses.dataclass(frozen=True)
class Run:
    """How one way of preheating went through one night."""

    start: datetime.datetime | None  # None when no preheat was needed
    rooms: list[float]  # °C at each step's start and at day start
    hours_heated: float  # full hours of heat, also what held the night setpoint


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--svg", type=pathlib.Path, help="draw the nights into this file")
    args = parser.parse_args(argv)
    results = [(night, {FIXED: simulate(night, FIXED_START), COMPUTED: simulate(night, computed_start(night))})
               for night in NIGHTS]
    print(table(results))
    if args.svg is not None:
        args.svg.write_text(chart(results), encoding="utf-8")


def weather(night):
    return [_forecast.Hour(NIGHT_START + hour * HOUR, night.outdoor - hour * night.cooling, CLOUD)
            for hour in range((DAY_START - NIGHT_START) // HOUR)]


def computed_start(night):
    """The start the integration would compute at the beginning of the night."""
    return _forecast.plan(MODEL, DAY_SETPOINT, NIGHT_START, DAY_START, DAY_SETPOINT, weather(night), PLACE, FACADES,
                          hold=NIGHT_SETPOINT).start


def simulate(night, start):
    """The night with the day setpoint from `start` on. The thermostat gives each step the heat it needs to be at the
    setpoint, at most all the unit has."""
    hours = weather(night)
    rooms, heated = [DAY_SETPOINT], 0.0
    for step in range(STEPS):
        at = NIGHT_START + step * STEP
        setpoint = DAY_SETPOINT if start is not None and at >= start else NIGHT_SETPOINT
        [idle] = _forecast.trajectory(MODEL, rooms[-1], at, 1, hours, [0.0], PLACE, FACADES)
        share = min(1.0, max(0.0, (setpoint - idle) / (MODEL.heat * STEP_HOURS)))
        rooms += _forecast.trajectory(MODEL, rooms[-1], at, 1, hours, [share], PLACE, FACADES)
        heated += share * STEP_HOURS
    return Run(start, rooms, heated)


def table(results):
    lines = [f"Invented room, day setpoint {DAY_SETPOINT:g} °C at {DAY_START:%H:%M}, night setpoint "
             f"{NIGHT_SETPOINT:g} °C. A simulation, not a measurement.", "",
             f"{'night':<12}{'outdoor':<16}{'preheat':<13}{'start':<7}{'at ' + format(DAY_START, '%H:%M'):<10}"
             f"{'hours heated':>12}"]
    for night, runs in results:
        hours = weather(night)
        outdoor = f"{hours[0].outdoor:.0f} to {hours[-1].outdoor:.0f} °C"
        for way, run in runs.items():
            start = "none" if run.start is None else f"{run.start:%H:%M}"
            lines.append(f"{night.name:<12}{outdoor:<16}{way:<13}{start:<7}{f'{run.rooms[-1]:.1f} °C':<10}"
                         f"{run.hours_heated:>12.1f}")
    return "\n".join(lines)


# The chart: a column for each night, the room above and the outdoor air below on a scale of its own.
WIDTH, HEIGHT = 860, 430
LEFT, GAP, RIGHT = 48, 70, 26  # beside the columns: the numbers of the axes, and half of the last hour
ROOM_TOP, ROOM_BOTTOM, OUTDOOR_TOP, OUTDOOR_BOTTOM = 96, 286, 326, 386
ROOM_RANGE, ROOM_TICKS = (18.5, 22.5), (19, 20, 21, 22)
OUTDOOR_RANGE, OUTDOOR_TICKS = (-15.0, 12.0), (-10, 0, 10)
HOUR_TICK = 2  # hours between two numbers of the time axis
STYLE = """
  .page { fill: #ffffff } .ink { fill: #1f2328 } .muted { fill: #59636e }
  text { font: 13px -apple-system, "Segoe UI", Helvetica, Arial, sans-serif }
  .title { font-size: 15px; font-weight: 600 }
  .grid { stroke: #d1d9e0; stroke-width: 1 }
  .line { fill: none; stroke-width: 2.5; stroke-linejoin: round; stroke-linecap: round }
  .fixed { stroke: #bc4c00 } .computed { stroke: #0969da } .outdoor { stroke: #59636e }
  .setpoint { fill: none; stroke: #59636e; stroke-width: 1.5; stroke-dasharray: 2 4 }
  .fixed-dot { fill: #bc4c00 } .computed-dot { fill: #0969da }
  @media (prefers-color-scheme: dark) {
    .page { fill: #0d1117 } .ink { fill: #f0f6fc } .muted { fill: #9198a1 }
    .grid { stroke: #3d444d }
    .fixed { stroke: #f0883e } .computed { stroke: #4493f8 } .outdoor, .setpoint { stroke: #9198a1 }
    .fixed-dot { fill: #f0883e } .computed-dot { fill: #4493f8 }
  }
"""
CLASSES = {FIXED: "fixed", COMPUTED: "computed"}


def chart(results):
    """The nights as an SVG that follows the light or dark mode of the reader."""
    width = (WIDTH - LEFT - GAP - RIGHT) / 2
    about = ("A simulation. Room temperature from 23:00 to 07:00 with the preheat at a fixed hour and with the start "
             "computed from the forecast, on a mild and on a cold night, and the outdoor temperature below.")
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
             'aria-labelledby="title about">',
             '<title id="title">Preheat at a fixed hour and by forecast</title>',
             f'<desc id="about">{about}</desc>', f"<style>{STYLE}</style>",
             f'<rect class="page" width="{WIDTH}" height="{HEIGHT}"/>', *_legend()]
    for column, (night, runs) in enumerate(results):
        parts += _column(night, runs, LEFT + column * (width + GAP), width)
    return "\n".join([*parts, "</svg>"]) + "\n"


def _legend():
    parts, x = [], LEFT
    for style, label, width in (("line fixed", f"preheat from {FIXED_START:%H:%M}", 186),
                                ("line computed", "start computed from the forecast", 268),
                                ("setpoint", "setpoint with the computed start", 0)):
        parts += [f'<line class="{style}" x1="{x}" y1="24" x2="{x + 26}" y2="24"/>', _text(x + 34, 28, label)]
        x += width
    return parts


def _column(night, runs, left, width):
    """One night: titles, grid and lines."""
    def x(moment):
        return left + width * ((moment - NIGHT_START) / (DAY_START - NIGHT_START))

    def y(degrees, scale, top, bottom):
        low, high = scale
        return bottom - (bottom - top) * (degrees - low) / (high - low)

    def room(degrees):
        return y(degrees, ROOM_RANGE, ROOM_TOP, ROOM_BOTTOM)

    def outdoor(degrees):
        return y(degrees, OUTDOOR_RANGE, OUTDOOR_TOP, OUTDOOR_BOTTOM)

    times = [NIGHT_START + step * STEP for step in range(STEPS + 1)]
    parts = [_text(left, 62, night.name.capitalize(), "ink title"), _text(left, 82, "Room, °C", "muted"),
             _text(left, OUTDOOR_TOP - 10, "Outdoor, °C", "muted")]
    for ticks, place in ((ROOM_TICKS, room), (OUTDOOR_TICKS, outdoor)):
        for tick in ticks:
            parts += [f'<line class="grid" x1="{left:.1f}" y1="{place(tick):.1f}" x2="{left + width:.1f}" '
                      f'y2="{place(tick):.1f}"/>',
                      _text(left - 8, place(tick) + 4, f"{tick}".replace("-", "−"), "muted", "end")]
    for hour in range(0, (DAY_START - NIGHT_START) // HOUR + 1, HOUR_TICK):
        moment = NIGHT_START + hour * HOUR
        parts.append(_text(x(moment), OUTDOOR_BOTTOM + 20, f"{moment:%H:%M}", "muted", "middle"))
    start = runs[COMPUTED].start or DAY_START
    parts.append(_line("setpoint", [(x(NIGHT_START), room(NIGHT_SETPOINT)), (x(start), room(NIGHT_SETPOINT)),
                                    (x(start), room(DAY_SETPOINT)), (x(DAY_START), room(DAY_SETPOINT))]))
    for way, run in runs.items():
        parts.append(_line(f"line {CLASSES[way]}", [(x(at), room(value)) for at, value in zip(times, run.rooms)]))
    for way, run in runs.items():
        parts.append(f'<circle class="{CLASSES[way]}-dot" cx="{x(DAY_START):.1f}" cy="{room(run.rooms[-1]):.1f}" '
                     'r="4"/>')
    air = [(at, hour.outdoor) for hour in weather(night) for at in (hour.at, hour.at + HOUR)]
    return [*parts, _line("line outdoor", [(x(at), outdoor(value)) for at, value in air])]


def _line(style, points):
    return f'<polyline class="{style}" points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in points)}"/>'


def _text(x, y, text, style="ink", anchor="start"):
    return f'<text class="{style}" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">{html.escape(text)}</text>'


if __name__ == "__main__":
    main()
