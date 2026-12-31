"""The photos of a conversation with the chat: which ones go along with a
question, how the model gets them, and which food gets which as its picture.

Of a product he often has two: the package and its label. They come in one
message or one after the other, in either order, so a new photo joins the
earlier ones until the card they led to is in his log or library
(``going_along``). The model gets them numbered and says by number which one
shows a food: on a new card (``photo_number``, ``hand_out``; for a food from
his library it is the picture of that one entry only), or for a food
that is on a card already (the ``propose_photo`` tool, ``foods_here``,
``give``). A supermarket's own product keeps the shop's photo instead
(``his_for``).

A photo is ``{"mime", "data"}`` (base64, as ``labels.for_chat`` makes it),
with ``earlier`` True when it was sent with an earlier question. Pure: no
database, no UI. The panel (``pages/ask.py``) and the chat bench
(``bench/run.py``) both use it.
"""
from __future__ import annotations

from .foodsearch import normalize

MAX_PHOTOS = 4            # that go along with one question, the newest

# What photos are sent with when nothing is typed.
PHOTO_QUESTION = "What is in this picture? Estimate it for my log."
PHOTOS_QUESTION = "What is on these photos? Put it on a card for my log."

EARLIER_PHOTO = ("(The photo is the one I sent earlier in this conversation; "
                 "it comes along again so you can still see it.)")


# --- with a question ----------------------------------------------------------------
def _state(message: dict) -> str | None:
    """What became of the card under an answer, or None without one."""
    for card in ("proposal", "new_food", "meal"):
        if message.get(card):
            return message.get(f"{card}_state", "open")
    return None


def done(messages: list[dict]) -> bool:
    """Whether the last card of the conversation is in his log or library."""
    states = [s for s in map(_state, messages) if s]
    return bool(states) and states[-1] in ("added", "saved")


def going_along(earlier: list[dict], fresh: list[dict], messages: list[dict]) -> list[dict]:
    """The photos that go with the next question, oldest first: the
    ``earlier`` ones, so a follow-up can still see them, and the ``fresh``
    ones after them; at most MAX_PHOTOS. Once the last card is added or
    saved, a fresh photo takes the place of the earlier ones: it is mostly of
    the next thing, and with two labels side by side values get mixed up."""
    if fresh and done(messages):
        earlier = []
    return ([{**photo, "earlier": True} for photo in earlier] + list(fresh))[-MAX_PHOTOS:]


def question_for(count: int, messages: list[dict]) -> str:
    """The words for ``count`` photos sent without any. After a card or a
    photo they may be of the same food, so then they ask for nothing new."""
    if any(m.get("photos") or _state(m) for m in messages):
        return ("Here is one more photo." if count == 1
                else f"Here are {count} more photos.")
    return PHOTO_QUESTION if count == 1 else PHOTOS_QUESTION


def image(photo: dict) -> dict:
    """A photo as a block of a message to the model."""
    return {"type": "image", "source": {"type": "base64", "media_type": photo["mime"],
                                        "data": photo["data"]}}


def content(photos: list[dict], question: str) -> list[dict]:
    """The question with its photos in front of it. Several are numbered,
    because the model names the one that shows a food by its number."""
    if len(photos) == 1:
        return [image(photos[0]),
                {"type": "text", "text": (EARLIER_PHOTO + "\n" + question)
                 if photos[0].get("earlier") else question}]
    blocks = []
    for number, photo in enumerate(photos, 1):
        when = " (sent earlier in this conversation)" if photo.get("earlier") else ""
        blocks += [{"type": "text", "text": f"Photo {number}{when}:"}, image(photo)]
    return blocks + [{"type": "text", "text": question}]


# --- a food's picture -----------------------------------------------------------------
def numbered(photos: list[dict], number: int | None) -> dict | None:
    """The photo the model means by its number; None when there is no such photo."""
    return photos[number - 1] if number and 1 <= number <= len(photos) else None


def shop_photo(food: dict) -> str:
    """The supermarket's own photo of a new food: the app found the product
    itself in a shop's range or on its product page (``shop``), and the shop
    gave a photo (``image``). "" when it is no shop's product, or the shop
    gave none."""
    return food.get("image", "") if food.get("shop") else ""


def his_for(photos: list[dict], food: dict) -> dict | None:
    """The photo of his that becomes the picture of a new food: the one the
    model named by its number. None for a food that is a supermarket's own
    product with the shop's photo (``shop_photo``): Jesse wants the shop's
    picture then, not his snapshot of the package (18 December)."""
    if food.get("food_id") or shop_photo(food):
        return None
    return numbered(photos, food.get("photo_number"))


