"""Promises of the climate core for the heated floors, the heat pump's water offset and the towel rail."""
import dataclasses
import datetime
import math
import unittest

from home_climate.climate import (
    Alert, ClearAlert, Floor, FloorMemory, FloorSettings, FloorUnit, Memory, Mode, Rail, RailSettings, Reading,
    SetFloor, SetRail, SetWaterOffset, Settings, Snapshot, Water, WaterMemory, WaterSettings, WaterWindow, decide)

T = datetime.time
DAY = datetime.date(2027, 1, 15)
CHEAP_START, CHEAP_END = T(0, 0), T(7, 0)
MARGIN_MINUTES = 30.0
FLOOR_TARGET, FLOOR_HIGH = 35, 35
FLOORS = FloorSettings(cheap_start=CHEAP_START, cheap_end=CHEAP_END, margin_minutes=MARGIN_MINUTES)
RATE = FLOORS.tuning.rate  # °C per hour before anything was learned
WATER = WaterSettings(heating=WaterWindow(T(2, 0), T(7, 0), 3.0), cooling=WaterWindow(T(0, 0), T(6, 0), -3.0))
RAIL = RailSettings(low=32.0, high=39.0, margin=10.0, margin_warm=20.0, fallback=60.0)
STUCK = "water_offset_stuck"


def at(hour, minute=0, day=DAY):
    return datetime.datetime.combine(day, T(hour, minute))


def settings(**changes):
    values = dict(night_start=T(23, 0), day_start=T(7, 0), preheat_start=T(5, 30), precool_start=T(4, 0),
                  preheat_boost=2, precool_boost=-1, floors=FLOORS, water=WATER, rail=RAIL)
    values.update(changes)
    return Settings(**values)


def snapshot(now, mode=Mode.HEATING, **parts):
    parts.setdefault("settings", settings())
    return Snapshot(now=now, mode=mode, rooms={}, **parts)


def floor(value=25.0, on=False, setpoint=FLOOR_TARGET, target=FLOOR_TARGET, high=FLOOR_HIGH):
    return Floor(target=target, value=value, unit=FloorUnit(on=on, setpoint=setpoint, high=high))


def floors(now, memory=None, settings_=None, **one):
    """One floor, "bath", decided at `now` with the given memory of it."""
    state = Memory() if memory is None else Memory(floors={"bath": memory})
    parts = {} if settings_ is None else {"settings": settings_}
    decision = decide(snapshot(now, floors={"bath": floor(**one)}, **parts), state)
    return decision, decision.memory.floors.get("bath", FloorMemory())


HEATING = FloorMemory(state="heating", started=at(3, 10), start_value=25.0, peak=25.0, peak_at=at(3, 10), inside=True)
ON = SetFloor("floors", "bath", True, FLOOR_TARGET)
OFF = SetFloor("floors", "bath", False)


