"""Cuts the stream of samples into episodes: one subject on its way to one target, with its conditions and end."""
import dataclasses
import datetime
from collections.abc import Mapping
from typing import Any

REACHED = "reached"  # the value came to the target
ABANDONED = "abandoned"  # switched off, or the target moved away
TIMEOUT = "timeout"  # still short of the target after the longest run


@dataclasses.dataclass(frozen=True)
class Subject:
    """Anything with a value, a target and a direction."""

    value: float | None
    target: float | None
    on: bool
    heating: bool  # False: cooling


@dataclasses.dataclass(frozen=True)
class Sample:
    """All the journal is told about this moment."""

    now: datetime.datetime  # local wall clock
    subjects: Mapping[str, Subject]
    conditions: Mapping[str, float | None]
    actions: Mapping[str, Mapping[str, Any]]  # by subject; plain JSON types


@dataclasses.dataclass(frozen=True)
class Tuning:
    """Numbers of the journal."""

    start_gap: float = 0.5  # °C short of the target that opens; above the thermostat's hysteresis of 0.2
    max_hours: float = 12.0  # longer than any night window: an episode that old is a stuck one


@dataclasses.dataclass(frozen=True)
class OpenEpisode:
    """An episode in progress."""

    subject: str
    heating: bool
    started: datetime.datetime
    start_value: float
    first_target: float
    target: float
    value: float  # the last one seen
    extreme: float
    extreme_after: float  # seconds
    conditions_start: Mapping[str, float | None]
    sums: Mapping[str, float]  # of each condition over the samples that knew it
    counts: Mapping[str, int]  # of those samples; 0 for a condition never known
    action: Mapping[str, Any]


@dataclasses.dataclass(frozen=True)
class Episode:
    """A finished episode."""

    subject: str
    heating: bool
    started: datetime.datetime
    start_value: float
    first_target: float
    target: float  # the last one
    ended: datetime.datetime
    end_value: float
    outcome: str
    reached_after: float | None  # seconds; None unless reached
    extreme: float  # the furthest value in the episode's direction
    extreme_after: float  # seconds to the first sample that showed it
    conditions_start: Mapping[str, float | None]
    conditions_mean: Mapping[str, float | None]
    action: Mapping[str, Any]


def observe(opened: Mapping[str, OpenEpisode], sample: Sample,
            tuning: Tuning = Tuning()) -> tuple[dict[str, OpenEpisode], tuple[Episode, ...]]:
    """The episodes open after this sample and those it finished."""
    still, finished = {}, []
    for name in dict.fromkeys((*opened, *sample.subjects)):
        subject = sample.subjects.get(name)
        if subject is not None and (subject.value is None or subject.target is None):
            subject = None  # a gap in the data
        episode = opened.get(name)
        if episode is not None:
            outcome = _outcome(episode, subject, sample.now, tuning)
            if subject is not None:
                episode = _updated(episode, subject, sample)
            if outcome is None:
                still[name] = episode
                continue
            finished.append(_finished(episode, sample.now, outcome))
        if (subject is not None and subject.on
                and _beyond(subject.target, subject.value, subject.heating) >= tuning.start_gap):
            still[name] = _started(name, subject, sample)
    return still, tuple(finished)


def episode_to_json(episode: Episode) -> dict[str, Any]:
    """The episode as plain JSON types."""
    return {**dataclasses.asdict(episode),
            "started": episode.started.isoformat(), "ended": episode.ended.isoformat()}


def episode_from_json(stored: Mapping[str, Any]) -> Episode:
    """The episode `episode_to_json` made this of."""
    return Episode(**{**stored, "started": datetime.datetime.fromisoformat(stored["started"]),
                      "ended": datetime.datetime.fromisoformat(stored["ended"])})


def opened_to_json(opened: Mapping[str, OpenEpisode]) -> dict[str, dict[str, Any]]:
    """The open episodes as plain JSON types, by subject."""
    return {name: {**dataclasses.asdict(episode), "started": episode.started.isoformat()}
            for name, episode in opened.items()}


def opened_from_json(stored: Mapping[str, Mapping[str, Any]]) -> dict[str, OpenEpisode]:
    """The open episodes `opened_to_json` made this of."""
    return {name: OpenEpisode(**{**episode, "started": datetime.datetime.fromisoformat(episode["started"])})
            for name, episode in stored.items()}


def _beyond(value, other, heating):
    """How far the value is past the other in the direction of the episode; negative when short of it."""
    return value - other if heating else other - value


def _outcome(episode, subject, now, tuning):
    """How this sample ends the episode, None when it does not; `subject` is None in a gap."""
    if subject is not None:
        if _beyond(subject.target, episode.target, episode.heating) < 0:
            return ABANDONED  # before the value is looked at: beyond a target moved to it is no success
        if _beyond(subject.value, subject.target, episode.heating) >= 0:
            return REACHED
        if not subject.on:
            return ABANDONED
    return TIMEOUT if now - episode.started >= datetime.timedelta(hours=tuning.max_hours) else None


def _started(name, subject, sample):
    action = sample.actions.get(name, {})
    return _averaged(OpenEpisode(
        subject=name, heating=subject.heating, started=sample.now, start_value=subject.value,
        first_target=subject.target, target=subject.target, value=subject.value, extreme=subject.value,
        extreme_after=0.0, conditions_start=dict(sample.conditions), sums={}, counts={}, action=dict(action)),
        sample.conditions)


def _updated(episode, subject, sample):
    """The episode after a sample that was no gap."""
    episode = dataclasses.replace(episode, target=subject.target, value=subject.value)
    if _beyond(subject.value, episode.extreme, episode.heating) > 0:
        episode = dataclasses.replace(
            episode, extreme=subject.value, extreme_after=(sample.now - episode.started).total_seconds())
    return _averaged(episode, sample.conditions)


def _averaged(episode, conditions):
    """The episode with these conditions added to its sums."""
    sums, counts = dict(episode.sums), dict(episode.counts)
    for name, value in conditions.items():
        sums[name] = sums.get(name, 0.0) + (0.0 if value is None else value)
        counts[name] = counts.get(name, 0) + (value is not None)
    return dataclasses.replace(episode, sums=sums, counts=counts)


def _finished(episode, now, outcome):
    return Episode(
        subject=episode.subject, heating=episode.heating, started=episode.started, start_value=episode.start_value,
        first_target=episode.first_target, target=episode.target, ended=now, end_value=episode.value,
        outcome=outcome, reached_after=(now - episode.started).total_seconds() if outcome == REACHED else None,
        extreme=episode.extreme, extreme_after=episode.extreme_after, conditions_start=episode.conditions_start,
        conditions_mean={name: episode.sums[name] / count if count else None
                         for name, count in episode.counts.items()},
        action=episode.action)
