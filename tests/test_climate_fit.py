"""What tools/climate_fit.py promises: the coefficients of an invented room come back from its history; a model that
would be wrong to use is not printed; the token goes to Home Assistant only and is never shown; the weather service
is told a rounded place, the azimuths and the days, nothing else.

Home Assistant and the weather are servers on 127.0.0.1.
"""
import contextlib
import datetime
import http.server
import io
import json
import math
import pathlib
import tempfile
import threading
import unittest
import urllib.parse
from unittest import mock

from home_climate.thermal import Drive, Model, predict
from tools import climate_fit

LOCALHOST = "127.0.0.1"
END = datetime.datetime(2026, 1, 20, 9, tzinfo=datetime.UTC)
DAYS = 6
START = END - datetime.timedelta(days=DAYS)
STEP_HOURS = 0.25
STEPS = int(DAYS * 24 / STEP_HOURS)
TOKEN = "invented.token-of_a-test"
HOME = {"latitude": 50.123456, "longitude": 10.987654, "time_zone": "Europe/Berlin", "location_name": "Secret street 1"}
KNOWN = Model(loss=0.012, heat=1.6, sun=0.0021, base=0.05, error=math.nan)
FACADES = [{"azimuth": 90, "share": 0.4}, {"azimuth": 180, "share": 0.6}]
ROOM = {"air": "sensor.air", "unit": "climate.unit", "facades": FACADES}


def outdoor(hour):
    """°C in the hour that begins `hour` hours after START."""
    return 1 + 4 * math.sin(2 * math.pi * hour / 24) + 3 * math.sin(hour / 17)


def irradiance(hour, azimuth):
    """W/m² on a facade in the hour that begins `hour` hours after START; east has its sun before south."""
    noon = {90: 9, 180: 12}[azimuth]
    clock = (START.hour + hour) % 24
    clear = 0.4 + 0.6 * math.sin(hour / 24) ** 2  # every day has its own clouds
    return max(0.0, 400 * clear * math.cos(math.pi * (clock - noon) / 8))


def heats(step):
    """The unit runs from 05:00 to 07:30 and for an odd hour here and there."""
    clock = (START.hour + step * STEP_HOURS) % 24
    return 5 <= clock < 7.5 or step % 61 < 4


