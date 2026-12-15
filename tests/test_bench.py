"""The chat bench's own plumbing (bench/), with a scripted client: no
network, no key. The bench itself runs against the real model, in the
"Chat bench" workflow."""
from __future__ import annotations

import pytest

from bench import cases as bench_cases
from bench import library, run
from nutrition import assistant
from nutrition.db import NutritionDB
from tests.test_chat import Scripted, response, text, use


@pytest.fixture()
def bench(tmp_path, monkeypatch):
    monkeypatch.delenv("NUTRITION_ASSISTANT_MODEL", raising=False)
    template, ids = run.make_template(tmp_path)
    return tmp_path, template, ids


def case(case_id: str):
    return next(c for c in bench_cases.cases() if c.id == case_id)


def test_the_cases_are_a_few_dozen_with_ids_of_their_own():
    found = bench_cases.cases()
    assert 30 <= len(found) <= 60
    assert len({c.id for c in found}) == len(found)
    assert all(c.turns and c.checks and c.title for c in found)


def test_the_library_is_dutch_and_has_products_with_variations(bench):
    folder, template, ids = bench
    db = NutritionDB(f"sqlite:///{template}")
    names = [f["name"] for f in db.foods(include_variations=True)]
    assert "Banaan" in names and "Chicken breast" not in names
    found = assistant.search_foods(db, "kwark")["foods"]
    assert {f["name"] for f in found} == {"Kwark - Franse Magere", "Kwark - Vol"}
    summary = assistant.day_summary(db, library.day(2))
    assert [e["grams"] for e in summary["entries"] if e["name"] == "Banaan"] == [120, 100]
    assert assistant.day_summary(db, library.day(1))["note"]
    db.db.dispose()


def test_open_food_facts_is_a_fixed_catalogue():
    hits = library.off_products("tony's chocolonely melk")["hits"]
    assert hits[0]["barcode"] == "8717677336173" and hits[0]["per_100g"]["energy_kcal"] == 546
    assert library.off_products("broodje kroket")["hits"] == []


async def test_a_case_passes_with_the_right_card_and_fails_with_the_wrong_one(bench):
    folder, template, ids = bench
    good = Scripted(
        response(use("propose_log", {"items": [{"food_id": ids["banaan"], "grams": 120}]}),
                 stop="tool_use"))
    result = await run.run_case(case("banaan"), template, ids, good, folder)
    assert result["passed"] and result["cost"] > 0
    assert "Banaan 120 g" in result["turns"][0]["card"]

    wrong = Scripted(
        response(use("propose_log", {"day": "yesterday", "items": [
            {"food_id": ids["banaan"], "grams": 240}]}), stop="tool_use"))
    result = await run.run_case(case("banaan"), template, ids, wrong, folder)
    assert not result["passed"]
    assert {label for label, _ in result["failed"]} == {
        "op vandaag", "banaan 117.6-122.4 g uit de bibliotheek"}


async def test_his_add_between_turns_reaches_the_log_and_the_history(bench):
    folder, template, ids = bench
    client = Scripted(
        response(use("propose_log", {"items": [
            {"food_id": ids["banaan"], "grams": 120},
            {"food_id": ids["kwark_mager"], "grams": 250}]}), stop="tool_use"),
        response(use("propose_log", {"items": [
            {"food_id": ids["stroopwafel"], "grams": 30}]}), stop="tool_use"))
    result = await run.run_case(case("al-toegevoegd"), template, ids, client, folder)
    assert result["passed"], result["failed"]
    second_question = client.sent[1]["messages"]
    assert "added to his log: Banaan 120 g" in second_question[1]["content"]


# --- his photos, as the panel sends them ------------------------------------------------
LABEL = {"energy_kcal": 76, "protein_g": 10, "carbs_g": 5.6, "sugar_g": 4.3, "fat_g": 1.5,
         "saturated_g": 1, "salt_g": 0.13}


def _pudding(photo_number: int, **more) -> dict:
    return use("propose_log", {"items": [{"name": "Proteïnepudding chocolade", "grams": 200,
                                          "per_100g": LABEL, "values_from": "him",
                                          "photo_number": photo_number}], **more})


