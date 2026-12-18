"""What went wrong with "Voeg toe, kransjes van de PLUS" on 18 December, and
what was built for it: a link he pastes is read by the app itself; a product
that is not in the app's old list of a shop is looked for on the web before
it is estimated; a value a label or page does not say is named on the card
instead of being a quiet 0; the card has the shop's own name for the product;
and a question with a photo is answered by Balanced. Scripted client, the
page in the shape plus.nl had that day: no network, no key."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from nutrition import assistant, chat, chat_actions, importer, shops
from tests.test_chat import Scripted, instructions, response, text, use
from tests.test_shops import card, fetched, listed, looks_up  # noqa: F401 - listed: a fixture

LINK = ("https://www.plus.nl/product/"
        "feestelijk-plus-chocolade-musketkransjes-fairtrade-tray-200-g-866957")
PHOTO = "https://images.ctfassets.net/s0lod/866957_M/1a2b/866957.png"
ROWS = {"Vet": "20.7", "Waarvan verzadigd vet": "10.8", "Koolhydraten": "64.6",
        "Waarvan suikers": "37.5", "Vezels": "3.1", "Eiwitten": "5.1", "Zout": "0.33"}
# what the chat read in a search result that day: no protein among it
READ = {"energy_kcal": 471, "fat_g": 20.7, "carbs_g": 64.6, "sugar_g": 37.5}


def page(leave_out: tuple = ()) -> str:
    """Plus's page of the kransjes as text, its meta tags on top."""
    rows = "\n".join(f"| {name} | {amount} gram |  |" for name, amount in ROWS.items()
                     if name not in leave_out)
    return f"""---
canonical: {LINK}
meta-og:image: {PHOTO}
meta-og:url: {LINK}
---

# Feestelijk PLUS Chocolade musketkransjes fairtrade

Per Tray 200 g (per kilo €11.45)

2.

29

Toevoegen

### Voedingswaarden

Voedingswaarden per

100 gram

| Voedingsstof | Hoeveelheid | Referentie inname |
| --- | --- | --- |
| Energie KJ | 1976 kilojoule |  |
| Energie KC | 471 KC |  |
{rows}

### Wettelijke informatie
"""


def searched(url: str, tool: str = "propose_log", **item):
    """A reply in which web search found ``url`` and the chat made a card."""
    arguments = {"items": [{"grams": 200, **item}]} if tool == "propose_log" else item
    return NS(content=[
        NS(type="server_tool_use", id="srv_1", name="web_search",
           input={"query": "plus musketkransjes"}),
        NS(type="web_search_tool_result", tool_use_id="srv_1",
           content=[NS(type="web_search_result", url=url, title="Musketkransjes")]),
        use(tool, arguments)],
        stop_reason="tool_use",
        usage=NS(input_tokens=2000, output_tokens=100,
                 server_tool_use=NS(web_search_requests=1)))


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(chat._web, "off", False)


# --- a link he pastes --------------------------------------------------------------------
def test_which_links_in_his_words_are_a_shops_product():
    found = chat.his_links([f"Deze: {LINK}.", "en https://example.com/x en "
                            "(https://www.jumbo.com/producten/liga-krenten-208912STK)", None])
    assert found == {("plus", "866957"): LINK, ("jumbo", "208912STK"):
                     "https://www.jumbo.com/producten/liga-krenten-208912STK"}
    assert chat.his_links(["https://www.plus.nl/producten/koek", "geen link"]) == {}


