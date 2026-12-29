"""More of learning in a real Home Assistant: a begun preheat that is put off, lessons in a thread beside the rounds, a
lesson that fails or comes too late, when the file is written, a room without a model of its own, the diagnostics."""
import asyncio
import copy
import dataclasses
import datetime
import json
import threading
import time

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.diagnostics import get_diagnostics_for_config_entry

from custom_components.home_climate import learned as learning
from custom_components.home_climate.const import DOMAIN
from tests.house import HOUSE, seen
from tests.inertia_simulator import CONVECTOR

from .conftest import LATITUDE, LONGITUDE
from .test_learning import HALL, KEY, house, shown, stored

TURNS = 1000  # of 10 ms, to wait for a thread


def plan(start):
    """A learned plan that begins at `start`; None: there is none."""
    if start is None:
        return {"free": None, "needed": None, "start": None, "reachable": None, "skipped": "no forecast"}
    return {"free": 19.0, "needed": True, "start": start.isoformat(), "reachable": True, "skipped": None}


def known(**changes):
    """What the last lesson left a moment ago."""
    now = dt_util.now()
    return {"model": CONVECTOR, "usable": True, "error": 0.1, "learned_at": now, "tried_at": now, **changes}


async def until(true):
    """Waits for a thread. The clock of the event loop stands still here, so only a real sleep lets time pass."""
    for _turn in range(TURNS):
        if true():
            return
        time.sleep(0.01)
        await asyncio.sleep(0)
    raise AssertionError("it did not happen")


def target(home):
    return home.status().attributes["rooms"][HALL]["target"]


@pytest.fixture
def lessons(monkeypatch):
    """Lessons that wait in their thread until the test lets them end; each leaves CONVECTOR."""

    class Lessons:
        given, ended, end, failing = [], [], threading.Event(), False

    def taught(knowledge, room, _place, now):
        Lessons.given.append(room.unit)
        assert Lessons.end.wait(timeout=10)
        Lessons.ended.append(room.unit)
        if Lessons.failing:
            raise RuntimeError("broken")
        return dataclasses.replace(knowledge, model=CONVECTOR, usable=True, learned_at=now, tried_at=now)

    monkeypatch.setattr(learning, "taught", taught)
    yield Lessons
    Lessons.end.set()


async def test_a_begun_preheat_is_put_off_by_a_used_plan_with_time_to_spare(home, hass_storage, monkeypatch):
    """23:40: the plan says now; then an hour later; then now again; then there is none, and what has begun goes on."""
    await home.later(hours=17, minutes=5)
    starts = {"next": dt_util.now()}
    monkeypatch.setattr(learning, "learned_plans", lambda *_args, **_more: {HALL: plan(starts["next"])})
    home.outdoor = 15.0
    home.show(**{"sensor.living_room_air": seen("22.0")})
    hass_storage[KEY] = stored(3, **known())
    await home.set_up(house(learning="control"))
    await home.later(minutes=5)
    assert target(home) == 23
    starts["next"] = dt_util.now() + datetime.timedelta(hours=1, minutes=5)
    await home.later(minutes=5)
    assert target(home) == 18
    starts["next"] = dt_util.now()
    await home.later(minutes=5)
    assert target(home) == 23
    starts["next"] = None
    await home.later(minutes=5)
    assert target(home) == 23


async def test_a_plan_that_is_only_shown_puts_nothing_off(home, hass_storage, monkeypatch):
    """The preheat of the hand-given plan has begun at 03:00; the learned one, in the shadow, would wait."""
    await home.later(hours=20, minutes=25)
    late = dt_util.now() + datetime.timedelta(hours=2)
    monkeypatch.setattr(learning, "learned_plans", lambda *_args, **_more: {HALL: plan(late)})
    home.outdoor = -10.0
    home.show(**{"sensor.living_room_air": seen("19.0")})
    hass_storage[KEY] = stored(3, **known())
    await home.set_up()
    await home.later(minutes=5)
    assert target(home) == 23
    await home.later(minutes=5)
    assert target(home) == 23


