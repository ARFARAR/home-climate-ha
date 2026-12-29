#!/usr/bin/env python3
"""Estimate how fast your rooms lose heat, how fast their units warm them and how much the sun adds, from the history
your Home Assistant already has. Read-only: it asks Home Assistant for history and changes nothing.

  climate_fit.py --url http://homeassistant.local:8123 --token-file token.txt --rooms rooms.json

The rooms file is JSON. Azimuths are those of a compass: 0 north, 90 east, 180 south, 270 west. A room the sun never
reaches has no "facades":

  {"rooms": {"bedroom": {"air": "sensor.bedroom_air", "unit": "climate.bedroom",
                         "facades": [{"azimuth": 180, "share": 1.0}]}}}

The first three quarters of the period fit the model, the last quarter checks its predictions of six hours. For each
room the output ends with a `model:` block for the profile, or with the reason why there is none.

The outdoor temperature and the sun come from Open-Meteo.com (weather data by Open-Meteo.com, CC BY 4.0). It is sent
the coordinates of your Home Assistant rounded to two decimals, about a kilometre, the azimuths and the number of
days, nothing else. Its free service is for non-commercial use: read its terms at https://open-meteo.com/en/terms.

Needs Python 3.12 or newer and nothing else.
"""
import argparse
import datetime
import importlib
import json
import math
import pathlib
import sys
import types
import urllib.error
import urllib.parse
import urllib.request

INTEGRATION = "home_climate"
INTEGRATION_DIR = pathlib.Path(__file__).resolve().parent.parent / "custom_components" / INTEGRATION

if INTEGRATION not in sys.modules:  # an empty package: the integration's own __init__ needs Home Assistant
    _package = types.ModuleType(INTEGRATION)
    _package.__path__ = [str(INTEGRATION_DIR)]
    sys.modules[INTEGRATION] = _package

_thermal = importlib.import_module(f"{INTEGRATION}.thermal")
Drive, NotEnoughData, Step = _thermal.Drive, _thermal.NotEnoughData, _thermal.Step
fit, on_grid, predict = _thermal.fit, _thermal.on_grid, _thermal.predict

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
USER_AGENT = "climate-fit"  # a generic client name: nothing about the user goes out with a request
TIMEOUT = 60.0  # seconds to wait for an answer: a week of history of several rooms is a few megabytes
COORDINATE_DIGITS = 2  # coordinates leave the home rounded to two decimals, about a kilometre (privacy)
UNAUTHORIZED = 401  # the HTTP status of a token that is not accepted
GAP_STATES = ("unavailable", "unknown")  # Home Assistant's states without a reading: gaps
HEATING_ACTION = "heating"  # hvac_action of a unit that delivers heat
HEAT_MODE = "heat"  # state of a unit set to heat, for a unit without hvac_action
HEATING, NOT_HEATING = 1.0, 0.0  # share of the time the unit delivers heat
NO_SUN = 0.0  # W/m² on a room without facades
VERTICAL = 90  # tilt of a window, degrees
SOUTH = 180  # compass azimuth of Open-Meteo's zero; its east is -90, its west 90
FULL_CIRCLE = 360
SHARES_TOLERANCE = 0.015  # shares such as 0.33 three times still make a whole
WEATHER_ZONE = "UTC"  # Open-Meteo's `hourly.time` carries no zone; asked in UTC it is UTC
FORECAST_DAYS = 1  # the shortest forecast: it holds today's hours up to now
RADIATION_LAG = 1.0  # hours: Open-Meteo's irradiance at T is the mean of the hour before T
ROOM_SHIFT = 0.5  # steps: the room at a step's start is the sensor's mean over the half-steps on both sides of it
FIT_SHARE = 0.75  # the first three quarters of the steps fit the model, the rest checks it
HORIZON_HOURS = 6.0  # length of a checked prediction, and the pause between two; most of a night
SUN_SCALE = 100.0  # sun is shown per 100 W/m²: per W/m² the number is too small to read
SECONDS_PER_HOUR = 3600
MINUTES_PER_HOUR = 60
HOURS_PER_DAY = 24
DEFAULT_DAYS = 9  # Home Assistant keeps ten days of history unless told otherwise, the oldest of them in part
DEFAULT_STEP_MINUTES = 15  # the step of the integration's own predictions
COLUMNS = (("steps", "steps", 0), ("loss", "loss 1/h", 4), ("time_constant_hours", "1/loss h", 1),
           ("heat", "heat °C/h", 3), ("sun_per_100", "sun °C/h/100W", 4), ("base", "base °C/h", 4),
           ("fit_error", "fit °C/step", 4), ("holdout_error", "check °C", 3), ("no_change_error", "no change °C", 3),
           ("horizons", "horizons", 0))