async def test_a_link_he_pastes_is_read_by_the_app_without_a_search(seeded):
    """As on 18 December: the link alone, and the chat gives what it thinks
    the page says, with a note about a protein the page does have."""
    db, _ = seeded
    client = Scripted(card(name="Feestelijk PLUS Chocolade Musket", brand="PLUS", grams=200,
                           source_url=LINK.replace("www.", ""), values_from="web",
                           per_100g=READ, note="De pagina gaf geen eiwitwaarde, dus die "
                                               "staat op 0 op de kaart."),
                      fetched(page()))
    reply = await chat.ask(db, [], LINK, client=client)
    item, = reply.proposal["items"]
    new = item["new"]
    assert item["name"] == "Feestelijk PLUS Chocolade musketkransjes fairtrade"  # Plus's own
    assert (item["values_from"], item["source"], item["image"]) == ("plus", LINK, PHOTO + (
        "?w=800&h=800&fit=pad&fm=webp"))
    assert (new["energy_kcal"], new["protein_g"], new["fiber_g"], new["salt_g"]) == (
        471, 5.1, 3.1, 0.33)
    assert (new["price"], new["price_grams"], new["verified"]) == (2.29, 200, 1)
    assert "missing" not in item and chat_actions.missing_text(item) == ""
    # no paid search, and the note about values that went is not shown
    assert not any(name == "web_search" for name, _ in reply.lookups)
    assert len(client.sent) == 2 and "eiwit" not in reply.text
    assert reply.text == chat.card_line(LINK, proposal=reply.proposal)


@pytest.mark.parametrize("tool", ["propose_log", "propose_food"])
async def test_the_link_in_his_message_is_the_page_of_the_one_new_food(seeded, tool):
    """Also when the chat names no page at all."""
    db, _ = seeded
    more = {"estimate": False, "per_100g": {}} if tool == "propose_food" else {}
    client = Scripted(card(tool, name="Musketkransjes", **more), fetched(page()))
    reply = await chat.ask(db, [], f"Voeg toe: {LINK}", client=client)
    food = reply.new_food or reply.proposal["items"][0]["new"]
    assert (food["name"], food["protein_g"], food["verified"]) == (
        "Feestelijk PLUS Chocolade musketkransjes fairtrade", 5.1, 1)


async def test_a_link_from_earlier_in_the_conversation_counts_too(seeded):
    db, _ = seeded
    history = [{"role": "user", "content": LINK},
               {"role": "assistant", "content": "Die pagina kon ik niet lezen."}]
    client = Scripted(card(name="Musketkransjes", source_url=LINK), fetched(page()))
    reply = await chat.ask(db, history, "Probeer het nog eens", client=client)
    assert reply.proposal["items"][0]["values_from"] == "plus"
    # but it is not the page of whatever comes next: only when the chat names it
    client = Scripted(card(name="Krentenbol", description="een krentenbol"))
    reply = await chat.ask(db, history, "en een krentenbol", client=client,
                           estimate_later=True)
    assert "source" not in reply.proposal["items"][0]


async def test_a_page_nobody_gave_or_found_is_still_refused(seeded):
    db, _ = seeded
    other = LINK.replace("866957", "111111")
    client = Scripted(card(name="Musketkransjes", source_url=other),
                      response(text("Die pagina ken ik niet.")))
    reply = await chat.ask(db, [], LINK, client=client)
    assert reply.proposal is None
    assert "source_url must be a page web_search found" in str(client.sent[1]["messages"][-1])


# --- not in the app's list is not "not at the shop" ------------------------------------------
async def test_a_shops_product_is_looked_for_on_the_web_before_it_is_estimated(seeded, listed):
    db, _ = seeded
    guess = {"name": "Feestelijk PLUS Chocolade Musket", "description": "chocoladekransjes"}
    client = Scripted(looks_up("feestelijk chocolade musket", shop="plus"), card(**guess),
                      searched(LINK, name="Musketkransjes", source_url=LINK), fetched(page()))
    reply = await chat.ask(db, [], "Voeg toe, kransjes van de PLUS", client=client,
                           estimate_later=True)
    found = str(client.sent[1]["messages"][-1])
    assert "That list is old and misses new and seasonal products" in found
    told = str(client.sent[2]["messages"][-1])
    assert "he named Plus" in told and "you have not looked on the web" in told
    item, = reply.proposal["items"]
    assert (item["values_from"], item["new"]["protein_g"]) == ("plus", 5.1)
    assert "estimating" not in reply.proposal
    rules = instructions(client.sent[0])
    assert "you have not looked there until you searched the web" in rules


