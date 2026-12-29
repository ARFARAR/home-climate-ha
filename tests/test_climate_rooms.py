"""Promises of the climate core for rooms: windows, targets, the unit's setpoint, the air thermostat."""
import dataclasses
import datetime
import unittest

from home_climate.climate import (
    Memory, Mode, Reading, Room, RoomMemory, SetRoomSetpoint, Settings, Snapshot, Tuning, Unit, decide, inside)
from home_climate.thermal import Drive, Model, predict

T = datetime.time
DAY = datetime.date(2027, 1, 15)
NIGHT_START, DAY_START, PREHEAT_START, PRECOOL_START = T(23, 0), T(7, 0), T(5, 30), T(4, 0)
PREHEAT_BOOST, PRECOOL_BOOST = 2, -1
HEAT_DAY, HEAT_NIGHT, COOL = 24, 19, 21
LOW, HIGH = 16, 26  # the range the unit takes its setpoint from
TUNING = Tuning()
STALE = TUNING.stale + 1.0  # seconds: an air reading just too old to trust
NOON = T(12, 0)


def at(time, day=DAY):
    return datetime.datetime.combine(day, time)


def settings(**changes):
    values = dict(night_start=NIGHT_START, day_start=DAY_START, preheat_start=PREHEAT_START,
                  precool_start=PRECOOL_START, preheat_boost=PREHEAT_BOOST, precool_boost=PRECOOL_BOOST)
    values.update(changes)
    return Settings(**values)


def room(**changes):
    """A room without an air sensor whose unit already reports the day setpoint."""
    values = dict(heat_day=HEAT_DAY, heat_night=HEAT_NIGHT, cool=COOL, preheat=True, air=None, panel=23.0,
                  unit=Unit(setpoint=HEAT_DAY, low=LOW, high=HIGH))
    values.update(changes)
    return Room(**values)


def air_room(air, panel, setpoint=HEAT_DAY, age=0.0, **changes):
    return room(air=Reading(air, age), panel=panel, unit=Unit(setpoint=setpoint, low=LOW, high=HIGH), **changes)


def snapshot(time=NOON, mode=Mode.HEATING, **rooms):
    return Snapshot(now=at(time), mode=mode, settings=settings(), rooms=rooms)


def setpoints(decision):
    return {command.room: command.degrees for command in decision.commands
            if isinstance(command, SetRoomSetpoint)}


class WindowTest(unittest.TestCase):
    def test_a_window_holds_its_start_and_not_its_end(self):
        self.assertTrue(inside(T(0, 0), T(7, 0), T(0, 0)))
        self.assertTrue(inside(T(0, 0), T(7, 0), T(6, 59)))
        self.assertFalse(inside(T(0, 0), T(7, 0), T(7, 0)))

    def test_a_window_may_pass_midnight(self):
        for time, expected in ((T(23, 0), True), (T(3, 0), True), (T(7, 0), False), (T(12, 0), False),
                               (T(22, 59), False)):
            with self.subTest(time=time):
                self.assertEqual(inside(T(23, 0), T(7, 0), time), expected)

    def test_equal_start_and_end_is_no_window(self):
        self.assertFalse(inside(T(5, 0), T(5, 0), T(5, 0)))
        self.assertFalse(inside(T(5, 0), T(5, 0), T(12, 0)))


