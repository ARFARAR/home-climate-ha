"""Promises of the episode journal."""
import dataclasses
import datetime
import json
import unittest

from home_climate.episodes import (
    Sample, Subject, Tuning, episode_from_json, episode_to_json, observe, opened_from_json, opened_to_json)

TUNING = Tuning()
START = datetime.datetime(2027, 1, 15, 5, 30)
STEP = 300  # seconds between two samples, the pace of the shell
TARGET = 24.0
COLD = TARGET - TUNING.start_gap  # just far enough from the target to open an episode
ACTION = {"setpoint": 26, "water_offset": 3.0, "version": "v1"}


def after(seconds):
    return START + datetime.timedelta(seconds=seconds)


def sample(seconds, value, target=TARGET, on=True, heating=True, conditions=None, name="hall", action=ACTION):
    subjects = {} if name is None else {name: Subject(value=value, target=target, on=on, heating=heating)}
    return Sample(now=after(seconds), subjects=subjects, conditions=conditions or {},
                  actions={} if name is None else {name: action})


def run(*samples, opened=None):
    """Feeds the samples in order; the episodes still open and all that were finished."""
    opened, finished = opened or {}, []
    for one in samples:
        opened, done = observe(opened, one)
        finished += done
    return opened, finished


class OpeningTest(unittest.TestCase):
    def test_a_value_short_of_the_target_by_the_gap_opens_an_episode(self):
        opened, finished = run(sample(0, COLD))
        self.assertEqual((list(opened), finished), (["hall"], []))

    def test_regulation_near_the_target_opens_nothing(self):
        opened, finished = run(sample(0, COLD + 0.01), sample(STEP, TARGET - 0.2), sample(2 * STEP, TARGET + 0.1))
        self.assertEqual((dict(opened), finished), ({}, []))

    def test_a_subject_that_is_off_opens_nothing(self):
        self.assertEqual(dict(run(sample(0, COLD - 3, on=False))[0]), {})

    def test_a_missing_value_or_target_opens_nothing(self):
        self.assertEqual(dict(run(sample(0, None))[0]), {})
        self.assertEqual(dict(run(sample(0, COLD, target=None))[0]), {})

    def test_cooling_opens_above_the_target(self):
        self.assertEqual(list(run(sample(0, TARGET + TUNING.start_gap, heating=False))[0]), ["hall"])
        self.assertEqual(dict(run(sample(0, COLD, heating=False))[0]), {})


class EndingTest(unittest.TestCase):
    def test_reaching_the_target_ends_the_episode_with_what_it_took(self):
        opened, (episode,) = run(sample(0, 22.0), sample(STEP, 23.0), sample(2 * STEP, 24.1))
        self.assertEqual(dict(opened), {})
        self.assertEqual(
            (episode.subject, episode.heating, episode.started, episode.start_value, episode.first_target,
             episode.target, episode.ended, episode.end_value, episode.outcome, episode.reached_after),
            ("hall", True, START, 22.0, TARGET, TARGET, after(2 * STEP), 24.1, "reached", 2 * STEP))
        self.assertEqual(episode.action, ACTION)

    def test_cooling_reaches_from_above(self):
        _, (episode,) = run(sample(0, 26.0, heating=False), sample(STEP, 24.0, heating=False))
        self.assertEqual((episode.outcome, episode.heating, episode.reached_after), ("reached", False, STEP))

    def test_switching_off_abandons_the_episode(self):
        _, (episode,) = run(sample(0, 22.0), sample(STEP, 22.5, on=False))
        self.assertEqual((episode.outcome, episode.reached_after, episode.end_value, episode.ended),
                         ("abandoned", None, 22.5, after(STEP)))

    def test_a_target_moved_away_abandons_and_is_not_a_success(self):
        # heating to 24 at 22.5 and the user lowers the target to 20: the value is beyond it, yet nothing was reached
        _, (episode,) = run(sample(0, 22.0), sample(STEP, 22.5, target=20.0))
        self.assertEqual((episode.outcome, episode.reached_after, episode.first_target, episode.target),
                         ("abandoned", None, TARGET, 20.0))

    def test_a_target_moved_further_keeps_the_episode_open(self):
        opened, finished = run(sample(0, 22.0), sample(STEP, 24.5, target=26.0))
        self.assertEqual((list(opened), finished), (["hall"], []))
        _, (episode,) = run(sample(2 * STEP, 26.0, target=26.0), opened=opened)
        self.assertEqual((episode.outcome, episode.first_target, episode.target, episode.reached_after),
                         ("reached", TARGET, 26.0, 2 * STEP))

    def test_an_episode_is_given_up_after_the_longest_run(self):
        limit = int(TUNING.max_hours * 3600)
        opened, finished = run(sample(0, 22.0), sample(limit - 1, 22.1))
        self.assertEqual(finished, [])
        _, (episode,) = run(sample(limit, 22.1), opened=opened)
        self.assertEqual((episode.outcome, episode.reached_after), ("timeout", None))

    def test_a_gap_in_the_data_is_not_an_event(self):
        gaps = (sample(STEP, None), sample(2 * STEP, 22.5, target=None), sample(3 * STEP, 0.0, name=None))
        opened, finished = run(sample(0, 22.0), *gaps)
        self.assertEqual((list(opened), finished), (["hall"], []))
        _, (episode,) = run(sample(4 * STEP, 24.0), opened=opened)
        self.assertEqual((episode.outcome, episode.reached_after), ("reached", 4 * STEP))

    def test_a_gap_sample_takes_no_part_in_the_mean_of_the_conditions(self):
        _, (episode,) = run(sample(0, 22.0, conditions={"outdoor": 9.0}),
                            sample(STEP, None, conditions={"outdoor": 100.0}),
                            sample(2 * STEP, 24.0, conditions={"outdoor": 7.0}))
        self.assertEqual(episode.conditions_mean, {"outdoor": 8.0})

    def test_a_gap_does_not_stop_the_timeout(self):
        limit = int(TUNING.max_hours * 3600)
        _, (episode,) = run(sample(0, 22.0), sample(limit, None))
        self.assertEqual((episode.outcome, episode.end_value), ("timeout", 22.0))  # the last value seen

    def test_a_new_episode_may_open_after_one_ended(self):
        opened, finished = run(sample(0, 22.0), sample(STEP, 24.0), sample(2 * STEP, 23.0))
        self.assertEqual((len(finished), list(opened)), (1, ["hall"]))