async def test_after_looking_once_an_estimate_is_fine(seeded, listed):
    """Told once per answer: the second card goes through, and so does one
    after a search that found nothing."""
    db, _ = seeded
    guess = {"name": "Kerstkransjes", "description": "chocoladekransjes"}
    client = Scripted(looks_up("kerstkransjes", shop="plus"), card(**guess), card(**guess))
    reply = await chat.ask(db, [], "kerstkransjes van de Plus", client=client,
                           estimate_later=True)
    assert reply.proposal["estimating"] and len(client.sent) == 3
    nothing = searched("https://example.com/kransjes", **guess)
    client = Scripted(looks_up("kerstkransjes", shop="plus"), nothing)
    reply = await chat.ask(db, [], "kerstkransjes van de Plus", client=client,
                           estimate_later=True)
    assert reply.proposal["estimating"] and len(client.sent) == 2


async def test_no_shop_named_or_no_web_search_and_nobody_is_sent_to_search(
        seeded, monkeypatch):
    db, _ = seeded
    guess = {"name": "Kerstkransjes", "description": "chocoladekransjes"}
    reply = await chat.ask(db, [], "ik at kerstkransjes", client=Scripted(card(**guess)),
                           estimate_later=True)
    assert reply.proposal["estimating"]
    monkeypatch.setitem(chat._web, "off", True)
    reply = await chat.ask(db, [], "kerstkransjes van de Plus",
                           client=Scripted(card(**guess)), estimate_later=True)
    assert reply.proposal["estimating"]


def test_the_list_is_called_a_list():
    assert "not from its website" in " ".join(assistant.search_products.__doc__.split())
    assert "never tell him it is not on Plus's website" in assistant.NOT_LISTED.format(
        shop="Plus")


# --- what a label does not say ---------------------------------------------------------------
def test_a_label_says_what_it_lacks():
    values, _, missing = shops._label(page(leave_out=("Vezels", "Eiwitten")))
    assert (values["protein_g"], values["fiber_g"]) == (0, 0)
    assert missing == ["protein_g", "fiber_g"]
    assert shops._label(page())[2] == [] and shops._label("# niets") == ({}, False, [])
    assert shops.read_page(page(leave_out=("Vezels",)), LINK)["missing"] == ["fiber_g"]
    # salt may be given as sodium, and no label at all lacks nothing
    assert importer.unsaid({"protein_g": 1, "carbs_g": 2, "sugar_g": 0, "fat_g": 0,
                            "saturated_g": 0, "fiber_g": 0, "sodium_mg": 40}) == []
    assert importer.unsaid({}) == []
    assert importer._off_unsaid({"proteins_100g": 5, "fat_100g": 1, "salt_100g": 0}) == [
        "carbs_g", "sugar_g", "saturated_g", "fiber_g"]


@pytest.mark.parametrize("left_out, missing, checked, line", [
    (("Vezels",), ["fiber_g"], 1, "Not on the label, counted as 0: fiber"),
    (("Eiwitten", "Zout"), ["protein_g", "salt_g"], 0,
     "Not on the label, counted as 0: protein, salt")])
async def test_the_card_names_what_the_shops_label_lacks(
        seeded, left_out, missing, checked, line):
    """And half a label (no protein, carbs or fat) is not checked already."""
    db, _ = seeded
    for tool in ("propose_log", "propose_food"):
        more = {"estimate": False, "per_100g": {}} if tool == "propose_food" else {}
        client = Scripted(card(tool, name="Musketkransjes", source_url=LINK, **more),
                          fetched(page(left_out)))
        reply = await chat.ask(db, [], LINK, client=client)
        shown = reply.new_food or reply.proposal["items"][0]
        food = reply.new_food or shown["new"]
        assert shown["missing"] == missing and chat_actions.missing_text(shown) == line
        assert food.get("verified", 0) == checked