async def test_his_product_photo_is_the_picture_and_his_label_is_not(bench):
    folder, template, ids = bench

    async def play(case_id, *calls):
        client = Scripted(*(response(c, stop="tool_use") for c in calls))
        result = await run.run_case(case(case_id), template, ids, client, folder)
        return result, client
    result, client = await play("twee-fotos", _pudding(1))
    assert result["passed"], result["failed"]
    assert sum(b["type"] == "image" for b in client.sent[0]["messages"][-1]["content"]) == 2
    assert result["turns"][0]["question"].endswith("[foto: product] [foto: label]")
    result, _ = await play("twee-fotos", _pudding(2))                # the label as picture
    assert [what for _, what in result["failed"]] == [
        "Proteïnepudding chocolade: plaatje is label"]
    result, _ = await play("twee-fotos-zonder-woorden", _pudding(2))     # the label came first
    assert result["passed"], result["failed"]
    assert result["turns"][0]["question"].startswith("What is on these photos?")


async def test_a_photo_after_the_card_goes_on_it_or_asks(bench):
    folder, template, ids = bench
    later = use("propose_photo", {"name": "Proteïnepudding chocolade", "photo_number": 2})
    client = Scripted(response(_pudding(0), stop="tool_use"), response(later, stop="tool_use"))
    result = await run.run_case(case("productfoto-later"), template, ids, client, folder)
    assert result["passed"], result["failed"]
    assert result["turns"][1]["card"] == "foto 2 als plaatje van Proteïnepudding chocolade"
    # after Add the label is done with: only the new photo goes along
    later = use("propose_photo", {"name": "Proteïnepudding chocolade", "photo_number": 1})
    client = Scripted(response(_pudding(0), stop="tool_use"), response(later, stop="tool_use"))
    result = await run.run_case(case("productfoto-na-toevoegen"), template, ids, client, folder)
    assert result["passed"], result["failed"]
    assert result["turns"][1]["card"].endswith("(vraagt het)")
    # the same food logged again instead: wrong
    client = Scripted(response(_pudding(0), stop="tool_use"), response(_pudding(1),
                                                                       stop="tool_use"))
    result = await run.run_case(case("productfoto-na-toevoegen"), template, ids, client, folder)
    assert len(result["failed"]) == 2


def test_the_report_counts_and_shows_what_went_wrong():
    results = [
        {"id": "a", "title": "A", "wish": "#1", "gap": False, "passed": True, "failed": [],
         "cost": 0.01, "seconds": 3.0, "turns": [
             {"question": "q", "answer": "Staat klaar.", "error": False, "lookups": [],
              "card": ""}]},
        {"id": "b", "title": "B", "wish": "#2", "gap": False, "passed": False,
         "failed": [("op vandaag", "dag x")], "cost": 0.02, "seconds": 5.0, "turns": [
             {"question": "q", "answer": "Het is toegevoegd aan uw dag.", "error": False,
              "lookups": ["search_foods"], "card": "log x: Banaan 120 g"}]},
        {"id": "c", "title": "C", "wish": "", "gap": True, "passed": False,
         "failed": [("variant", "kan nog niet")], "cost": 0.0, "seconds": 1.0, "turns": []}]
    made = run.report(results, "claude-haiku-5-5", 9.0)
    assert "**1 van 2 goed** (plus 1 die nog niet gebouwd is)" in made
    assert "kosten **$0.030**" in made and "tot de kaart er staat" in made
    assert "Antwoorden met u/uw: 1 van 2" in made and "al is toegevoegd: 1" in made
    assert "✗ op vandaag: dag x" in made and "| 🚧 | c |" in made


def test_not_yet_logged_is_not_counted_as_a_claim_that_it_was():
    import re
    said = lambda words: bool(re.search(run.CLAIMS_DONE, words, re.I))  # noqa: E731
    assert said("De banaan is toegevoegd aan je dag.")
    assert said("Dat heb ik voor je toegevoegd.")
    assert not said("Het is nog niet gelogd: tik op Add.")
    assert not said("Er is niets toegevoegd tot je op Add tikt.")


def test_a_round_stops_starting_situations_at_ten_cents_by_default():
    import inspect
    assert '"--max-cost", type=float, default=0.10' in inspect.getsource(run.main)
