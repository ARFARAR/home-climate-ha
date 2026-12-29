"""Promises of the climate core for the preheat of a room: its target, where it begins and how long it lasts."""
import dataclasses
import datetime
import unittest

from home_climate.climate import Memory, Mode, Room, RoomMemory, Settings, Snapshot, Unit, decide

T = datetime.time
NIGHT = datetime.date(2027, 1, 15)  # the evening the night starts on
MORNING = NIGHT + datetime.timedelta(days=1)
NIGHT_START, DAY_START, SET_START, PRECOOL_START = T(23, 0), T(7, 0), T(5, 30), T(4, 0)
HEAT_DAY, HEAT_NIGHT, COOL, BOOST, PRECOOL_BOOST = 22, 18, 21, 3, -1
CHARGED = HEAT_DAY + BOOST  # the target inside the user's preheat window
SETTINGS = Settings(night_start=NIGHT_START, day_start=DAY_START, preheat_start=SET_START,
                    precool_start=PRECOOL_START, preheat_boost=BOOST, precool_boost=PRECOOL_BOOST)


def room(computed=None, preheat=True, waits=False):
    return Room(heat_day=HEAT_DAY, heat_night=HEAT_NIGHT, cool=COOL, preheat=preheat, air=None, panel=21.0,
                unit=Unit(setpoint=HEAT_NIGHT, low=16, high=26), preheat_start=computed, preheat_waits=waits)


def decided(time, computed=None, memory=Memory(), day=MORNING, mode=Mode.HEATING, preheat=True, settings=SETTINGS,
            waits=False):
    now = datetime.datetime.combine(day, time)
    rooms = {"bedroom": room(computed, preheat, waits)}
    return decide(Snapshot(now=now, mode=mode, settings=settings, rooms=rooms), memory)


def target(*args, **kwargs):
    return decided(*args, **kwargs).report["bedroom"].target


class PreheatTargetTest(unittest.TestCase):
    def test_a_room_takes_no_computed_start_by_default(self):
        self.assertIsNone(Room(heat_day=HEAT_DAY, heat_night=HEAT_NIGHT, cool=COOL, preheat=True, air=None,
                               panel=21.0, unit=None).preheat_start)

    def test_inside_the_users_window_the_boost_is_added(self):
        self.assertEqual(target(T(5, 30)), CHARGED)
        self.assertEqual(target(T(6, 59)), CHARGED)
        self.assertEqual(target(T(6, 59), T(4, 0)), CHARGED)

    def test_before_the_users_start_a_computed_preheat_has_no_boost(self):
        self.assertEqual(target(T(4, 0), T(4, 0)), HEAT_DAY)
        self.assertEqual(target(T(5, 29), T(4, 0)), HEAT_DAY)
        self.assertEqual(target(T(5, 30), T(4, 0)), CHARGED)

    def test_without_a_computed_start_it_begins_at_the_users(self):
        self.assertEqual(target(T(5, 29)), HEAT_NIGHT)
        self.assertEqual(target(T(5, 30)), CHARGED)

    def test_a_computed_start_longer_before_day_start_begins_it_earlier(self):
        self.assertEqual(target(T(3, 59), T(4, 0)), HEAT_NIGHT)
        self.assertEqual(target(T(4, 0), T(4, 0)), HEAT_DAY)

    def test_a_computed_start_shorter_before_day_start_leaves_the_users(self):
        self.assertEqual(target(T(5, 29), T(6, 30)), HEAT_NIGHT)
        self.assertEqual(target(T(5, 30), T(6, 30)), CHARGED)

    def test_a_computed_start_before_midnight_is_the_longer_one(self):
        self.assertEqual(target(T(23, 29), T(23, 30), day=NIGHT), HEAT_NIGHT)
        self.assertEqual(target(T(23, 30), T(23, 30), day=NIGHT), HEAT_DAY)
        self.assertEqual(target(T(2, 0), T(23, 30)), HEAT_DAY)

    def test_a_computed_start_at_day_start_is_no_longer_preheat(self):
        self.assertEqual(target(T(5, 29), DAY_START), HEAT_NIGHT)
        self.assertEqual(target(T(5, 30), DAY_START), CHARGED)

    def test_the_day_follows_the_preheat(self):
        self.assertEqual(target(T(7, 0), T(4, 0)), HEAT_DAY)
        self.assertEqual(target(T(12, 0), T(4, 0)), HEAT_DAY)

    def test_a_room_without_preheat_takes_no_computed_start(self):
        self.assertEqual(target(T(6, 0), T(4, 0), preheat=False), HEAT_NIGHT)

    def test_cooling_takes_no_computed_start(self):
        self.assertEqual(target(T(3, 0), T(2, 0), mode=Mode.COOLING), COOL)
        self.assertEqual(target(T(4, 30), T(2, 0), mode=Mode.COOLING), COOL + PRECOOL_BOOST)


