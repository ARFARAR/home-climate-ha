"""What the documents promise: links lead somewhere, examples are accepted by the code, and every number of an example
is the one the code computes.

YAML is not in Python's standard library. Without it the examples are checked by their shape only; Home Assistant's
Python has it, and there they go through the profile's own reader.
"""
import contextlib
import dataclasses
import datetime
import doctest
import io
import json
import pathlib
import re
import tempfile
import unittest

from home_climate import profile
from home_climate.climate import RULES
from home_climate.forecast import HOUR, Hour, Place, plan
from home_climate.thermal import Drive, Model, predict
from tools import climate_fit, demo

try:
    import yaml
except ImportError:
    yaml = None

ROOT = pathlib.Path(__file__).resolve().parent.parent
README, GUIDE, ALGORITHMS = ROOT / "README.md", ROOT / "docs" / "getting-started.md", ROOT / "ALGORITHMS.md"
METHOD = ROOT / "docs" / "method.md"
DOCUMENTS = (README, GUIDE, ALGORITHMS, METHOD)
BLOCK = re.compile(r"^( *)```(\w*)\n(.*?)^\1```$", re.MULTILINE | re.DOTALL)
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")
YAML_LINE = re.compile(r"""^(?P<indent> *)(?P<item>- )?(?:[\w#.]+:(?: \S.*)?|"[^"]+"|[\w.]+|\{.*\})(?:\s+\#.*)?$""")
ROOM_NEEDS = {"mode", "schedule", "rooms"}  # a profile with these stands on its own; a part of one is tried in README's


def text(document):
    return document.read_text(encoding="utf-8")


def blocks(document, language):
    """The code blocks of this language, without the indentation of a list they may stand in."""
    return [re.sub(rf"^{indent}", "", code, flags=re.MULTILINE)
            for indent, name, code in BLOCK.findall(text(document)) if name == language]


def anchors(document):
    """The anchors GitHub gives the headings: small letters, no punctuation, hyphens for spaces."""
    headings = re.findall(r"^#+ (.+)$", BLOCK.sub("", text(document)), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings}


def merged(whole, part):
    """`whole` with `part` laid over it, mapping by mapping."""
    if not (isinstance(whole, dict) and isinstance(part, dict)):
        return part
    return whole | {key: merged(whole.get(key), value) for key, value in part.items()}


class LinksTest(unittest.TestCase):
    def test_every_link_inside_the_project_leads_somewhere(self):
        for document in DOCUMENTS:
            for link in LINK.findall(BLOCK.sub("", text(document))):
                if link.startswith("https://"):
                    continue
                with self.subTest(document=document.name, link=link):
                    path, _, anchor = link.partition("#")
                    target = (document.parent / path).resolve() if path else document
                    self.assertTrue(target.is_file(), "no such file")
                    if anchor:
                        self.assertIn(anchor, anchors(target))

    def test_the_numbers_of_the_contents_are_those_of_the_headings(self):
        for document in (GUIDE, ALGORITHMS):
            with self.subTest(document.name):
                contents = re.findall(r"^(\d+)\. \[(.+?)\]\(#", text(document), re.MULTILINE)
                self.assertEqual(contents, re.findall(r"^## (\d+)\. (.+)$", text(document), re.MULTILINE))