async def test_values_read_on_a_page_without_their_protein_go_back(seeded):
    """Read by Claude on a page that is no shop's: nothing is filled in with 0."""
    db, _ = seeded
    site = "https://www.voedingswaardetabel.nl/musketkransjes"
    for tool in ("propose_log", "propose_food"):
        more = {"estimate": False} if tool == "propose_food" else {"values_from": "web"}
        client = Scripted(
            searched(site, tool, name="Musketkransjes", source_url=site, per_100g=READ, **more),
            searched(site, tool, name="Musketkransjes", source_url=site,
                     per_100g={**READ, "protein_g": 5.1}, **more))
        reply = await chat.ask(db, [], "musketkransjes, zoek de waarden op", client=client)
        told = str(client.sent[1]["messages"][-1])
        assert "protein_g is missing" in told and "Never fill in a number" in told
        shown = reply.new_food or reply.proposal["items"][0]
        food = reply.new_food or shown["new"]
        assert (food["protein_g"], food.get("verified", 0)) == (5.1, 0)
        assert shown["missing"] == ["saturated_g", "fiber_g", "salt_g"]
        assert chat_actions.missing_text(shown) == (
            "Not on the page, counted as 0: saturated fat, fiber, salt")


def test_his_own_values_and_estimates_have_no_such_line(seeded):
    db, _ = seeded
    his = chat_actions.check(db, {"items": [{"name": "Kransjes", "grams": 50,
                                             "per_100g": {"energy_kcal": 471}}]})
    item, = his["proposal"]["items"]
    assert "missing" not in item and chat_actions.missing_text(item) == ""
    # what only the app may say is taken off the model's call
    call = NS(name="propose_log", input={"items": [{"name": "x", "missing": ["fiber_g"],
                                                    "his_link": True, "app_values": True}]})
    assert chat._as_called(call) == {"items": [{"name": "x"}]}


async def test_the_card_in_the_panel_shows_the_line(seeded, user, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        card(name="Musketkransjes", source_url=LINK), fetched(page(("Vezels",)))))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type(LINK)
    user.find(marker="ask-send").click()
    await user.should_see("label values from Plus (€ 2.29 for 200 g)", retries=20)
    await user.should_see("Feestelijk PLUS Chocolade musketkransjes fairtrade")
    await user.should_see("Not on the label, counted as 0: fiber")
    await user.should_see(marker="ask-missing-0")


# --- the shop's own name ---------------------------------------------------------------------
@pytest.mark.parametrize("title, name", [
    ("Turks brood 500g", "Turks brood"),
    ("Liga Evergreen Krenten 6x2 biscuits 225 g", "Liga Evergreen Krenten 6x2 biscuits"),
    ("Knorr Champignon Crème Cup-a-Soup 10 x 175 ml", "Knorr Champignon Crème Cup-a-Soup"),
    ("Arla  Skyr naturel yoghurt 0% vet", "Arla Skyr naturel yoghurt 0% vet"),
    ("Coca-Cola Zero 1,5 l", "Coca-Cola Zero"), ("500 g", "500 g"), ("", "")])
def test_a_shops_name_for_a_product_without_its_size(title, name):
    assert importer.shop_name(title) == name


# --- a photo -----------------------------------------------------------------------------------
def test_a_question_with_a_photo_is_for_balanced(seeded, monkeypatch):
    db, _ = seeded
    photo = [{"mime": "image/png", "data": "x"}]
    assert chat.model_for(db, None) == chat.model_for(db, []) == chat.MODELS["fast"]
    assert chat.model_for(db, photo) == chat.MODELS["balanced"]
    monkeypatch.setattr(chat.settings, "get", lambda db, key: "best")
    assert chat.model_for(db, photo) == chat.MODELS["best"]
    monkeypatch.setenv("NUTRITION_ASSISTANT_MODEL", chat.MODELS["fast"])
    assert chat.model_for(db, photo) == chat.MODELS["fast"]       # forced: as it says


async def test_a_photo_is_answered_and_counted_at_balanced(seeded):
    db, ids = seeded
    photo = [{"mime": "image/png", "data": "aGVsbG8="}]
    client = Scripted(response(use("propose_log", {"items": [
        {"food_id": ids["banana"], "grams": 120}]}), stop="tool_use"))
    reply = await chat.ask(db, [], "Dit at ik", client=client, photos=photo)
    assert client.sent[0]["model"] == chat.MODELS["balanced"]
    assert reply.cost == pytest.approx(chat.cost(chat.MODELS["balanced"], 1000, 100))
    rules = instructions(client.sent[0])
    assert "he means the one in the middle of the photo, never one at the edge" in rules
    assert "without asking" in rules
