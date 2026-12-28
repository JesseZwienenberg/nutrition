"""Buffs and debuffs under Home's stamina bar: what of last night is with him
today and what it usually does (buffs.py), and the labels (pages/home_bars.py)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from nicegui.testing import User

from nutrition import buffs, clock
from tests.test_round_trips import counting

TODAY = date(2026, 12, 28)


def iso(ago: int) -> str:
    return (TODAY - timedelta(days=ago)).isoformat()


def night(ago: int, hours: float = 7.5, score: int = 70, today: date = TODAY) -> dict:
    day = today - timedelta(days=ago)
    return {"day": day.isoformat(), "sleep_s": hours * 3600, "score": score,
            "start_local": f"{day - timedelta(days=1)} 23:30:00", "hrv": 60}


def level(ago: int, top: int) -> dict:
    return {"day": iso(ago), "bb_max": top}


def run(ago: int, at: str, minutes: int = 60) -> dict:
    return {"day": iso(ago), "start_local": f"{iso(ago)} {at}:00", "type_key": "running",
            "duration_s": minutes * 60, "elapsed_s": minutes * 60}


def bite(ago: int, at: str) -> dict:
    return {"day": iso(ago), "eaten_at": at, "energy_kcal": 400}


def active(nights, battery=(), entries=(), workouts=(), glasses=None, totals=None, since=""):
    return buffs.active(TODAY.isoformat(), nights, list(battery), list(entries),
                        list(workouts), glasses or {}, totals or {}, since)


def keys(found) -> list[str]:
    return [e.key for e in found]


def test_an_ordinary_night_has_no_labels_and_no_night_none():
    assert active([night(0)]) == []
    assert active([night(1, hours=5)]) == []              # last night is not in yet
    assert active([]) == []


def test_what_was_last_night():
    found = active([night(0, hours=5.87)], entries=[bite(1, "12:30"), bite(1, "22:10")],
                   workouts=[run(1, "20:00")])
    assert [(e.label, e.now) for e in found] == [
        ("Short night", "5 h 52 of sleep."),
        ("Late last bite", "You last ate 1 h 20 before you fell asleep."),
        ("Late training", "Your training ended 2 h 30 before you fell asleep.")]
    assert keys(active([night(0, score=80)])) == ["good"]
    assert keys(active([night(0, hours=6, score=85)])) == ["short"]     # one word
    drinks, = active([night(0)], glasses={iso(1): 2.0})
    assert drinks.now == "2 standard glasses last night."


def test_what_counts_as_training_and_from_when():
    late = run(1, "20:00")
    assert keys(active([night(0)], workouts=[late])) == ["training"]
    assert active([night(0)], workouts=[late], since=iso(0)) == []
    assert active([night(0)], workouts=[{**late, "type_key": "walking"}]) == []
    assert active([night(0)], workouts=[run(1, "10:00")]) == []


def _history(short_top: int, days: int = 20):
    """Every other night short, with that stamina after it; 80 after the others."""
    nights = [night(n, hours=5.5 if n % 2 == 0 else 7.5) for n in range(days, -1, -1)]
    return nights, [level(n, (short_top if n % 2 == 0 else 80) + n % 3)
                    for n in range(days, -1, -1)]


def test_the_arrow_follows_his_own_days():
    down, = active(*_history(60))
    assert down.direction == -1
    top = down.compared[0]
    assert (top.key, top.after, top.against) == ("top", 10, 10)          # not today
    assert active(*_history(95))[0].direction == 1
    assert active(*_history(80))[0].direction == 0                       # no difference


def test_no_arrow_on_few_days():
    few, = active(*_history(60, days=8))                                 # 4 against 4
    assert few.compared[0].clear and few.direction == 0
    none, = active(*_history(60, days=2))
    assert not none.compared[0].enough and none.direction == 0


def test_nights_after_a_drink_count_only_for_the_drinks():
    nights, battery = _history(60)
    glasses = {iso(n): 3.0 if n in (3, 5) else 0.0 for n in range(0, 22)}
    short, = active(nights, battery, glasses=glasses)
    assert short.compared[0].after == 8
    glasses[iso(1)] = 3.0
    short, drinks = active(nights, battery, glasses=glasses)
    assert (drinks.key, drinks.compared[0].after, drinks.compared[0].against) == (
        "drinks", 2, 18)


# --- on Home ----------------------------------------------------------------------
def _store(db, hours: float) -> None:
    today = clock.calendar_today()
    db.save_garmin("garmin_days", [{
        "day": today.isoformat(), "bb_latest": 50, "bb_max": 70, "bb_min": 20,
        "bb_charged": 40, "bb_drained": 42, "raw": "{}"}])
    row = night(0, hours=hours, today=today)
    row.pop("hrv")
    db.save_garmin("garmin_sleep", [{**row, "raw": "{}"}])


async def test_a_tap_shows_what_it_does(seeded, user: User):
    db, _ = seeded
    _store(db, 5.5)
    await user.open("/")
    await user.should_see(marker="effect-short")
    await user.should_not_see("5 h 30 of sleep.")
    user.find(marker="effect-short").click()
    await user.should_see("5 h 30 of sleep.")
    user.find(marker="effect-short").click()
    await user.should_not_see("5 h 30 of sleep.")


async def test_no_labels_after_an_ordinary_night(seeded, user: User):
    db, _ = seeded
    _store(db, 7.5)
    await user.open("/")
    await user.should_see(marker="bar-stamina")
    await user.should_not_see(marker="effect-short")


async def test_the_queries_do_not_grow_with_the_nights(seeded, user: User, monkeypatch):
    from nutrition.pages import home_bars
    db, _ = seeded
    _store(db, 5.5)
    await user.open("/")
    with counting() as all_of_it:
        await user.open("/")
    monkeypatch.setattr(home_bars, "_active", lambda *a: [])
    with counting() as without:
        await user.open("/")
    assert all_of_it["statements"] - without["statements"] == 6