class NumbersTest(unittest.TestCase):
    def test_every_example_of_the_algorithms_gives_what_is_printed(self):
        examples = "\n\n".join(blocks(ALGORITHMS, "python"))
        test = doctest.DocTestParser().get_doctest(examples, {}, ALGORITHMS.name, str(ALGORITHMS), 0)
        self.assertGreater(len(test.examples), 40)
        report = io.StringIO()
        doctest.DocTestRunner(verbose=False).run(test, out=report.write)
        self.assertEqual(report.getvalue(), "")

    def test_the_night_shown_is_the_one_the_demo_prints(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            demo.main([])
        self.assertIn(output.getvalue(), blocks(README, "text"))

    def test_the_estimate_by_hand_is_calculated_right(self):
        """21.6 to 20.4 °C from 00:00 to 06:00, then to 23.0 °C at 08:00, 3 °C outside."""
        guide = text(GUIDE)
        fall, warm, outdoor = (21.6 - 20.4) / 6, (21.6 + 20.4) / 2, 3.0
        loss = fall / (warm - outdoor)
        rise, preheated = (23.0 - 20.4) / 2, (20.4 + 23.0) / 2
        lost = loss * (preheated - outdoor)
        for line in (f"1.2 / 6 = {fall:.1f}", f"{fall:.1f} / {warm - outdoor:.0f} = {loss:.4f}",
                     f"2.6 / 2 = {rise:.1f}", f"{loss:.4f} · {preheated - outdoor:.1f} = {lost:.2f}",
                     f"{rise:.1f} + {lost:.2f} = {rise + lost:.2f}"):
            self.assertIn(line, guide)
        self.assertIn(f"loss: {loss:.4f}", guide)
        self.assertIn(f"heat: {rise + lost:.2f}", guide)
        model = Model(loss=round(loss, 4), heat=round(rise + lost, 2), sun=0.0, base=0.0, error=0.0)
        night = predict(model, 21.6, [Drive(outdoor, 0.0, 0.0)] * 24 + [Drive(outdoor, 1.0, 0.0)] * 8, 0.25)
        self.assertAlmostEqual(night[23], 20.4, 1)  # the model repeats the night it was taken from
        self.assertAlmostEqual(night[31], 23.0, 1)
        self.plan_of_the_guide(guide, model)

    def plan_of_the_guide(self, guide, model):
        """The plan shown after the estimate: 21.9 °C at 23:00, −8 °C outside."""
        zone = datetime.timezone(datetime.timedelta(hours=1))
        now = datetime.datetime(2027, 1, 15, 23, tzinfo=zone)
        weather = [Hour(now + hour * HOUR, -8.0, None) for hour in range(8)]
        made = plan(model, 21.9, now, now + 8 * HOUR, 22, weather, Place(50.0, 10.0), [], hold=19)
        for line in (f"ready_at: \"{(now + 8 * HOUR).isoformat()}\"", f"free: {made.free:.2f} ",
                     f"start: \"{made.start.isoformat()}\""):
            self.assertIn(line, guide)


class ExamplesTest(unittest.TestCase):
    def test_every_yaml_example_has_the_shape_of_yaml(self):
        for document in DOCUMENTS:
            for code in blocks(document, "yaml"):
                with self.subTest(document=document.name, code=code):
                    before = 0
                    for line in filter(str.strip, code.splitlines()):
                        shape = YAML_LINE.match(line)
                        self.assertIsNotNone(shape, line)
                        indent = len(shape["indent"])
                        self.assertEqual(indent % 2, 0, line)
                        self.assertLessEqual(indent, before + 2, line)
                        before = indent + 2 * bool(shape["item"])

    @unittest.skipIf(yaml is None, "needs PyYAML, which comes with Home Assistant")
    def test_every_profile_is_accepted_and_every_automation_is_one(self):
        whole = yaml.safe_load(blocks(README, "yaml")[1])  # the first is the one room to begin with
        self.assertEqual(profile.parse_profile(whole).rules, RULES)
        seen = 0
        for document in DOCUMENTS:
            for code in blocks(document, "yaml"):
                with self.subTest(document=document.name, code=code):
                    data = yaml.safe_load(code)
                    if data.keys() <= set(profile.SECTIONS):
                        profile.parse_profile(data if ROOM_NEEDS <= data.keys() else merged(whole, data))
                        seen += 1
                    elif data.keys() != {"action", "data"}:  # one step for the developer tools
                        self.assertEqual(data.keys() - {"conditions", "mode"}, {"alias", "triggers", "actions"})
        self.assertGreater(seen, 5)

    def test_the_rooms_file_of_the_guide_is_understood(self):
        help_text = climate_fit.__doc__.split('has no "facades":')[1].split("\n\nThe first")[0]
        examples = [*blocks(GUIDE, "json"), help_text]
        for example in examples:
            with self.subTest(example), tempfile.TemporaryDirectory() as folder:
                path = pathlib.Path(folder) / "rooms.json"
                path.write_text(example, encoding="utf-8")
                self.assertEqual(climate_fit._rooms(path), json.loads(example)["rooms"])
        self.assertEqual(len(examples), 2)

    def test_the_reference_names_every_key_of_the_profile(self):
        keys = {*profile.SECTIONS, "facades", "azimuth", "share", "loss", "heat", "sun", "base"}
        for part in (profile.ScheduleProfile, profile.RoomProfile, profile.FloorProfile, profile.FloorsProfile,
                     profile.WaterProfile, profile.WindowProfile, profile.RailProfile, profile.WeatherProfile):
            keys |= {field.name for field in dataclasses.fields(part)}
        table = text(README).split("### Every key")[1].split("\n## ")[0]
        self.assertEqual([key for key in sorted(keys) if f"`{key}`" not in table], [])