class TargetTest(unittest.TestCase):
    def target(self, time, mode=Mode.HEATING, **changes):
        decision = decide(snapshot(time, mode, bedroom=room(**changes)), Memory())
        return decision.report["bedroom"].target

    def test_heating_follows_day_and_night(self):
        self.assertEqual(self.target(T(12, 0)), HEAT_DAY)
        self.assertEqual(self.target(T(22, 59)), HEAT_DAY)
        self.assertEqual(self.target(T(23, 0)), HEAT_NIGHT)
        self.assertEqual(self.target(T(5, 29)), HEAT_NIGHT)
        self.assertEqual(self.target(T(7, 0)), HEAT_DAY)

    def test_preheat_is_the_day_setpoint_plus_the_boost(self):
        self.assertEqual(self.target(T(5, 30)), HEAT_DAY + PREHEAT_BOOST)
        self.assertEqual(self.target(T(6, 59)), HEAT_DAY + PREHEAT_BOOST)

    def test_a_room_without_preheat_keeps_the_night_setpoint_until_day_start(self):
        self.assertEqual(self.target(T(6, 0), preheat=False), HEAT_NIGHT)
        self.assertEqual(self.target(T(7, 0), preheat=False), HEAT_DAY)

    def test_cooling_adds_the_boost_inside_the_precool_window_only(self):
        self.assertEqual(self.target(T(12, 0), Mode.COOLING), COOL)
        self.assertEqual(self.target(T(3, 59), Mode.COOLING), COOL)
        self.assertEqual(self.target(T(4, 0), Mode.COOLING), COOL + PRECOOL_BOOST)
        self.assertEqual(self.target(T(7, 0), Mode.COOLING), COOL)


class UnitTest(unittest.TestCase):
    def test_a_unit_at_its_target_gets_no_command(self):
        decision = decide(snapshot(bedroom=room()), Memory())
        self.assertEqual(decision.commands, ())

    def test_a_unit_with_another_setpoint_gets_the_target(self):
        decision = decide(snapshot(T(23, 30), bedroom=room()), Memory())
        self.assertEqual(decision.commands, (SetRoomSetpoint("rooms", "bedroom", HEAT_NIGHT),))

    def test_the_setpoint_stays_inside_the_range_of_the_unit(self):
        high = decide(snapshot(T(6, 0), bedroom=room(heat_day=HIGH)), Memory())
        self.assertEqual(setpoints(high), {"bedroom": HIGH})  # 26 + 2 does not fit
        low = decide(snapshot(T(6, 0), Mode.COOLING, bedroom=room(cool=LOW)), Memory())
        self.assertEqual(setpoints(low), {"bedroom": LOW})

    def test_an_unreachable_unit_gets_no_command_and_the_report_says_so(self):
        decision = decide(snapshot(T(23, 30), bedroom=room(unit=None)), Memory())
        self.assertEqual(decision.commands, ())
        self.assertEqual(decision.report["bedroom"].target, HEAT_NIGHT)
        self.assertTrue(decision.report["bedroom"].skipped)

    def test_a_unit_that_reports_no_setpoint_is_skipped(self):
        decision = decide(snapshot(T(23, 30), bedroom=room(unit=Unit(setpoint=None, low=LOW, high=HIGH))), Memory())
        self.assertEqual(decision.commands, ())
        self.assertTrue(decision.report["bedroom"].skipped)

    def test_an_unknown_pump_mode_commands_no_room(self):
        decision = decide(snapshot(T(23, 30), None, bedroom=room()), Memory())
        self.assertEqual(decision.commands, ())
        self.assertTrue(decision.report["bedroom"].skipped)

    def test_a_missing_setpoint_commands_nothing(self):
        decision = decide(snapshot(T(23, 30), bedroom=room(heat_night=None)), Memory())
        self.assertEqual(decision.commands, ())
        self.assertTrue(decision.report["bedroom"].skipped)

    def test_each_room_is_decided_on_its_own(self):
        decision = decide(snapshot(T(23, 30), bedroom=room(), office=room(unit=None), guest=room()), Memory())
        self.assertEqual(setpoints(decision), {"bedroom": HEAT_NIGHT, "guest": HEAT_NIGHT})


