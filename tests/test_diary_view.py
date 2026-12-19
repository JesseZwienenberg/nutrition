"""The Diary as photo cards or one row per day (the ``diary_view`` setting)."""
from __future__ import annotations

from nicegui.testing import User

from nutrition import clock, settings
from nutrition.pages import diary


def _marks(user: User, marker: str) -> list:
    return list(user.find(marker=marker).elements)


async def test_the_diary_opens_as_cards(seeded, user: User):
    await user.open("/diary")
    await user.should_see(marker="diary-day")
    await user.should_not_see(marker="diary-row")
    on, = _marks(user, "diary-view-cards")
    assert "on" in on.classes and on.props["aria-pressed"] == "true"


async def test_the_switch_gives_a_row_per_day_and_is_kept(seeded, user: User):
    db, _ = seeded
    import nutrition.main as main                    # the app's own database object
    await user.open("/diary")
    cards = len(_marks(user, "diary-day"))
    user.find(marker="diary-view-days").click()
    await user.should_see(marker="diary-row")
    await user.should_not_see(marker="diary-day")
    assert len(_marks(user, "diary-row")) == cards    # the same days
    assert settings.get_all(main.db, fresh=True)["diary_view"] == "days"
    on, = _marks(user, "diary-view-days")
    assert "on" in on.classes and on.props["aria-pressed"] == "true"
    await user.open("/diary")                        # kept
    await user.should_see(marker="diary-row")
    user.find(marker="diary-view-cards").click()
    await user.should_see(marker="diary-day")
    await user.should_not_see(marker="diary-row")
    assert settings.get_all(main.db, fresh=True)["diary_view"] == "cards"


async def test_a_row_has_the_grade_and_counts_the_photos_that_do_not_fit(
        db, user: User):
    food = db.upsert_food({"name": "Rijst", "energy_kcal": 130, "protein_g": 3,
                           "carbs_g": 28, "fat_g": 0.3})
    today = clock.today().isoformat()
    for _ in range(diary.ROW_PHOTOS + 3):
        db.add_entry(today, food, 100)
    settings.set_value(db, "diary_view", "days")
    await user.open("/diary")
    await user.should_see(marker="diary-row")
    await user.should_see(marker=f"grade-{today}")
    more, = _marks(user, f"more-{today}")
    assert more.text == "+3"