def hand_out(photos: list[dict], cards: list[dict]) -> None:
    """Give each food on new cards the photo that shows it, by the number
    the model gave. A new food: ``his_for``; one without (no photo, or only
    its label) gets a picture found online, unless the shop gave one. A food
    from his library gets it for this one entry (Jesse, 31 December), but not
    a photo that other lines share: one plate as the picture of three foods
    says less than their own pictures."""
    for card in cards:
        shown = [item.get("photo_number") for item in card["items"]]
        for item in card["items"]:
            number = item.get("photo_number")
            photo = (his_for(photos, item) if not item.get("food_id") else
                     numbered(photos, number) if shown.count(number) == 1 else None)
            if photo:
                item["photo"] = photo


def _his_own(item: dict) -> bool:
    """Whether a line is a food he had in his library already, not a new one
    he put into it from this card (that one's picture is still to be chosen)."""
    return bool(item.get("food_id")) and item.get("choice") != "library"


def foods_here(messages: list[dict]) -> list[dict]:
    """The foods on this conversation's cards that a photo sent later can be
    of, the newest card first. On a card that is still open: ``{"name",
    "card"}``, the number of its message; nothing is saved yet, so the photo
    can go straight onto it (``put_on``). In his log or library: ``{"name"}``
    with the ``entry_id`` and its ``day`` (and the ``food_id`` when it came
    from his library: the photo is then for that entry), or only the
    ``food_id``; there a new picture is a change, so he is asked first."""
    out = []
    for number in range(len(messages) - 1, -1, -1):
        message, state = messages[number], _state(messages[number])
        proposal, new_food = message.get("proposal"), message.get("new_food")
        if proposal:
            whole = [proposal.get("together_name") or ""] if proposal.get("as_one") else []
            if state == "added":
                lines = [{"name": whole[0]}] if whole else proposal["items"]
                out += [{"name": i["name"], "entry_id": entry, "day": proposal["day"],
                         **({"food_id": i["food_id"]} if _his_own(i) else {})}
                        for i, entry in zip(lines, proposal.get("entry_ids") or [])]
            elif state == "open" and whole:
                out.append({"name": whole[0], "card": number})
            elif state == "open":
                out += [{"name": i["name"], "food_id": i["food_id"]}
                        if i.get("food_id") and not _his_own(i) else {"name": i["name"], "card": number} for i in proposal["items"]]
        elif new_food and state == "open":
            out.append({"name": new_food["name"], "card": number})
        elif new_food and state == "saved" and message.get("new_food_id"):
            out.append({"name": new_food["name"], "food_id": message["new_food_id"]})
    return out


def find(foods: list[dict], name: str) -> dict | None:
    """The food called ``name`` among ``foods_here``: the same name, or the
    one whose name holds it or is held by it ("pudding" for "Proteïnepudding
    chocolade"). None when that is no food here, or more than one."""
    def plain(words: str) -> str:
        return " ".join(normalize(words).split())
    wanted = plain(name)
    same = [f for f in foods if plain(f["name"]) == wanted]
    if same or not wanted:
        return same[0] if same else None
    alike = [f for f in foods if plain(f["name"])
             and (wanted in plain(f["name"]) or plain(f["name"]) in wanted)]
    return alike[0] if len({plain(f["name"]) for f in alike}) == 1 else None


def put_on(message: dict, name: str, photo: dict) -> None:
    """Make ``photo`` the picture of a food on a card that is still open,
    instead of the one found online or none."""
    proposal = message.get("proposal")
    if not proposal:                      # a new food: it goes along into its form
        message["photo"] = photo
        return
    for holder in ([proposal] if proposal.get("as_one") else
                   [i for i in proposal["items"]
                    if i["name"] == name and i.get("choice") != "library"]):
        holder["photo"] = photo
        for key in ("web_photo", "web_box", "finding_photo", "no_photo"):
            holder.pop(key, None)


def give(messages: list[dict], answer: int, name: str, photo: dict) -> None:
    """A photo of his for a food on an earlier card (``propose_photo``), as
    the cards are by now: he may have tapped Add while the answer, message
    number ``answer``, was on its way. On a card that is still open it goes
    straight on, and that card shows again with the answer (``card_from``). For
    a food in his log or library the answer gets a ``picture``: a card with a
    button."""
    food = find(foods_here(messages), name)
    if food and "card" in food:
        put_on(messages[food["card"]], food["name"], photo)
        if food["card"] != answer:
            messages[answer]["card_from"] = food["card"]
    elif food:
        messages[answer]["picture"] = {**food, "photo": photo}