class FloorStartTest(unittest.TestCase):
    # 25 → 35 at 3 °C/h is 3 h 20 min, plus the margin of 30 min: start at 03:10 for 07:00

    def test_nothing_is_sent_before_the_computed_start(self):
        decision, memory = floors(at(3, 5))
        self.assertEqual(decision.commands, ())
        self.assertEqual((memory.state, decision.floors["bath"].start_at), ("idle", at(3, 10)))

    def test_the_floor_is_switched_on_at_the_computed_start(self):
        decision, memory = floors(at(3, 10))
        self.assertEqual(decision.commands, (ON,))
        self.assertEqual(memory, dataclasses.replace(HEATING))

    def test_the_start_is_never_before_the_window(self):
        self.assertEqual(floors(at(23, 55, DAY - datetime.timedelta(days=1)), value=5.0)[0].commands, ())
        self.assertEqual(floors(at(0, 0), value=5.0)[0].commands, (ON,))

    def test_a_window_over_midnight_counts_to_its_end_tomorrow(self):
        late = dataclasses.replace(FLOORS, cheap_start=T(23, 0))
        decision, _ = floors(at(23, 0), settings_=settings(floors=late), value=5.0)
        self.assertEqual(decision.commands, (ON,))
        decision, _ = floors(at(23, 30), settings_=settings(floors=late))
        self.assertEqual((decision.commands, decision.floors["bath"].start_at),
                         ((), at(3, 10, DAY + datetime.timedelta(days=1))))

    def test_the_target_is_capped_by_the_range_of_the_thermostat(self):
        decision, _ = floors(at(6, 0), target=40, high=35, setpoint=30)
        self.assertEqual(decision.commands, (SetFloor("floors", "bath", True, 35),))

    def test_without_a_probe_reading_the_floor_starts_the_fallback_time_before_the_end(self):
        hours = FLOORS.tuning.fallback_hours + MARGIN_MINUTES / 60
        start = at(7, 0) - datetime.timedelta(hours=hours)
        self.assertEqual(floors(start - datetime.timedelta(minutes=5), value=None)[0].commands, ())
        self.assertEqual(floors(start, value=None)[0].commands, (ON,))

    def test_a_learned_rate_moves_the_start(self):
        decision, _ = floors(at(3, 5), FloorMemory(rate=2.0, inside=True))
        self.assertEqual(decision.commands, (ON,))  # 10 °C at 2 °C/h needs 5 h 30 min with the margin: 01:30
        self.assertEqual(decision.floors["bath"].rate, 2.0)

    def test_a_floor_someone_else_switched_on_is_left_alone_inside_the_window(self):
        decision, memory = floors(at(3, 30), on=True, setpoint=28)
        self.assertEqual((decision.commands, memory.state), ((), "idle"))

    def test_nothing_starts_outside_the_window(self):
        decision, memory = floors(at(12, 0), value=5.0)
        self.assertEqual((decision.commands, memory.state, memory.inside), ((), "idle", False))


class FloorRunTest(unittest.TestCase):
    def test_a_started_floor_that_is_as_commanded_gets_nothing(self):
        decision, memory = floors(at(4, 0), HEATING, value=27.0, on=True)
        self.assertEqual(decision.commands, ())
        self.assertEqual((memory.peak, memory.peak_at), (27.0, at(4, 0)))

    def test_a_started_floor_that_is_off_or_has_another_setpoint_is_commanded_again(self):
        self.assertEqual(floors(at(4, 0), HEATING, value=27.0, on=False)[0].commands, (ON,))
        self.assertEqual(floors(at(4, 0), HEATING, value=27.0, on=True, setpoint=30)[0].commands, (ON,))

    def test_the_peak_is_the_first_time_the_highest_reading_was_seen(self):
        seen = dataclasses.replace(HEATING, peak=31.0, peak_at=at(5, 10))
        _, memory = floors(at(5, 40), seen, value=31.0, on=True)
        self.assertEqual((memory.peak, memory.peak_at), (31.0, at(5, 10)))

    def test_reaching_the_target_ends_the_run_and_learns_the_rate(self):
        decision, memory = floors(at(6, 10), HEATING, value=35.0, on=True)  # 10 °C in 3 h: 3.33 °C/h
        self.assertEqual(decision.commands, ())  # the thermostat holds it until the end of the window
        self.assertEqual((memory.state, memory.rate), ("done", round(0.5 * RATE + 0.5 * 10 / 3, 1)))

    def test_a_floor_that_reached_its_target_is_not_commanded_again(self):
        done = dataclasses.replace(HEATING, state="done", rate=3.2)
        decision, memory = floors(at(6, 30), done, value=34.0, on=True)
        self.assertEqual((decision.commands, memory.state, memory.rate), ((), "done", 3.2))

    def test_the_end_of_the_window_switches_the_floor_off_until_it_is_seen_off(self):
        for state in ("heating", "done"):
            with self.subTest(state=state):
                ours = dataclasses.replace(HEATING, state=state, rate=3.2)
                decision, memory = floors(at(7, 0), ours, value=34.0, on=True)
                self.assertEqual(decision.commands, (OFF,))
                again, memory = floors(at(7, 5), memory, value=34.0, on=True)  # the command was lost
                self.assertEqual(again.commands, (OFF,))
                seen_off, memory = floors(at(7, 10), memory, value=34.0, on=False)
                self.assertEqual((seen_off.commands, memory.state, memory.inside), ((), "idle", False))

    def test_the_end_of_the_window_switches_off_a_floor_we_did_not_start(self):
        decision, memory = floors(at(7, 0), FloorMemory(inside=True), on=True)
        self.assertEqual(decision.commands, (OFF,))
        self.assertEqual(floors(at(7, 5), memory, on=True)[0].commands, (OFF,))

    def test_a_floor_switched_on_by_hand_outside_the_window_is_left_alone(self):
        decision, memory = floors(at(19, 0), FloorMemory(inside=False), on=True, setpoint=30)
        self.assertEqual((decision.commands, memory.state), ((), "idle"))

    def test_a_run_that_ends_below_the_target_learns_from_the_time_to_its_peak(self):
        # 25 → 33 in 2 h (4 °C/h), then flat until the window ends: the flat hours are not counted
        plateau = dataclasses.replace(HEATING, peak=33.0, peak_at=at(5, 10))
        _, memory = floors(at(7, 0), plateau, value=33.0, on=True)
        _, memory = floors(at(7, 5), memory, value=33.0, on=False)
        self.assertEqual((memory.state, memory.rate), ("idle", 0.5 * RATE + 0.5 * 4.0))

    def test_a_short_or_small_rise_teaches_nothing(self):
        small = dataclasses.replace(HEATING, peak=27.9, peak_at=at(5, 10))  # less than the least rise
        short = dataclasses.replace(HEATING, started=at(6, 0), peak=35.0, peak_at=at(6, 10))  # ten minutes
        for memory in (small, short):
            with self.subTest(memory=memory):
                _, after = floors(at(7, 0), memory, value=memory.peak, on=True)
                _, after = floors(at(7, 5), after, value=memory.peak, on=False)
                self.assertIsNone(after.rate)

    def test_the_learned_rate_stays_inside_its_limits(self):
        fast = dataclasses.replace(HEATING, started=at(5, 50), peak_at=at(5, 50))
        _, memory = floors(at(6, 10), fast, value=35.0, on=True)  # 30 °C/h
        self.assertEqual(memory.rate, FLOORS.tuning.rate_max)

    def test_the_rate_is_learned_once(self):
        _, memory = floors(at(6, 10), HEATING, value=35.0, on=True)
        _, memory = floors(at(7, 0), memory, value=35.0, on=True)
        _, memory = floors(at(7, 5), memory, value=35.0, on=False)
        self.assertEqual(memory.rate, round(0.5 * RATE + 0.5 * 10 / 3, 1))