def history(model, facades=FACADES, heating=heats, air="sensor.air", unit="climate.unit", tells_action=True):
    """The states Home Assistant would have recorded in a room of this model."""
    drives = [Drive(outdoor(step // 4), float(heating(step)),
                    sum(facade["share"] * irradiance(step // 4, facade["azimuth"]) for facade in facades))
              for step in range(STEPS)]
    rooms = [21.0, *predict(model, 21.0, drives, STEP_HOURS)]
    half = datetime.timedelta(hours=STEP_HOURS / 2)
    step_time = datetime.timedelta(hours=STEP_HOURS)
    readings = [{"entity_id": air, "state": str(room), "attributes": {},
                 "last_updated": (START + step * step_time - half).isoformat()} for step, room in enumerate(rooms)]
    actions = []
    for step in range(STEPS):
        told = {"hvac_action": "heating" if heating(step) else "idle"} if tells_action else {
            "current_temperature": 20, "temperature": 24 if heating(step) else 18}
        actions.append({"entity_id": unit, "state": "heat", "attributes": told,
                        "last_updated": (START + step * step_time).isoformat()})
    return {air: readings, unit: actions}


class Server(http.server.ThreadingHTTPServer):
    """Home Assistant and the weather service in one; keeps what it was asked."""

    def __init__(self, states):
        super().__init__((LOCALHOST, 0), Handler)
        self.states = states
        self.home_requests, self.weather_requests = [], []
        self.url = f"http://{LOCALHOST}:{self.server_port}"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        if url.path == "/v1/forecast":
            self.server.weather_requests.append((query, dict(self.headers)))
            return self.answer(200, self.weather(query))
        self.server.home_requests.append(url.path)
        if self.headers["Authorization"] != f"Bearer {TOKEN}":
            return self.answer(401, {})
        if url.path == "/api/config":
            return self.answer(200, HOME)
        asked = query["filter_entity_id"].split(",")
        return self.answer(200, [self.server.states[entity] for entity in asked if entity in self.server.states])

    def weather(self, query):
        midnight = datetime.datetime.combine(END.date(), datetime.time(), datetime.UTC)
        first = midnight - datetime.timedelta(days=int(query["past_days"]))
        times = [first + datetime.timedelta(hours=hour) for hour in range(24 * (int(query["past_days"]) + 1))]
        since = [int((time - START).total_seconds() // 3600) for time in times]
        if query["hourly"] == "temperature_2m":
            values = [outdoor(hour) for hour in since]
        else:  # the mean of the hour before the time it is given for
            values = [irradiance(hour - 1, int(query["azimuth"]) + 180) for hour in since]
        return {"hourly": {"time": [f"{time:%Y-%m-%dT%H:%M}" for time in times], query["hourly"]: values}}

    def answer(self, status, body):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *_):
        pass


class FitCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)

    def file(self, name, text):
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def run_tool(self, states, rooms, *options, token=TOKEN, url=None):
        """The server that was asked, the output and the message the tool ended with (None: it ended well)."""
        server = Server(states)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        output, message = io.StringIO(), None
        argv = ["--url", url or server.url, "--token-file", self.file("token.txt", token + "\n"), "--rooms",
                self.file("rooms.json", json.dumps({"rooms": rooms})), "--days", str(DAYS), *options]
        try:
            with (mock.patch.object(climate_fit, "WEATHER_URL", server.url + "/v1/forecast"),
                  contextlib.redirect_stdout(output)):
                climate_fit.main(argv, END)
        except SystemExit as end:
            message = str(end.code)
        finally:
            server.shutdown()
            thread.join()
            server.server_close()
        return server, output.getvalue(), message

    def report(self, states, room=ROOM):
        _, output, message = self.run_tool(states, {"bedroom": room}, "--json")
        self.assertIsNone(message)
        return json.loads(output)["rooms"][0]


class CoefficientsTest(FitCase):
    def test_the_coefficients_of_a_known_room_come_back(self):
        report = self.report(history(KNOWN))
        for name, digits in climate_fit.MODEL_DIGITS:
            self.assertAlmostEqual(report["model"][name], getattr(KNOWN, name), digits)
        self.assertLess(report["holdout_error"], 1e-6)
        self.assertGreater(report["no_change_error"], 0.3)  # the check had something to predict
        self.assertGreater(report["horizons"], 3)

    def test_a_unit_that_does_not_tell_its_action_is_judged_by_its_setpoint(self):
        self.assertAlmostEqual(self.report(history(KNOWN, tells_action=False))["model"]["heat"], KNOWN.heat, 3)

    def test_a_room_without_facades_has_a_model_without_sun(self):
        shaded = Model(loss=0.012, heat=1.6, sun=0.0, base=0.05, error=math.nan)
        room = {key: ROOM[key] for key in ("air", "unit")}
        self.assertEqual(self.report(history(shaded, facades=[]), room)["model"],
                         {"loss": 0.012, "heat": 1.6, "base": 0.05})

    def test_a_gap_is_left_out_and_not_read_as_zero(self):
        states = history(KNOWN)
        for reading in states["sensor.air"][100:140]:
            reading["state"] = "unavailable"
        report = self.report(states)
        self.assertAlmostEqual(report["model"]["loss"], KNOWN.loss, 5)
        self.assertLess(report["steps"], self.report(history(KNOWN))["steps"] - 39)

    def test_the_output_ends_with_a_block_for_the_profile(self):
        _, output, _ = self.run_tool(history(KNOWN), {"bedroom": ROOM})
        self.assertEqual(output.split("\n\n")[-1], (
            "# for the profile: rooms > bedroom > forecast\nmodel:\n  loss: 0.01200\n  heat: 1.600\n"
            "  sun: 0.002100\n  base: 0.0500\n"))


class NoModelTest(FitCase):
    def refused(self, model, pattern, **world):
        _, output, _ = self.run_tool(history(model, **world), {"bedroom": ROOM})
        self.assertNotIn("\nmodel:", output)
        self.assertRegex(output.splitlines()[-1], "bedroom: no model: .*" + pattern)

    def test_a_unit_that_never_heated(self):
        self.refused(KNOWN, "heat is unknown", heating=lambda step: False)

    def test_coefficients_that_make_no_sense(self):
        for name, value in (("loss", -0.002), ("heat", -0.5), ("sun", -0.001)):
            with self.subTest(name):
                values = {"loss": 0.012, "heat": 1.6, "sun": 0.0021, "base": 0.0, name: value}
                self.refused(Model(**values, error=math.nan), f"{name} came out as -")

    def test_too_short_a_history(self):
        states = history(KNOWN)
        states["sensor.air"] = states["sensor.air"][-200:]  # 56 of them in the three quarters that are fitted
        _, output, _ = self.run_tool(states, {"bedroom": ROOM})
        self.assertRegex(output.splitlines()[-1], "no model: .*usable steps")


class PrivacyTest(FitCase):
    def test_the_weather_service_is_told_a_rounded_place_the_azimuths_and_the_days(self):
        server, _, _ = self.run_tool(history(KNOWN), {"bedroom": ROOM})
        common = {"latitude": "50.12", "longitude": "10.99", "past_days": str(DAYS), "forecast_days": "1",
                  "timezone": "UTC"}
        self.assertEqual([query for query, _ in server.weather_requests], [
            {**common, "hourly": "temperature_2m"},
            {**common, "hourly": "global_tilted_irradiance", "tilt": "90", "azimuth": "-90"},
            {**common, "hourly": "global_tilted_irradiance", "tilt": "90", "azimuth": "0"}])
        for _, headers in server.weather_requests:
            self.assertNotIn("Authorization", headers)
            self.assertEqual(headers["User-Agent"], "climate-fit")

    def test_the_token_is_never_shown(self):
        for token in ("another.token", "two words", "tokén", "line\nbreak"):
            with self.subTest(token):
                server, output, message = self.run_tool(history(KNOWN), {"bedroom": ROOM}, token=token)
                self.assertRegex(message, "token")
                for part in token.split():
                    self.assertNotIn(part, output + message)
                self.assertEqual(server.weather_requests, [])

    def test_only_reading_paths_are_asked_for(self):
        server, _, _ = self.run_tool(history(KNOWN), {"bedroom": ROOM})
        self.assertEqual([path.split("/")[2] for path in server.home_requests], ["config", "history"])


class RefusedTest(FitCase):
    def test_a_rooms_file_that_is_not_understood(self):
        for change, pattern in (
                ({"air": "climate.unit"}, "needs air"), ({"unit": None}, "needs unit"),
                ({"sensor": "sensor.x"}, "unknown key"),
                ({"facades": [{"azimuth": 90, "share": 0.5}]}, "add up to 1"),
                ({"facades": [{"azimuth": -45, "share": 1}]}, "azimuth is 0 to 360"),
                ({"facades": [{"share": 1}]}, "not a rooms file")):
            with self.subTest(change=change):
                server, _, message = self.run_tool({}, {"bedroom": {**ROOM, **change}})
                self.assertRegex(message, pattern)
                self.assertEqual(server.home_requests, [])

    def test_an_entity_without_history(self):
        states = history(KNOWN)
        del states["climate.unit"]
        self.assertRegex(self.run_tool(states, {"bedroom": ROOM})[2], r"no history of climate\.unit")

    def test_a_sensor_that_shows_no_number(self):
        states = history(KNOWN)
        states["sensor.air"][5]["state"] = "warm"
        self.assertRegex(self.run_tool(states, {"bedroom": ROOM})[2], "'warm'.*not a number")

    def test_an_address_that_does_not_answer(self):
        with http.server.HTTPServer((LOCALHOST, 0), Handler) as closed:
            url = f"http://{LOCALHOST}:{closed.server_port}"
        self.assertRegex(self.run_tool({}, {"bedroom": ROOM}, url=url)[2], "Home Assistant cannot be reached")
        self.assertRegex(self.run_tool({}, {"bedroom": ROOM}, url="homeassistant.local")[2], "must begin with http")