MODEL_DIGITS = (("loss", 5), ("heat", 3), ("sun", 6), ("base", 4))  # decimals that keep three digits of usual values
NAME_WIDTH = 16  # wide enough for most names; a longer one only shifts its line
COLUMN_WIDTH = 15  # wide enough for the longest column title


class Refused(Exception):
    """What the tool was given cannot be used; the text tells the user why."""


def main(argv=None, end=None):
    """Prints the report; `end` is the end of the period, now unless a test says otherwise."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", required=True, help="address of Home Assistant, as in the browser")
    parser.add_argument("--token-file", required=True, type=pathlib.Path,
                        help="a file with a long-lived access token and nothing else")
    parser.add_argument("--rooms", required=True, type=pathlib.Path, help="the rooms, a JSON file")
    parser.add_argument("--days", type=_positive, default=DEFAULT_DAYS,
                        help=f"history back from now, {DEFAULT_DAYS} unless given")
    parser.add_argument("--step-minutes", type=_positive, default=DEFAULT_STEP_MINUTES,
                        help=f"grid step, {DEFAULT_STEP_MINUTES} minutes unless given")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = parser.parse_args(argv)
    try:
        period, reports = _run(args, end or datetime.datetime.now(datetime.UTC))
    except (Refused, OSError) as error:  # a file that is not there, a host that does not answer
        sys.exit(f"climate_fit: {error}")
    if args.json:
        print(json.dumps({**period, "rooms": reports}, ensure_ascii=False, indent=2))
        return
    _print_table(period, reports)
    for report in reports:
        _print_model(report)


def _run(args, end):
    """The period and the report of every room."""
    rooms, token = _rooms(args.rooms), _token(args.token_file)
    hours = args.step_minutes / MINUTES_PER_HOUR
    count = args.days * HOURS_PER_DAY * MINUTES_PER_HOUR // args.step_minutes
    start = end - datetime.timedelta(days=args.days)
    config = _home(args.url, token, "/api/config")
    history = _history(args.url, token, [room[key] for room in rooms.values() for key in ("air", "unit")], start, end)
    azimuths = sorted({facade["azimuth"] for room in rooms.values() for facade in room.get("facades", [])})
    outdoor, sun = _weather(config, azimuths, args.days, start)
    outdoor_grid = on_grid(outdoor, 0.0, hours, count)
    sun_grids = {azimuth: on_grid(points, 0.0, hours, count) for azimuth, points in sun.items()}
    reports = []
    for name, room in rooms.items():
        room_grid = on_grid(_points(history[room["air"]], start, _reading), -ROOM_SHIFT * hours, hours, count)
        heating_grid = on_grid(_points(history[room["unit"]], start, _heating), 0.0, hours, count)
        facades = room.get("facades", [])
        steps = [Step(*values) for values in
                 zip(room_grid, outdoor_grid, heating_grid, _room_sun(facades, sun_grids, count))]
        reports.append(_report(name, steps, hours, start, bool(facades)))
    period = {"start": _local(start), "end": _local(end), "step_minutes": args.step_minutes}
    return period, reports


def _positive(text):
    number = int(text)
    if number <= 0:
        raise argparse.ArgumentTypeError(f"{text} is not above zero")
    return number


def _rooms(path):
    """The rooms of the file; what the tool does not understand is refused with its place."""
    try:
        rooms = json.loads(path.read_text(encoding="utf-8"))["rooms"]
        if not rooms:
            raise Refused(f"{path} describes no room")
        for name, room in rooms.items():
            unknown = room.keys() - {"air", "unit", "facades"}
            if unknown:
                raise Refused(f"{path}: {name} has an unknown key {sorted(unknown)[0]}")
            for key, domain in (("air", "sensor."), ("unit", "climate.")):
                if not str(room.get(key)).startswith(domain):
                    raise Refused(f"{path}: {name} needs {key}, an entity that begins with {domain}")
            facades = room.get("facades")
            if facades is None:
                continue
            if any(not 0 <= facade["azimuth"] <= FULL_CIRCLE or facade["share"] <= 0 for facade in facades):
                raise Refused(f"{path}: {name}: an azimuth is 0 to {FULL_CIRCLE}, a share is above 0")
            if abs(sum(facade["share"] for facade in facades) - 1) > SHARES_TOLERANCE:
                raise Refused(f"{path}: {name}: the shares of the facades must add up to 1")
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise Refused(f"{path} is not a rooms file ({type(error).__name__}: {error}); --help shows one") from error
    return rooms


def _token(path):
    """The token of the file. One with other text around it is refused here: an HTTP error would print it."""
    token = path.read_text(encoding="utf-8", errors="replace").strip()
    if not token or not token.isascii() or not token.isprintable() or " " in token:
        raise Refused(f"{path} must hold a long-lived access token and nothing else")
    return token


def _get(request, name):
    request.add_header("User-Agent", USER_AGENT)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        error.close()  # it holds the connection open
        hint = ": the token is not accepted" if error.code == UNAUTHORIZED else ""
        raise Refused(f"{name} answered {error.code} {error.reason}{hint}") from error
    except urllib.error.URLError as error:
        raise Refused(f"{name} cannot be reached: {error.reason}") from error
    except ValueError as error:  # not JSON: another server, or a sign-in page before it
        raise Refused(f"{name} gave an answer that is not JSON; is the address right?") from error


def _home(url, token, path):
    if not url.startswith(("http://", "https://")):
        raise Refused(f"--url must begin with http:// or https://, not {url}")
    request = urllib.request.Request(url.rstrip("/") + path)
    request.add_unredirected_header("Authorization", f"Bearer {token}")  # another address must not get the token
    return _get(request, "Home Assistant")


def _history(url, token, entities, start, end):
    """Each entity's states over the period, by entity id; without `end_time` Home Assistant gives one day."""
    query = urllib.parse.urlencode({"end_time": end.isoformat(), "filter_entity_id": ",".join(entities)}, safe=",")
    series = _home(url, token, f"/api/history/period/{urllib.parse.quote(start.isoformat())}?{query}")
    history = {states[0]["entity_id"]: states for states in series if states}
    missing = [entity for entity in entities if entity not in history]
    if missing:
        raise Refused(f"Home Assistant has no history of {', '.join(missing)}: check the name, and that the recorder "
                      "does not leave it out")
    return history