class FloorMissingTest(unittest.TestCase):
    def test_an_unreachable_thermostat_is_skipped_and_the_memory_kept(self):
        decision = decide(snapshot(at(7, 0), floors={"bath": Floor(target=FLOOR_TARGET, value=30.0, unit=None)}),
                          Memory(floors={"bath": HEATING}))
        self.assertEqual(decision.commands, ())
        self.assertEqual(decision.memory.floors["bath"], HEATING)
        self.assertTrue(decision.floors["bath"].skipped)

    def test_a_missing_target_starts_nothing(self):
        decision = decide(snapshot(at(6, 0), floors={"bath": floor(target=None)}), Memory())
        self.assertEqual(decision.commands, ())
        self.assertTrue(decision.floors["bath"].skipped)

    def test_a_floor_whose_target_went_missing_is_still_switched_off_after_the_window(self):
        for before in (HEATING, FloorMemory()):  # we heated it; it was on when we first saw it inside the window
            with self.subTest(before=before):
                inside, memory = floors(at(6, 55), before, value=33.0, on=True, target=None)
                self.assertEqual(inside.commands, ())
                after, memory = floors(at(7, 0), memory, value=33.0, on=True, target=None)
                self.assertEqual((after.commands, after.floors["bath"].skipped), ((OFF,), "target missing"))
                again, memory = floors(at(7, 5), memory, value=33.0, on=True, target=None)  # the command was lost
                self.assertEqual(again.commands, (OFF,))

    def test_a_floor_without_a_target_switched_on_by_hand_after_the_window_is_left_alone(self):
        self.assertEqual(floors(at(19, 0), FloorMemory(), on=True, target=None)[0].commands, ())

    def test_a_run_whose_window_is_no_longer_known_is_ended_and_taken_up_again(self):
        unknown = settings(floors=None)
        decision, memory = floors(at(6, 0), HEATING, unknown, value=30.0, on=True)
        self.assertEqual((decision.commands, decision.floors["bath"].skipped), ((OFF,), "setting missing"))
        self.assertEqual(floors(at(6, 5), memory, unknown, value=30.0, on=False)[0].commands, ())
        self.assertEqual(floors(at(6, 10), memory, value=30.0, on=False)[0].commands, (ON,))  # known again

    def test_a_floor_we_do_not_heat_is_left_alone_while_the_window_is_not_known(self):
        self.assertEqual(floors(at(6, 0), FloorMemory(), settings(floors=None), on=True)[0].commands, ())

    def test_missing_settings_skip_the_rule(self):
        decision = decide(snapshot(at(6, 0), settings=settings(floors=None), floors={"bath": floor()}), Memory())
        self.assertEqual(decision.commands, ())
        self.assertTrue(decision.floors["bath"].skipped)


