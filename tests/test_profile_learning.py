"""What a profile says about learning: `forecast` of a room with `learning`, `water` and without a model of its own."""
import copy
import unittest

import tests  # noqa: F401  (registers the integration's pure packages)
from home_climate.profile import Entity, ProfileError, parse_profile
from tests.house import HOUSE


def asked(**forecast):
    """The house with this `forecast` of the bedroom; a key that is None is left out."""
    data = copy.deepcopy(HOUSE)
    section = {**data["rooms"]["bedroom"]["forecast"], **forecast}
    data["rooms"]["bedroom"]["forecast"] = {key: value for key, value in section.items() if value is not None}
    return parse_profile(data)


class LearningProfileTest(unittest.TestCase):
    def test_a_room_with_a_forecast_learns_in_the_shadow_unless_told_otherwise(self):
        self.assertEqual(asked().rooms["bedroom"].learning, "shadow")
        for word in ("none", "shadow", "control"):
            with self.subTest(word=word):
                self.assertEqual(asked(learning=word).rooms["bedroom"].learning, word)
        self.assertEqual(parse_profile(HOUSE).rooms["study"].learning, "none")  # a room without a forecast

    def test_any_other_word_is_refused_with_its_place(self):
        for word in ("on", True, False, 1, ""):  # some YAML readers make True of `on`
            with self.subTest(word=word), self.assertRaisesRegex(ProfileError, "rooms.bedroom.forecast.learning"):
                asked(learning=word)

    def test_a_room_that_learns_needs_no_model(self):
        profile = asked(model=None)
        self.assertIsNone(profile.rooms["bedroom"].model)
        self.assertIn("bedroom", profile.forecast_rooms)
        self.assertEqual(profile.rooms["bedroom"].facades[0].azimuth, 90)

    def test_a_room_that_does_not_learn_needs_one(self):
        with self.assertRaisesRegex(ProfileError, "rooms.bedroom.forecast.*model"):
            asked(model=None, learning="none")

    def test_a_room_that_learns_needs_air_a_day_setpoint_and_the_weather(self):
        for missing in ("air", "heat_day"):
            data = copy.deepcopy(HOUSE)
            data["rooms"]["bedroom"]["forecast"] = {"learning": "shadow"}
            del data["rooms"]["bedroom"][missing]
            data["rooms"]["bedroom"].pop("heat_night", None)
            with self.subTest(missing=missing), self.assertRaisesRegex(ProfileError, f"bedroom.*{missing}"):
                parse_profile(data)
        data = copy.deepcopy(HOUSE)
        del data["weather"], data["rooms"]["living_room"]["forecast"]
        data["rooms"]["bedroom"]["forecast"] = {}
        with self.assertRaisesRegex(ProfileError, "weather"):
            parse_profile(data)

    def test_the_water_is_an_entity_the_profile_reads(self):
        profile = asked(water="sensor.leaving_water")
        self.assertEqual(profile.rooms["bedroom"].water, Entity("sensor.leaving_water"))
        self.assertIn("sensor.leaving_water", profile.entities)
        self.assertNotIn("sensor.leaving_water", profile.watched)  # it changes all the time and starts no round
        self.assertIsNone(asked().rooms["bedroom"].water)
        with self.assertRaisesRegex(ProfileError, "rooms.bedroom.forecast.water"):
            asked(water=38)


if __name__ == "__main__":
    unittest.main()