def _weather(config, azimuths, days, start):
    """Hourly points of the outdoor temperature and, by compass azimuth, of the sun on a vertical facade."""
    place = {key: round(config[key], COORDINATE_DIGITS) for key in ("latitude", "longitude")}
    asked = {**place, "past_days": days, "forecast_days": FORECAST_DAYS, "timezone": WEATHER_ZONE}
    outdoor = _hourly(asked, "temperature_2m", start)
    sun = {}
    for azimuth in azimuths:
        irradiance = _hourly({**asked, "tilt": VERTICAL, "azimuth": azimuth - SOUTH}, "global_tilted_irradiance", start)
        sun[azimuth] = [(time - RADIATION_LAG, value) for time, value in irradiance]
    return outdoor, sun


def _hourly(asked, variable, start):
    """(hours since start, value) of one variable of the weather service."""
    query = urllib.parse.urlencode({**asked, "hourly": variable})
    hourly = _get(urllib.request.Request(f"{WEATHER_URL}?{query}"), "Open-Meteo")["hourly"]
    return [(_since(datetime.datetime.fromisoformat(time).replace(tzinfo=datetime.UTC), start), value)
            for time, value in zip(hourly["time"], hourly[variable], strict=True)]


def _since(moment, start):
    return (moment - start).total_seconds() / SECONDS_PER_HOUR


def _points(states, start, value):
    """(hours since start, value) of each state; a state without a reading is a gap (None)."""
    return [(_since(datetime.datetime.fromisoformat(state.get("last_updated") or state["last_changed"]), start),
             None if state["state"] in GAP_STATES else value(state)) for state in states]


def _reading(state):
    try:
        return float(state["state"])
    except ValueError as error:
        raise Refused(f"the state '{state['state']}' of an `air` sensor is not a number") from error


def _heating(state):
    """Whether the unit delivers heat: its hvac_action, or without one its mode and a setpoint not reached. A unit
    that tells neither is a gap."""
    attributes = state["attributes"]
    action = attributes.get("hvac_action")
    if action is not None:
        return HEATING if action == HEATING_ACTION else NOT_HEATING
    if state["state"] != HEAT_MODE:
        return NOT_HEATING
    room, setpoint = attributes.get("current_temperature"), attributes.get("temperature")
    if room is None or setpoint is None:
        return None
    return HEATING if room < setpoint else NOT_HEATING


def _room_sun(facades, sun_grids, count):
    """The room's sun on each step: its facades' irradiance weighed by their shares; a gap on any facade is a gap."""
    if not facades:
        return [NO_SUN] * count
    return [None if any(sun_grids[facade["azimuth"]][step] is None for facade in facades)
            else sum(facade["share"] * sun_grids[facade["azimuth"]][step] for facade in facades)
            for step in range(count)]