class AirThermostatTest(unittest.TestCase):
    def step(self, memory=Memory(), time=NOON, mode=Mode.HEATING, **room_values):
        return decide(snapshot(time, mode, hall=air_room(**room_values)), memory)

    def test_heat_is_called_at_target_minus_the_hysteresis(self):
        just_above = self.step(air=HEAT_DAY - TUNING.hysteresis + 0.01, panel=22.0)
        self.assertFalse(just_above.memory.rooms["hall"].call)
        at_edge = self.step(air=HEAT_DAY - TUNING.hysteresis, panel=22.0)
        self.assertTrue(at_edge.memory.rooms["hall"].call)

    def test_heat_is_released_at_target_and_kept_in_between(self):
        calling = Memory(rooms={"hall": RoomMemory(call=True, since=at(T(11, 0)))})
        self.assertTrue(self.step(calling, air=HEAT_DAY - 0.05, panel=22.0).memory.rooms["hall"].call)
        self.assertFalse(self.step(calling, air=float(HEAT_DAY), panel=22.0).memory.rooms["hall"].call)

    def test_a_call_does_not_change_sooner_than_the_dwell(self):
        changed = at(NOON) - datetime.timedelta(seconds=TUNING.dwell - 1)
        calling = Memory(rooms={"hall": RoomMemory(call=True, since=changed)})
        early = self.step(calling, air=HEAT_DAY + 0.5, panel=22.0)
        self.assertEqual(early.memory.rooms["hall"], RoomMemory(call=True, since=changed, offset=0))
        on_time = Memory(rooms={"hall": RoomMemory(
            call=True, since=at(NOON) - datetime.timedelta(seconds=TUNING.dwell))})
        late = self.step(on_time, air=HEAT_DAY + 0.5, panel=22.0)
        self.assertEqual((late.memory.rooms["hall"].call, late.memory.rooms["hall"].since), (False, at(NOON)))

    def test_a_call_moves_the_setpoint_beyond_the_panel(self):
        # the panel reads 23.6: the unit at 24 would stop within half a degree; 24 + push is sent
        decision = self.step(air=23.5, panel=23.6)
        self.assertEqual(setpoints(decision), {"hall": round(23.6) + TUNING.push})
        self.assertEqual(decision.memory.rooms["hall"].offset, round(23.6) + TUNING.push - HEAT_DAY)

    def test_a_setpoint_already_beyond_the_panel_is_kept(self):
        decision = self.step(air=23.5, panel=HEAT_DAY - TUNING.margin)
        self.assertEqual(decision.commands, ())
        self.assertEqual(decision.memory.rooms["hall"].offset, 0)

    def test_a_release_moves_the_setpoint_below_the_panel(self):
        calling = Memory(rooms={"hall": RoomMemory(call=True, since=at(T(11, 0)), offset=2)})
        decision = self.step(calling, air=HEAT_DAY + 0.1, panel=23.6, setpoint=26)
        self.assertEqual(setpoints(decision), {"hall": round(23.6) - TUNING.push})
        self.assertEqual(decision.memory.rooms["hall"].offset, round(23.6) - TUNING.push - HEAT_DAY)

    def test_the_panel_reading_is_rounded_half_up(self):
        decision = self.step(air=22.5, panel=22.5, setpoint=20, heat_day=23)
        self.assertEqual(setpoints(decision), {"hall": 23 + TUNING.push})  # 22.5 rounds to 23, not to 22

    def test_a_call_with_a_panel_far_above_target_goes_to_the_top_of_the_range(self):
        # target 24, the wall behind the panel at 27.4: a setpoint near the target would leave the unit idle
        decision = self.step(air=23.5, panel=27.4, setpoint=24)
        self.assertEqual(setpoints(decision), {"hall": HIGH})
        self.assertEqual(decision.memory.rooms["hall"].offset, HIGH - HEAT_DAY)

    def test_a_stale_air_reading_gives_the_plain_target_and_keeps_the_call(self):
        calling = Memory(rooms={"hall": RoomMemory(call=True, since=at(T(11, 0)), offset=2)})
        decision = self.step(calling, air=23.0, panel=23.6, setpoint=26, age=STALE)
        self.assertEqual(setpoints(decision), {"hall": HEAT_DAY})
        self.assertEqual(decision.memory.rooms["hall"], RoomMemory(call=True, since=at(T(11, 0)), offset=0))
        self.assertFalse(decision.report["hall"].by_air)

    def test_an_air_reading_as_old_as_the_limit_is_still_trusted(self):
        decision = self.step(air=23.5, panel=23.6, age=TUNING.stale)
        self.assertTrue(decision.report["hall"].by_air)

    def test_a_lost_air_sensor_gives_the_plain_target_and_keeps_the_call(self):
        calling = Memory(rooms={"hall": RoomMemory(call=True, since=at(T(11, 0)), offset=2)})
        lost = room(air=None, panel=23.6, unit=Unit(setpoint=26, low=LOW, high=HIGH))
        decision = decide(snapshot(hall=lost), calling)
        self.assertEqual(setpoints(decision), {"hall": HEAT_DAY})
        self.assertEqual(decision.memory.rooms["hall"], RoomMemory(call=True, since=at(T(11, 0)), offset=0))

    def test_a_missing_panel_reading_gives_the_plain_target(self):
        decision = self.step(air=23.0, panel=None, setpoint=26)
        self.assertEqual(setpoints(decision), {"hall": HEAT_DAY})
        self.assertFalse(decision.report["hall"].by_air)

    def test_cooling_is_the_mirror(self):
        call = self.step(mode=Mode.COOLING, air=COOL + TUNING.hysteresis, panel=20.6, setpoint=COOL)
        self.assertTrue(call.memory.rooms["hall"].call)
        self.assertEqual(setpoints(call), {"hall": round(20.6) - TUNING.push})
        calling = Memory(rooms={"hall": RoomMemory(call=True, since=at(T(11, 0)), offset=-2)})
        release = self.step(calling, mode=Mode.COOLING, air=float(COOL), panel=20.6, setpoint=19)
        self.assertFalse(release.memory.rooms["hall"].call)
        self.assertEqual(setpoints(release), {"hall": round(20.6) + TUNING.push})

    def test_the_report_tells_what_was_decided(self):
        report = self.step(air=23.5, panel=23.6).report["hall"]
        self.assertEqual((report.target, report.call, report.by_air, report.setpoint, report.skipped),
                         (HEAT_DAY, True, True, round(23.6) + TUNING.push, None))