def water(now, mode=Mode.HEATING, offset=0.0, memory=WaterMemory()):
    decision = decide(snapshot(now, water=Water(mode=mode, offset=offset, low=-10.0, high=10.0)),
                      Memory(water=memory))
    return decision, decision.memory.water


class WaterTest(unittest.TestCase):
    def test_inside_the_window_of_the_season_the_offset_is_its_value(self):
        self.assertEqual(water(at(2, 0))[0].commands, (SetWaterOffset("water", 3.0),))
        self.assertEqual(water(at(1, 0), Mode.COOLING)[0].commands, (SetWaterOffset("water", -3.0),))

    def test_outside_the_window_the_offset_is_zero(self):
        self.assertEqual(water(at(7, 0), offset=3.0)[0].commands, (SetWaterOffset("water", 0.0),))
        # the window of the heating starts at 02:00
        self.assertEqual(water(at(1, 0), offset=3.0)[0].commands, (SetWaterOffset("water", 0.0),))
        self.assertEqual(water(at(6, 30), Mode.COOLING, offset=-3.0)[0].commands, (SetWaterOffset("water", 0.0),))

    def test_an_offset_that_is_right_gets_no_command(self):
        self.assertEqual(water(at(3, 0), offset=3.0)[0].commands, ())
        self.assertEqual(water(at(12, 0), offset=0.0)[0].commands, ())

    def test_the_value_stays_inside_the_range_of_the_pump(self):
        far = dataclasses.replace(WATER, heating=WaterWindow(T(2, 0), T(7, 0), 12.0))
        decision = decide(snapshot(at(3, 0), settings=settings(water=far),
                                   water=Water(mode=Mode.HEATING, offset=0.0, low=-10.0, high=10.0)), Memory())
        self.assertEqual(decision.commands, (SetWaterOffset("water", 10.0),))

    def test_the_last_offset_seen_is_remembered(self):
        self.assertEqual(water(at(3, 0), offset=3.0)[1], WaterMemory(last_offset=3.0, alerted=False))

    def test_an_unreachable_pump_inside_the_window_alerts_nothing(self):
        decision, memory = water(at(3, 0), offset=None, memory=WaterMemory(last_offset=3.0))
        self.assertEqual((decision.commands, memory), ((), WaterMemory(last_offset=3.0)))
        self.assertTrue(decision.water.skipped)

    def test_an_unreachable_pump_left_with_an_offset_after_the_window_alerts_once(self):
        for lost in (dict(offset=None), dict(mode=None, offset=None)):
            with self.subTest(lost=lost):
                decision, memory = water(at(7, 0), memory=WaterMemory(last_offset=3.0), **lost)
                (alert,) = decision.commands
                self.assertIsInstance(alert, Alert)
                self.assertEqual((alert.rule, alert.key), ("water", STUCK))
                self.assertIn("3", alert.message)
                self.assertTrue(memory.alerted)
                self.assertEqual(water(at(7, 30), memory=memory, **lost)[0].commands, ())

    def test_an_unreachable_pump_inside_either_window_alerts_nothing(self):
        # the season is unknown without the pump: 01:00 is inside the cooling window only, 06:30 the heating one
        for now in (at(1, 0), at(6, 30)):
            with self.subTest(now=now):
                decision, memory = water(now, mode=None, offset=None, memory=WaterMemory(last_offset=3.0))
                self.assertEqual((decision.commands, memory.alerted), ((), False))

    def test_a_pump_lost_with_no_offset_alerts_nothing(self):
        for last in (0.0, None):
            with self.subTest(last=last):
                self.assertEqual(water(at(12, 0), offset=None, memory=WaterMemory(last_offset=last))[0].commands, ())

    def test_a_pump_that_is_back_clears_the_alert_and_gets_its_value(self):
        decision, memory = water(at(9, 0), offset=3.0, memory=WaterMemory(last_offset=3.0, alerted=True))
        self.assertEqual(set(decision.commands), {SetWaterOffset("water", 0.0), ClearAlert("water", STUCK)})
        self.assertEqual(memory, WaterMemory(last_offset=3.0, alerted=False))

    def test_missing_settings_or_no_pump_skip_the_rule(self):
        no_settings = decide(snapshot(at(3, 0), settings=settings(water=None),
                                      water=Water(mode=Mode.HEATING, offset=0.0, low=-10.0, high=10.0)), Memory())
        self.assertEqual(no_settings.commands, ())
        self.assertTrue(no_settings.water.skipped)
        self.assertEqual(decide(snapshot(at(3, 0)), Memory()).commands, ())  # a snapshot without the pump


