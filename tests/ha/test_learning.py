"""Learning in a real Home Assistant: it collects, learns apart from the rounds, survives a restart, and changes a
start only where the profile lets it."""
import asyncio
import copy
import datetime
import time

from homeassistant.util import dt as dt_util

from custom_components.home_climate import learned as learning
from custom_components.home_climate.const import DOMAIN
from custom_components.home_climate.inertia import History
from tests.house import HOUSE, seen
from tests.inertia_simulator import CONVECTOR, lived

KEY = f"{DOMAIN}_learned"
STEP = datetime.timedelta(minutes=5)
HALL = "living_room"
LESSON_WAITS = 200  # of 50 ms: a lesson runs in a thread and takes about a second


def house(**forecast):
    data = copy.deepcopy(HOUSE)
    data["rooms"][HALL]["forecast"].update(forecast)
    return data


def stored(days, **known):
    """The file of a living room that lived `days` until now."""
    history, moments = History(), lived(CONVECTOR, days)[0]
    for index, moment in enumerate(moments):
        history = history.with_row(dt_util.utcnow() - (len(moments) - index) * STEP, moment.room, bool(moment.heating),
                                   moment.outdoor, 100.0, None)
    data = learning.knowledge_to_json({HALL: learning.Knowledge(history=history, **known)})
    return {"version": 1, "minor_version": 1, "key": KEY, "data": data}


def shown(home):
    return home.status().attributes["forecast"][HALL]["learned"]


async def test_rounds_are_collected_and_survive_a_restart(home, hass_storage):
    entry = await home.set_up()
    await home.later(minutes=5)
    assert shown(home)["state"] == "collecting"
    await home.restart(entry, minutes=5)
    assert len(hass_storage[KEY]["data"][HALL]["history"]) == 2


async def test_a_lesson_is_learned_beside_the_rounds(home, hass_storage):
    hass_storage[KEY] = stored(8)
    entry = await home.set_up()
    for _wait in range(LESSON_WAITS):
        if entry.runtime_data.learning.knowledge[HALL].model is not None:
            break
        time.sleep(0.05)  # a real one: the clock of the event loop stands still
        await asyncio.sleep(0)
    await home.later(minutes=5)
    assert shown(home)["state"] == "learned"
    assert shown(home)["used"] is False
    await home.restart(entry, minutes=5)
    assert hass_storage[KEY]["data"][HALL]["model"] is not None
    assert shown(home)["state"] == "learned"


async def test_only_control_lets_the_learned_start_reach_the_room(home, hass_storage, monkeypatch):
    """23:35 and mild: the hand-given plan is hours away, the learned one says now."""
    await home.later(hours=17)
    now = dt_util.now()
    monkeypatch.setattr(learning, "learned_plans", lambda *_args, **_more: {HALL: {
        "free": 19.0, "needed": True, "start": now.isoformat(), "reachable": True, "skipped": None}})
    home.outdoor = 15.0
    home.show(**{"sensor.living_room_air": seen("22.0")})
    known = {"model": CONVECTOR, "usable": True, "error": 0.1, "learned_at": now, "tried_at": now}
    hass_storage[KEY] = stored(3, **known)
    entry = await home.set_up()
    await home.later(minutes=5)
    assert home.status().attributes["rooms"][HALL]["target"] == 18
    await home.options(entry, house(learning="control"))
    await home.later(minutes=5)
    assert home.status().attributes["rooms"][HALL]["target"] == 23


async def test_a_failure_of_learning_stops_neither_plans_nor_commands(home, monkeypatch):
    def broken(*_args, **_more):
        raise RuntimeError("broken")
    for name in ("noted", "learned_plans", "learned_attributes"):
        monkeypatch.setattr(learning, name, broken)
    await home.set_up()
    await home.turn("rooms", True)
    await home.later(minutes=5)
    assert home.status().state == "ok"
    assert home.calls
    assert home.status().attributes["forecast"][HALL]["skipped"] is None


async def test_a_file_that_cannot_be_read_is_left_as_it_is(home, hass_storage):
    broken = {"version": 1, "minor_version": 1, "key": KEY, "data": {HALL: {"history": 5}}}
    hass_storage[KEY] = copy.deepcopy(broken)
    entry = await home.set_up()
    await home.later(minutes=5)
    assert home.status().attributes["forecast"][HALL]["skipped"] is None
    await home.hass.config_entries.async_unload(entry.entry_id)
    assert hass_storage[KEY]["data"] == broken["data"]


async def test_a_house_that_does_not_learn_keeps_no_file(home, hass_storage):
    profile = house(learning="none")
    profile["rooms"]["bedroom"]["forecast"]["learning"] = "none"
    entry = await home.set_up(profile)
    await home.later(hours=2)
    assert "learned" not in home.status().attributes["forecast"][HALL]
    await home.hass.config_entries.async_unload(entry.entry_id)
    assert KEY not in hass_storage
