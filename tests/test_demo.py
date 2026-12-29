"""What tools/demo.py promises: the same nights every time, a computed start that is the latest one that works, and the
picture in docs/ that is the one it draws."""
import contextlib
import datetime
import io
import pathlib
import tempfile
import unittest
import xml.etree.ElementTree

from tools import demo

PICTURE = pathlib.Path(__file__).resolve().parent.parent / "docs" / "night.svg"
SVG = "{http://www.w3.org/2000/svg}"
MILD, COLD = demo.NIGHTS


def run_tool(*argv):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        demo.main(list(argv))
    return output.getvalue()


class NightsTest(unittest.TestCase):
    def test_the_computed_start_has_the_room_ready_and_a_later_one_does_not(self):
        for night in demo.NIGHTS:
            with self.subTest(night.name):
                start = demo.computed_start(night)
                self.assertAlmostEqual(demo.simulate(night, start).rooms[-1], demo.DAY_SETPOINT)
                self.assertLess(demo.simulate(night, start + demo.STEP).rooms[-1], demo.DAY_SETPOINT - 1e-6)

    def test_a_cold_night_starts_earlier_than_the_fixed_hour_and_a_mild_one_later(self):
        self.assertLess(demo.computed_start(COLD), demo.FIXED_START)
        self.assertGreater(demo.computed_start(MILD), demo.FIXED_START)

    def test_the_thermostat_keeps_the_night_setpoint_and_stops_at_the_day_setpoint(self):
        for start in (demo.NIGHT_START, demo.FIXED_START, None):
            run = demo.simulate(COLD, start)
            self.assertGreaterEqual(min(run.rooms), demo.NIGHT_SETPOINT - 1e-9)
            self.assertLessEqual(max(run.rooms), demo.DAY_SETPOINT + 1e-9)

    def test_the_heat_makes_up_for_what_the_room_lost(self):
        """An independent sum: heat given = change of the room + losses - everything else."""
        run = demo.simulate(COLD, demo.FIXED_START)
        lost = sum(demo.STEP_HOURS * demo.MODEL.loss * (room - demo.weather(COLD)[step // 4].outdoor)
                   for step, room in enumerate(run.rooms[:-1]))
        hours = (demo.DAY_START - demo.NIGHT_START) / datetime.timedelta(hours=1)
        needed = run.rooms[-1] - run.rooms[0] + lost - hours * demo.MODEL.base
        self.assertAlmostEqual(run.hours_heated, needed / demo.MODEL.heat)


class OutputTest(unittest.TestCase):
    def test_it_needs_no_arguments_and_says_what_it_is(self):
        output = run_tool()
        self.assertEqual(output, run_tool())
        self.assertIn("A simulation, not a measurement.", output)
        self.assertEqual(len(output.splitlines()), 3 + 2 * len(demo.NIGHTS))

    def test_the_picture_of_the_documents_is_the_one_the_tool_draws(self):
        with tempfile.TemporaryDirectory() as folder:
            drawn = pathlib.Path(folder) / "night.svg"
            run_tool("--svg", str(drawn))
            self.assertEqual(drawn.read_text(encoding="utf-8"), PICTURE.read_text(encoding="utf-8"))

    def test_the_picture_is_well_formed_and_reads_in_both_modes(self):
        root = xml.etree.ElementTree.parse(PICTURE).getroot()
        self.assertEqual(root.tag, SVG + "svg")
        lines = [line.get("class") for line in root.iter(SVG + "polyline")]
        for style in ("line fixed", "line computed", "line outdoor", "setpoint"):
            self.assertEqual(lines.count(style), len(demo.NIGHTS))
        self.assertIn("simulation", root.find(SVG + "desc").text)
        self.assertIn("prefers-color-scheme: dark", root.find(SVG + "style").text)
        self.assertEqual(root.find(SVG + "rect").get("class"), "page")  # its own background: always readable