class DayTest(unittest.TestCase):
    """A simulated room under the thermostat: the air stays near target and the unit is not flooded."""

    HOURS = 1 / 12  # five minutes, the pace of the shell
    MODEL = Model(loss=0.05, heat=2.0, sun=None, base=0.0, error=0.0, steps=0)
    OUTDOOR = 5.0

    def test_a_day_holds_the_target_within_half_a_degree(self):
        air, unit, memory, commands, seen = 23.0, Unit(setpoint=HEAT_DAY, low=LOW, high=HIGH), Memory(), 0, []
        start = at(T(8, 0))
        for step in range(int(14 / self.HOURS)):  # 08:00 to 22:00, all of it day
            now = start + datetime.timedelta(hours=step * self.HOURS)
            hall = room(air=Reading(air, 0.0), panel=air, unit=unit)  # an ideal panel: it reads the air
            decision = decide(Snapshot(now=now, mode=Mode.HEATING, settings=settings(), rooms={"hall": hall}),
                              memory)
            memory = decision.memory
            for command in decision.commands:
                commands += 1
                unit = dataclasses.replace(unit, setpoint=command.degrees)
            heating = 1.0 if unit.setpoint > air else 0.0
            air, = predict(self.MODEL, air, [Drive(outdoor=self.OUTDOOR, heating=heating, sun=0.0)], self.HOURS)
            if now >= at(T(10, 0)):
                seen.append(air)
        self.assertGreater(min(seen), HEAT_DAY - 0.5)
        self.assertLess(max(seen), HEAT_DAY + 0.5)
        self.assertLess(commands, 14 * 8)  # far fewer than one command per call of the shell (12 an hour)


if __name__ == "__main__":
    unittest.main()