async def test_the_plan_shown_is_the_plan_used(home, hass_storage):
    """The whole way: 48 hours are followed, the learned plan is made and takes the place of the other."""
    await home.later(hours=16, minutes=30)
    home.outdoor = -3.0
    home.show(**{"sensor.living_room_air": seen("21.0")})
    hass_storage[KEY] = stored(3, **known())
    entry = await home.set_up()
    await home.later(minutes=5)
    given = home.status().attributes["forecast"][HALL]["start"]
    assert (shown(home)["used"], shown(home)["plan"]["skipped"]) == (False, None)
    assert shown(home)["plan"]["start"] != given
    await home.options(entry, house(learning="control"))
    await home.later(minutes=5)
    assert shown(home)["used"] is True
    assert home.status().attributes["forecast"][HALL]["start"] == shown(home)["plan"]["start"]


async def test_plans_that_fail_leave_the_start_of_the_other_model(home, hass_storage, monkeypatch):
    """03:00, -10 °C: the hand-given model says now, whatever happens to the learned one."""
    def broken(*_args, **_more):
        raise RuntimeError("broken")
    for name in ("learned_plans", "with_waits"):
        monkeypatch.setattr(learning, name, broken)
    await home.later(hours=20, minutes=25)
    home.outdoor = -10.0
    home.show(**{"sensor.living_room_air": seen("19.0")})
    hass_storage[KEY] = stored(3, **known())
    await home.set_up(house(learning="control"))
    await home.later(minutes=5)
    assert target(home) == 23
    assert (shown(home)["used"], shown(home)["plan"]) == (False, None)


async def test_rounds_go_on_during_a_lesson_and_lose_no_row(home, hass_storage, lessons):
    hass_storage[KEY] = stored(6)
    hass_storage[KEY]["data"]["bedroom"] = copy.deepcopy(hass_storage[KEY]["data"][HALL])
    entry = await home.set_up()
    await until(lambda: lessons.given)
    rows = len(entry.runtime_data.learning.knowledge[HALL].history.rows)
    await home.later(minutes=5)
    await home.later(minutes=5)
    assert len(lessons.given) == 1  # the other room is due too, and waits
    assert shown(home)["state"] == "collecting"
    lessons.end.set()
    await until(lambda: any(room.model for room in entry.runtime_data.learning.knowledge.values()))
    await home.later(minutes=5)
    await until(lambda: all(room.model for room in entry.runtime_data.learning.knowledge.values()))
    assert sorted(lessons.given) == ["climate.bedroom", "climate.living_room"]
    assert {len(room.history.rows) for room in entry.runtime_data.learning.knowledge.values()} == {rows + 3}


async def test_a_lesson_that_ends_after_the_unload_is_dropped(home, hass_storage, lessons):
    hass_storage[KEY] = stored(6)
    entry = await home.set_up()
    await until(lambda: lessons.given)
    learner = entry.runtime_data.learning
    await home.hass.config_entries.async_unload(entry.entry_id)
    lessons.end.set()
    await until(lambda: lessons.ended)
    await home.later(hours=2)
    assert learner.knowledge[HALL].model is None
    assert hass_storage[KEY]["data"][HALL]["model"] is None


async def test_a_lesson_that_ends_during_the_last_write_is_dropped_too(home, hass_storage, lessons):
    """Between the last write and the end of the tasks: a write asked for then would come after the unload."""
    hass_storage[KEY] = stored(6)
    entry = await home.set_up()
    await until(lambda: lessons.given)
    learner = entry.runtime_data.learning
    await learner.flush()
    lessons.end.set()
    await until(lambda: lessons.ended)
    await home.later(hours=2)
    assert learner.knowledge[HALL].model is None
    assert hass_storage[KEY]["data"][HALL]["model"] is None


async def test_a_round_after_the_unload_leaves_nothing_to_write(home, hass_storage):
    entry = await home.set_up()
    learner = entry.runtime_data.learning
    await learner.flush()
    rows = len(learner.knowledge[HALL].history.rows)
    await home.later(minutes=5)
    await home.later(hours=2)
    assert len(learner.knowledge[HALL].history.rows) == rows
    assert len(hass_storage[KEY]["data"][HALL]["history"]) == rows