def _report(name, steps, hours, start, sunlit):
    """The model fitted on the first steps, and the mean absolute error of its predictions on the rest beside that of
    the simplest guess: the temperature does not change."""
    split = int(len(steps) * FIT_SHARE)
    try:
        model = fit(steps[:split], hours)
    except NotEnoughData as error:
        return {"room": name, "not_enough_data": str(error)}
    horizon = round(HORIZON_HOURS / hours)
    errors, unchanged, used, skipped = [], [], 0, []
    for first in range(split, len(steps) - horizon, horizon):
        window = steps[first:first + horizon + 1]
        rooms = [step.room for step in window]
        drives = [Drive(step.outdoor, step.heating, step.sun) for step in window[:-1]]
        when = _local(start + datetime.timedelta(hours=first * hours))
        if None in rooms or any(None in (drive.outdoor, drive.heating, drive.sun) for drive in drives):
            skipped.append({"start": when, "reason": "a gap in the history"})
            continue
        try:
            predicted = predict(model, rooms[0], drives, hours)
        except ValueError as error:  # a drive the fit never saw vary
            skipped.append({"start": when, "reason": str(error)})
            continue
        errors += [abs(guess - truth) for guess, truth in zip(predicted, rooms[1:])]
        unchanged += [abs(rooms[0] - truth) for truth in rooms[1:]]
        used += 1
    block, refused = _block(model, sunlit)
    return {"room": name, "steps": model.steps, "loss": model.loss,
            "time_constant_hours": 1 / model.loss if model.loss > 0 else None,
            "heat": model.heat, "sun_per_100": None if model.sun is None else model.sun * SUN_SCALE,
            "base": model.base, "fit_error": model.error, "holdout_error": _mean(errors),
            "no_change_error": _mean(unchanged), "horizons": used, "skipped": skipped, "model": block,
            "no_model": refused}


def _mean(values):
    return sum(values) / len(values) if values else None


def _block(model, sunlit):
    """The coefficients as the profile takes them and None, or None and the reason why it would be wrong to use them."""
    known = {name: digits for name, digits in MODEL_DIGITS if sunlit or name != "sun"}
    unknown = [name for name in known if getattr(model, name) is None]
    if unknown:
        what = {"heat": "the unit never changed between heating and not heating", "sun": "the sun never changed"}
        return None, f"{unknown[0]} is unknown: {what[unknown[0]]} in this period"
    block = {name: round(getattr(model, name), digits) for name, digits in known.items()}
    if not all(math.isfinite(value) for value in block.values()):
        return None, "a coefficient is not a finite number"
    for name in ("loss", "heat"):
        if block[name] <= 0:
            return None, (f"{name} came out as {block[name]:g}, and it must be above 0: something else than the "
                          "outdoor air, the unit and the sun moved this room")
    if block.get("sun", 0) < 0:
        return None, f"sun came out as {block['sun']:g}, and the sun does not cool a room: check the azimuths"
    return block, None


def _local(moment):
    return moment.astimezone().isoformat(timespec="minutes")


def _print_table(period, reports):
    print(f"{period['start']} to {period['end']}, steps of {period['step_minutes']} min")
    print("room".ljust(NAME_WIDTH) + "".join(title.rjust(COLUMN_WIDTH) for _, title, _ in COLUMNS))
    for report in reports:
        if "not_enough_data" in report:
            print(report["room"].ljust(NAME_WIDTH) + f"not enough data: {report['not_enough_data']}")
            continue
        print(report["room"].ljust(NAME_WIDTH) + "".join(
            ("-" if report[key] is None else f"{report[key]:.{digits}f}").rjust(COLUMN_WIDTH)
            for key, _, digits in COLUMNS))
    for report in reports:
        for skip in report.get("skipped", ()):
            print(f"{report['room']}: the check from {skip['start']} is skipped: {skip['reason']}")


def _print_model(report):
    """The block for the profile, or why there is none. Fixed decimals: YAML takes 1e-05 for a text."""
    print()
    refused = report.get("not_enough_data") or report["no_model"]
    if refused:
        print(f"# {report['room']}: no model: {refused}")
        return
    print(f"# for the profile: rooms > {report['room']} > forecast")
    print("model:")
    for name, digits in MODEL_DIGITS:
        if name in report["model"]:
            print(f"  {name}: {report['model'][name]:.{digits}f}")


if __name__ == "__main__":
    main()