class PreheatLastsTest(unittest.TestCase):
    """A preheat that has begun lasts until day start, whatever later snapshots bring."""

    def begun(self):
        decision = decided(T(4, 0), T(4, 0))
        self.assertEqual(decision.report["bedroom"].target, HEAT_DAY)
        return decision.memory

    def test_the_memory_keeps_the_end_of_a_begun_preheat(self):
        self.assertEqual(self.begun().rooms["bedroom"].preheat_until, datetime.datetime.combine(MORNING, DAY_START))

    def test_a_preheat_begun_before_midnight_ends_at_the_next_day_start(self):
        memory = decided(T(23, 30), T(23, 30), day=NIGHT).memory
        self.assertEqual(memory.rooms["bedroom"].preheat_until, datetime.datetime.combine(MORNING, DAY_START))

    def test_a_room_outside_a_preheat_remembers_none(self):
        for time in (T(3, 0), T(12, 0)):
            with self.subTest(time=time):
                memory = decided(time, T(4, 0)).memory
                self.assertIsNone(memory.rooms.get("bedroom", RoomMemory()).preheat_until)

    def test_a_later_start_does_not_end_it(self):
        self.assertEqual(target(T(4, 5), T(5, 0), self.begun()), HEAT_DAY)

    def test_a_start_that_is_gone_does_not_end_it(self):
        self.assertEqual(target(T(4, 5), None, self.begun()), HEAT_DAY)
        self.assertEqual(target(T(5, 29), None, self.begun()), HEAT_DAY)

    def test_only_a_plan_that_says_there_is_time_puts_it_off(self):
        put_off = decided(T(4, 5), T(5, 0), self.begun(), waits=True)
        self.assertEqual(put_off.report["bedroom"].target, HEAT_NIGHT)
        self.assertEqual(target(T(4, 10), T(5, 0), put_off.memory), HEAT_NIGHT)
        self.assertEqual(target(T(5, 0), T(5, 0), put_off.memory), HEAT_DAY)
        self.assertEqual(target(T(4, 5), None, self.begun(), waits=True), HEAT_NIGHT)

    def test_nothing_puts_off_the_users_window(self):
        self.assertEqual(target(T(5, 30), None, self.begun(), waits=True), CHARGED)
        self.assertEqual(target(T(5, 45), T(6, 30), self.begun(), waits=True), CHARGED)

    def test_without_the_memory_the_same_snapshot_is_still_night(self):
        self.assertEqual(target(T(4, 5), T(5, 0)), HEAT_NIGHT)

    def test_it_ends_at_day_start_and_the_next_night_is_a_night_again(self):
        memory = decided(T(7, 0), None, self.begun()).memory
        self.assertIsNone(memory.rooms["bedroom"].preheat_until)
        tomorrow = MORNING + datetime.timedelta(days=1)
        self.assertEqual(target(T(4, 5), None, memory, day=tomorrow), HEAT_NIGHT)

    def test_a_memory_older_than_its_end_is_not_a_preheat(self):
        stale = Memory(rooms={"bedroom": RoomMemory(preheat_until=datetime.datetime.combine(MORNING, DAY_START))})
        tomorrow = MORNING + datetime.timedelta(days=1)
        self.assertEqual(target(T(4, 5), None, stale, day=tomorrow), HEAT_NIGHT)

    def test_a_day_start_moved_behind_the_clock_does_not_carry_it_into_the_next_night(self):
        moved = dataclasses.replace(SETTINGS, day_start=T(5, 45))  # the user's window is now 05:30–05:45
        end = datetime.datetime.combine(MORNING, DAY_START)
        decision = decided(T(6, 0), None, self.begun(), settings=moved)
        self.assertEqual(decision.memory.rooms["bedroom"].preheat_until, end)
        memory = decided(T(7, 0), None, decision.memory, settings=moved).memory
        self.assertIsNone(memory.rooms["bedroom"].preheat_until)
        self.assertEqual(target(T(23, 30), None, memory, settings=moved), HEAT_NIGHT)

    def test_a_begun_preheat_means_nothing_in_cooling(self):
        self.assertEqual(target(T(4, 5), None, self.begun(), mode=Mode.COOLING), COOL + PRECOOL_BOOST)
        self.assertEqual(target(T(3, 0), None, self.begun(), mode=Mode.COOLING), COOL)

    def test_a_room_without_preheat_begins_none(self):
        memory = decided(T(6, 0), T(4, 0), preheat=False).memory
        self.assertIsNone(memory.rooms.get("bedroom", RoomMemory()).preheat_until)


if __name__ == "__main__":
    unittest.main()