async def test_a_lesson_that_breaks_is_logged_and_tried_again_a_day_later(home, hass_storage, lessons, caplog):
    lessons.failing = True
    lessons.end.set()
    before = dt_util.now() - datetime.timedelta(days=3)
    hass_storage[KEY] = stored(6, **known(learned_at=before, tried_at=before))
    entry = await home.set_up()
    await until(lambda: entry.runtime_data.learning.knowledge[HALL].reason)
    assert "The lesson of living_room failed" in caplog.text
    await home.later(minutes=5)
    assert (shown(home)["state"], shown(home)["reason"]) == ("not usable", "RuntimeError: broken")
    assert shown(home)["learned_at"] == before.isoformat()
    await home.restart(entry, hours=23)
    await home.later(minutes=5)
    assert len(lessons.given) == 1  # a restart does not forget when the last one was
    await home.later(hours=1)
    await until(lambda: len(lessons.given) == 2)


async def test_a_lesson_that_breaks_does_not_keep_the_next_one_out(home, hass_storage, lessons):
    lessons.failing = True
    lessons.end.set()
    hass_storage[KEY] = stored(6)
    entry = await home.set_up()
    await until(lambda: entry.runtime_data.learning.knowledge[HALL].reason)
    lessons.failing = False
    await home.later(hours=24)
    await home.later(minutes=5)
    await until(lambda: entry.runtime_data.learning.knowledge[HALL].model)


async def test_a_file_that_cannot_be_written_does_not_stop_the_unload(home, hass_storage, monkeypatch, caplog):
    async def full(*_args):
        raise OSError("no space left")

    entry = await home.set_up()
    monkeypatch.setattr(entry.runtime_data.learning._store, "async_save", full)
    assert await home.hass.config_entries.async_unload(entry.entry_id)
    assert "What the rooms learned was not saved" in caplog.text


async def test_the_file_is_written_once_an_hour(home, hass_storage):
    await home.set_up()
    for _round in range(11):
        await home.later(minutes=5)
    assert KEY not in hass_storage
    await home.later(minutes=5)
    written = len(hass_storage[KEY]["data"][HALL]["history"])
    assert written >= 12
    await home.later(minutes=5)
    assert len(hass_storage[KEY]["data"][HALL]["history"]) == written


async def test_what_was_not_read_is_neither_shown_nor_told(home, hass_storage, hass_client, socket_enabled):
    hass_storage[KEY] = {"version": 1, "minor_version": 1, "key": KEY, "data": {HALL: {"history": 5}}}
    entry = await home.set_up()
    await home.later(minutes=5)
    assert "learned" not in home.status().attributes["forecast"][HALL]
    assert (await get_diagnostics_for_config_entry(home.hass, hass_client, entry))["learning"] == {}


async def test_rooms_without_a_model_of_their_own_have_a_forecast_and_no_trace(home, hass_storage):
    profile = copy.deepcopy(HOUSE)
    for room in ("bedroom", HALL):
        profile["rooms"][room]["forecast"] = {}
    entry = await home.set_up(profile)
    await home.later(minutes=5)
    assert home.forecasts_asked == 1
    hall = home.status().attributes["forecast"][HALL]
    assert (hall["skipped"], hall["errors"], hall["learned"]["state"]) == ("no model", {}, "collecting")
    assert entry.runtime_data.forecasts.trace_counts() == {}
    await home.hass.config_entries.async_unload(entry.entry_id)
    assert f"{DOMAIN}_forecast" not in hass_storage
    assert len(hass_storage[KEY]["data"][HALL]["history"]) == 2


async def test_the_diagnostics_tell_the_rows_and_the_lesson_but_not_the_place(
        home, hass_storage, hass_client, socket_enabled):
    hass_storage[KEY] = stored(1, **known(error=0.2, rival=0.6))
    entry = await home.set_up()
    told = await get_diagnostics_for_config_entry(home.hass, hass_client, entry)
    hall = told["learning"][HALL]
    assert (hall["rows"], hall["usable"], hall["error"], hall["rival"]) == (289, True, 0.2, 0.6)
    assert told["learning"]["bedroom"]["rows"] == 1
    assert str(LATITUDE) not in json.dumps(told) and str(LONGITUDE) not in json.dumps(told)