class RecordTest(unittest.TestCase):
    def test_the_extreme_and_the_time_to_it_describe_a_plateau(self):
        # a floor that rises to 31, stays there and is switched off: 31 after two steps, not after four
        _, (episode,) = run(sample(0, 25.0, target=35.0), sample(STEP, 29.0, target=35.0),
                            sample(2 * STEP, 31.0, target=35.0), sample(3 * STEP, 31.0, target=35.0),
                            sample(4 * STEP, 30.9, target=35.0, on=False))
        self.assertEqual((episode.extreme, episode.extreme_after, episode.outcome), (31.0, 2 * STEP, "abandoned"))

    def test_the_extreme_of_cooling_is_the_lowest(self):
        _, (episode,) = run(sample(0, 26.0, target=21.0, heating=False), sample(STEP, 23.0, target=21.0, heating=False),
                            sample(2 * STEP, 23.5, target=21.0, heating=False, on=False))
        self.assertEqual((episode.extreme, episode.extreme_after), (23.0, STEP))

    def test_conditions_are_kept_from_the_start_and_averaged_over_the_samples(self):
        _, (episode,) = run(
            sample(0, 22.0, conditions={"outdoor": 9.0, "water": 34.0, "cloud": None}),
            sample(STEP, 23.0, conditions={"outdoor": 8.0, "water": None, "cloud": None}),
            sample(2 * STEP, 24.0, conditions={"outdoor": 4.0, "water": 38.0, "cloud": None}))
        self.assertEqual(episode.conditions_start, {"outdoor": 9.0, "water": 34.0, "cloud": None})
        self.assertEqual(episode.conditions_mean, {"outdoor": 7.0, "water": 36.0, "cloud": None})

    def test_a_condition_that_appears_later_is_averaged_and_absent_from_the_start(self):
        _, (episode,) = run(sample(0, 22.0, conditions={"outdoor": 9.0}),
                            sample(STEP, 24.0, conditions={"outdoor": 7.0, "sun": 120.0}))
        self.assertEqual(episode.conditions_start, {"outdoor": 9.0})
        self.assertEqual(episode.conditions_mean, {"outdoor": 8.0, "sun": 120.0})

    def test_the_action_is_the_one_at_the_start(self):
        _, (episode,) = run(sample(0, 22.0), sample(STEP, 24.0, action={"setpoint": 22}))
        self.assertEqual(episode.action, ACTION)

    def test_subjects_are_independent(self):
        both = Sample(now=after(0), conditions={}, actions={},
                      subjects={"hall": Subject(22.0, TARGET, True, True), "floor": Subject(25.0, 35.0, True, True)})
        hall_done = dataclasses.replace(both, now=after(STEP), subjects={
            "hall": Subject(24.0, TARGET, True, True), "floor": Subject(27.0, 35.0, True, True)})
        opened, finished = run(both, hall_done)
        self.assertEqual(([episode.subject for episode in finished], list(opened)), (["hall"], ["floor"]))
        self.assertEqual(finished[0].action, {})  # the shell reported no action for it


class JsonTest(unittest.TestCase):
    def test_open_episodes_survive_json(self):
        opened, _ = run(sample(0, 22.0, conditions={"outdoor": 9.0, "cloud": None}), sample(STEP, 23.0))
        stored = json.loads(json.dumps(opened_to_json(opened)))
        self.assertEqual(opened_from_json(stored), opened)
        direct = run(sample(2 * STEP, 24.0), opened=opened)[1]
        restored = run(sample(2 * STEP, 24.0), opened=opened_from_json(stored))[1]
        self.assertEqual(restored, direct)

    def test_a_finished_episode_survives_json(self):
        _, (episode,) = run(sample(0, 22.0, conditions={"outdoor": 9.0, "cloud": None}), sample(STEP, 24.0))
        self.assertEqual(episode_from_json(json.loads(json.dumps(episode_to_json(episode)))), episode)


if __name__ == "__main__":
    unittest.main()