def rail(temperature=25.0, humidity=75.0, hall_temperature=23.0, hall_humidity=50.0, on=False,
         changed_ago=86400.0, age=0.0, **changes):
    values = dict(
        temperature=None if temperature is None else Reading(temperature, age),
        humidity=None if humidity is None else Reading(humidity, age),
        hall_temperature=hall_temperature, hall_humidity=hall_humidity, on=on, changed_ago=changed_ago)
    values.update(changes)
    decision = decide(snapshot(at(12, 0), rail=Rail(**values)), Memory())
    return decision


RAIL_ON, RAIL_OFF = SetRail("rail", True), SetRail("rail", False)


def converted(humidity, temperature, hall_temperature):
    """The reading a hygrometer would show for the same moisture at the hall's temperature (Magnus)."""
    def saturation(t):
        return 6.112 * math.exp(17.62 * t / (243.12 + t))
    return humidity * saturation(temperature) / saturation(hall_temperature)


class RailTest(unittest.TestCase):
    def test_a_cool_wet_rail_is_switched_on(self):
        self.assertEqual(rail(humidity=60.1).commands, (RAIL_ON,))  # above the hall's 50 by more than 10
        self.assertTrue(rail(humidity=60.1).rail.wet)

    def test_a_rail_not_wetter_than_the_margin_stays_off(self):
        decision = rail(temperature=23.0, humidity=60.0)
        self.assertEqual((decision.commands, decision.rail.wet), ((), False))

    def test_a_warm_rail_counts_as_wet_by_the_converted_humidity(self):
        # at 32 °C the sensor shows 52 %: only 2 above the hall, yet the same air at 23 °C would show far more
        self.assertGreater(converted(52.0, 32.0, 23.0), 50.0 + RAIL.margin_warm)
        self.assertEqual(rail(temperature=32.0, humidity=52.0).commands, (RAIL_ON,))

    def test_a_reading_below_the_hall_is_never_wet(self):
        # drier than the hall switches nothing on, whatever the conversion says
        self.assertGreater(converted(49.0, 32.0, 23.0), 50.0 + RAIL.margin_warm)
        decision = rail(temperature=32.0, humidity=49.0)
        self.assertEqual((decision.commands, decision.rail.wet), ((), False))

    def test_without_the_hall_sensor_wet_is_the_fallback_limit(self):
        self.assertEqual(rail(humidity=60.1, hall_humidity=None).commands, (RAIL_ON,))
        self.assertEqual(rail(humidity=60.0, hall_humidity=None).commands, ())
        self.assertEqual(rail(humidity=60.1, hall_temperature=None).commands, (RAIL_ON,))  # raw difference still works

    def test_a_rail_warmer_than_the_lower_threshold_is_not_switched_on(self):
        self.assertEqual(rail(temperature=32.1).commands, ())
        self.assertEqual(rail(temperature=32.0).commands, (RAIL_ON,))

    def test_the_rail_is_switched_off_at_the_upper_threshold_and_not_before(self):
        self.assertEqual(rail(temperature=39.0, on=True, changed_ago=600.0).commands, (RAIL_OFF,))
        self.assertEqual(rail(temperature=38.9, on=True, changed_ago=600.0).commands, ())

    def test_the_rail_is_switched_off_after_the_longest_run(self):
        longest = RAIL.tuning.max_on
        self.assertEqual(rail(temperature=36.0, on=True, changed_ago=longest).commands, (RAIL_OFF,))
        self.assertEqual(rail(temperature=36.0, on=True, changed_ago=longest - 1).commands, ())

    def test_the_rail_rests_between_two_runs(self):
        rest = RAIL.tuning.rest
        self.assertEqual(rail(changed_ago=rest - 1).commands, ())
        self.assertEqual(rail(changed_ago=rest).commands, (RAIL_ON,))

    def test_a_missing_or_stale_sensor_switches_off_and_never_on(self):
        stale = RAIL.tuning.stale
        for lost in (dict(temperature=None), dict(age=stale)):
            with self.subTest(lost=lost):
                self.assertEqual(rail(on=True, changed_ago=600.0, **lost).commands, (RAIL_OFF,))
                self.assertEqual(rail(on=False, **lost).commands, ())
        self.assertEqual(rail(age=stale - 1).commands, (RAIL_ON,))

    def test_a_sensor_is_fresh_when_either_of_its_readings_is(self):
        one_fresh = Rail(Reading(25.0, RAIL.tuning.stale), Reading(75.0, 0.0), 23.0, 50.0, False, 86400.0)
        decision = decide(snapshot(at(12, 0), rail=one_fresh), Memory())
        self.assertEqual(decision.commands, (RAIL_ON,))

    def test_the_safety_limit_switches_off(self):
        hot = dataclasses.replace(RAIL, high=60.0)  # an upper threshold set above the safety limit
        limit = Rail(Reading(RAIL.tuning.safety, 0.0), Reading(40.0, 0.0), 23.0, 50.0, True, 600.0)
        decision = decide(snapshot(at(12, 0), settings=settings(rail=hot), rail=limit), Memory())
        self.assertEqual(decision.commands, (RAIL_OFF,))

    def test_an_unreachable_plug_or_missing_settings_skip_the_rule(self):
        self.assertEqual(rail(on=None, changed_ago=None).commands, ())
        self.assertTrue(rail(on=None, changed_ago=None).rail.skipped)
        wet = Rail(Reading(25.0, 0.0), Reading(75.0, 0.0), 23.0, 50.0, False, 86400.0)
        skipped = decide(snapshot(at(12, 0), settings=settings(rail=None), rail=wet), Memory())
        self.assertEqual(skipped.commands, ())
        self.assertTrue(skipped.rail.skipped)

    def test_a_rail_that_is_on_without_its_settings_is_switched_off(self):
        # without the upper temperature nothing but the plug's owner would end the heating
        cool = Rail(Reading(25.0, 0.0), Reading(75.0, 0.0), 23.0, 50.0, True, 60.0)
        decision = decide(snapshot(at(12, 0), settings=settings(rail=None), rail=cool), Memory())
        self.assertEqual((decision.commands, decision.rail.skipped), ((RAIL_OFF,), "setting missing"))


class TogetherTest(unittest.TestCase):
    def test_every_command_names_its_rule(self):
        decision = decide(
            snapshot(at(3, 10), floors={"bath": floor()},
                     water=Water(mode=Mode.HEATING, offset=0.0, low=-10.0, high=10.0),
                     rail=Rail(Reading(25.0, 0.0), Reading(75.0, 0.0), 23.0, 50.0, False, 86400.0)),
            Memory())
        self.assertEqual({command.rule for command in decision.commands}, {"floors", "water", "rail"})


if __name__ == "__main__":
    unittest.main()
