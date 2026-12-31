"""A made-up library for the chat bench: Dutch names, products with
variations, meals, a log of the last days and a few notes. Realistic, and
never Jesse's own data.

``build(db)`` fills an empty database and returns the ids the cases refer to.
``off_products`` stands in for Open Food Facts (``importer.off_products``).
"""
from __future__ import annotations

from datetime import timedelta

from nutrition import clock, day_notes
from nutrition.nutrients import NUTRIENT_KEYS, SODIUM_MG_PER_SALT_G


def day(n: int) -> str:
    """``n`` days ago as an ISO date (0 = today, -1 = tomorrow)."""
    return (clock.today() - timedelta(days=n)).isoformat()


def values(kcal, protein, carbs, sugar, fat, saturated, fiber, salt, alcohol=0.0) -> dict:
    given = dict(energy_kcal=kcal, protein_g=protein, carbs_g=carbs, sugar_g=sugar,
                 fat_g=fat, saturated_g=saturated, fiber_g=fiber, salt_g=salt,
                 sodium_mg=round(salt * SODIUM_MG_PER_SALT_G, 1), alcohol_g=alcohol)
    return {k: float(given[k]) for k in NUTRIENT_KEYS}


# key: (name, brand, portion g, what a portion is, values per 100 g)
FOODS = {
    "banaan": ("Banaan", "", 120, "stuk", values(89, 1.1, 23, 12, 0.3, 0.1, 2.6, 0)),
    "appel": ("Appel (Elstar)", "", 150, "stuk", values(54, 0.3, 12, 10.4, 0.2, 0, 2.3, 0)),
    "kiwi": ("Kiwi", "Zespri", 75, "stuk", values(61, 1.1, 14.7, 9, 0.5, 0, 3, 0)),
    "yoghurt": ("Griekse yoghurt 10%", "AH", 150, "schaaltje",
                values(120, 3.5, 3.7, 3.7, 10, 6.6, 0, 0.1)),
    "melk": ("Halfvolle melk", "", 250, "glas", values(46, 3.4, 4.7, 4.7, 1.5, 1, 0, 0.1)),
    "havermout": ("Havermout", "Quaker", 40, "portie",
                  values(371, 13.5, 58.7, 1.1, 7, 1.3, 10, 0.02)),
    "kaiser": ("Kaiserbroodje", "AH", 60, "stuk", values(271, 9, 52, 2.5, 2, 0.4, 3, 1.2)),
    "pindakaas": ("Pindakaas", "Calvé", 15, "boterham",
                  values(628, 22, 12, 6.2, 52, 8.6, 6.3, 0.7)),
    "kaas": ("Jong belegen kaas", "", 20, "plak", values(366, 23, 0, 0, 30.5, 20, 0, 1.9)),
    "kip_rauw": ("Kipfilet (rauw)", "", 150, "filet", values(110, 23, 0, 0, 1.9, 0.5, 0, 0.15)),
    "kip_beleg": ("Kipfilet (vleeswaren)", "AH", 15, "plak",
                  values(103, 20, 1.5, 1, 2, 0.6, 0, 2)),
    "rijst": ("Zilvervliesrijst (ongekookt)", "", 75, "portie",
              values(354, 7.5, 74, 0.8, 2.6, 0.6, 3, 0.01)),
    "pasta": ("Volkoren pasta (ongekookt)", "", 85, "portie",
              values(344, 13, 62, 3, 2.5, 0.5, 8, 0.01)),
    "ei": ("Ei (gekookt)", "", 55, "stuk", values(143, 12.5, 0.7, 0.7, 10, 3, 0, 0.35)),
    "tomaat": ("Tomaat", "", 100, "stuk", values(19, 0.9, 3, 2.9, 0.2, 0, 1.2, 0.01)),
    "sla": ("IJsbergsla", "", 30, "handje", values(14, 0.9, 1.9, 1.9, 0.1, 0, 1.2, 0.02)),
    "komkommer": ("Komkommer", "", 100, "stuk van 10 cm",
                  values(13, 0.7, 1.9, 1.7, 0.2, 0, 0.7, 0)),
    "broccoli": ("Broccoli", "", 150, "portie", values(34, 3.3, 3, 1.7, 0.6, 0.1, 3, 0.03)),
    "wrap": ("Tortilla wrap (volkoren)", "Jumbo", 62, "wrap",
             values(290, 9, 46, 3, 6.5, 2.8, 6, 1.1)),
    "olijfolie": ("Olijfolie", "", 10, "eetlepel", values(884, 0, 0, 0, 100, 14, 0, 0)),
    "mayo": ("Mayonaise", "Hellmann's", 15, "eetlepel",
             values(721, 1, 1.5, 1.3, 79, 6.2, 0, 1.5)),
    "cola": ("Coca-Cola Zero", "Coca-Cola", 330, "blikje", values(0.3, 0, 0, 0, 0, 0, 0, 0.02)),
    "koffie": ("Koffie zwart", "", 150, "kop", values(1, 0.1, 0, 0, 0, 0, 0, 0)),
    "whey": ("Proteïneshake (Whey vanille)", "Body & Fit", 30, "scoop",
             values(385, 78, 6, 5, 5.5, 3, 0.5, 0.5)),
    "hagelslag": ("Hagelslag puur", "De Ruijter", 15, "boterham",
                  values(461, 5.4, 63, 57, 18, 11, 7.5, 0.01)),
    "stroopwafel": ("Stroopwafel", "Daelmans", 30, "stuk",
                    values(456, 3.6, 68, 37, 18, 9.5, 1.5, 0.6)),
    "pizza": ("Pizza Margherita (Ristorante)", "Dr. Oetker", 330, "pizza",
              values(253, 9.5, 27, 3.3, 11.5, 4.6, 1.9, 1.2)),
    "zalm": ("Zalmfilet", "", 125, "moot", values(201, 20, 0, 0, 13.4, 2.6, 0, 0.1)),
    "aardappel": ("Aardappelen (gekookt)", "", 200, "portie",
                  values(82, 2, 17, 0.8, 0.1, 0, 1.8, 0.01)),
    "tonijn": ("Tonijn in water (blik)", "John West", 102, "blikje",
               values(109, 25, 0, 0, 1, 0.3, 0, 0.9)),
}

# product name: [(key, variation name, brand, portion g, portion, values)]
PRODUCTS = {
    "Kwark": [
        ("kwark_mager", "Franse Magere", "AH", 250, "schaaltje",
         values(52, 9, 3.5, 3.5, 0.2, 0.1, 0, 0.1)),
        ("kwark_vol", "Vol", "AH", 250, "schaaltje", values(127, 7.5, 3.3, 3.3, 9.5, 6.3, 0, 0.1)),
    ],
    "Brood": [
        ("brood_volkoren", "Volkoren", "", 35, "snee", values(232, 11, 37, 2, 2.6, 0.5, 6.7, 1)),
        ("brood_wit", "Wit", "", 35, "snee", values(255, 9, 48, 2.5, 2, 0.4, 2.7, 1.1)),
    ],
    "Chocoladereep": [
        ("reep_verkade", "Verkade Melk", "Verkade", 111, "reep",
         values(545, 6.6, 56, 55, 32, 19, 1.8, 0.2)),
        ("reep_lindt", "Lindt 85%", "Lindt", 100, "reep",
         values(584, 12.5, 19, 11, 46, 27, 13, 0.02)),
    ],
    "Bier": [
        ("bier_hertog", "Hertog Jan Pils", "Hertog Jan", 300, "flesje",
         values(43, 0.4, 3.2, 0, 0, 0, 0, 0, 4.0)),
        ("bier_00", "Heineken 0.0", "Heineken", 330, "flesje",
         values(21, 0, 4.8, 1.3, 0, 0, 0, 0)),
        ("bier_weizen", "Grolsch Weizen", "Grolsch", 300, "flesje",
         values(46, 0.5, 3.6, 0, 0, 0, 0, 0, 4.2)),
    ],
}


def build(db) -> dict:
    """Fill ``db`` (the app's five example foods go out first) and return
    ``{key: food id, "product:<name>": product id, "entries": {key: id}}``."""
    db.db.execute("DELETE FROM foods")
    ids: dict = {}
    for key, (name, brand, grams, label, per_100) in FOODS.items():
        ids[key] = db.upsert_food({"name": name, "brand": brand, "serving_grams": grams,
                                   "serving_label": label, "source": "manual", **per_100})
    for product, variations in PRODUCTS.items():
        for n, (key, name, brand, grams, label, per_100) in enumerate(variations):
            data = {"name": name, "brand": brand, "serving_grams": grams,
                    "serving_label": label, "source": "manual", **per_100}
            if n == 0:
                ids[key] = db.upsert_food(data)
                ids["product:" + product] = db.create_product(product, ids[key])
            else:
                ids[key] = db.add_variation(ids["product:" + product], data)
    ids["pap"] = db.save_meal(
        "Havermoutpap", "", [{"food_id": ids["havermout"], "grams": 40},
                             {"food_id": ids["melk"], "grams": 250},
                             {"food_id": ids["banaan"], "grams": 120}], serving_label="kom")
    ids["kapsalon"] = db.upsert_food({
        "name": "Kapsalon (snackbar)", "serving_grams": 500, "serving_label": "portie",
        "is_estimate": 1, **values(190, 9, 15, 1.5, 10.5, 3.5, 1.5, 1.1)})

    e: dict = {}
    for n in range(8, 2, -1):                     # ordinary days
        db.add_entry(day(n), ids["pap"], 410)
        db.add_entry(day(n), ids["brood_volkoren"], 70)
        db.add_entry(day(n), ids["kaas"], 40)
        db.add_entry(day(n), ids["kip_rauw"], 150)
        db.add_entry(day(n), ids["rijst"], 75)
        db.add_entry(day(n), ids["broccoli"], 150)
    # the day before yesterday: two entries of one food
    e["d2_banaan_a"] = db.add_entry(day(2), ids["banaan"], 120)
    e["d2_banaan_b"] = db.add_entry(day(2), ids["banaan"], 100)
    e["d2_pap"] = db.add_entry(day(2), ids["pap"], 410)
    e["d2_zalm"] = db.add_entry(day(2), ids["zalm"], 125)
    # yesterday
    e["d1_pap"] = db.add_entry(day(1), ids["pap"], 410)
    e["d1_kip"] = db.add_entry(day(1), ids["kip_rauw"], 150)
    e["d1_rijst"] = db.add_entry(day(1), ids["rijst"], 75)
    e["d1_cola"] = db.add_entry(day(1), ids["cola"], 330)
    e["d1_stroopwafel"] = db.add_entry(day(1), ids["stroopwafel"], 60)
    # today, so far
    e["d0_pap"] = db.add_entry(day(0), ids["pap"], 410)
    e["d0_koffie"] = db.add_entry(day(0), ids["koffie"], 150)
    e["d0_kwark_planned"] = db.add_entry(day(0), ids["kwark_mager"], 250, planned=True)
    ids["entries"] = e

    # something from outside, logged just this once three days ago (an estimate)
    db.add_entries(day(3), [({"name": "Broodje hete kip", "serving_grams": 190,
                              "is_custom": 1, "is_estimate": 1, "icon": "🥪",
                              **values(245, 13, 24, 3, 10.5, 2.2, 1.6, 1.4)}, 190)])
    ids["once_hete_kip"] = db.entries_for_day(day(3))[-1]["food_id"]

    day_notes.set_note(db, day(1), "Lunch bij de bakker: broodje kipfilet. Nog loggen.")
    day_notes.set_note(db, day(4), "Bij oma: 2 stroopwafels en een cappuccino. Nog loggen.")
    return ids


# --- Open Food Facts, fixed ------------------------------------------------------
def _off(values_: dict) -> dict:
    return {k: v for k, v in values_.items() if k != "sodium_mg"}


CATALOGUE = [
    {"barcode": "8717677336173", "name": "Melkchocolade 32% reep 180 g",
     "brand": "Tony's Chocolonely", "image": "",
     "per_100g": _off(values(546, 7.6, 53.5, 51.2, 33, 20, 2.9, 0.22))},
    {"barcode": "8717677339105", "name": "Puur 70% reep 180 g",
     "brand": "Tony's Chocolonely", "image": "",
     "per_100g": _off(values(558, 8.6, 34, 28, 41, 25, 12, 0.02))},
    {"barcode": "8718907400718", "name": "Chocoladeletter melk 135 g",
     "brand": "AH", "image": "",
     "per_100g": _off(values(541, 7, 56, 55, 31.5, 19.5, 2, 0.2))},
    {"barcode": "8718452618927", "name": "Dip & smeer naturel", "brand": "Jumbo",
     "image": "", "per_100g": _off(values(232, 6, 3.5, 3.5, 21.5, 14, 0, 0.6))},
    {"barcode": "5760466996839", "name": "Skyr naturel", "brand": "Arla", "image": "",
     "per_100g": _off(values(63, 11, 4, 4, 0.2, 0.1, 0, 0.13))},
    {"barcode": "4002971243802", "name": "High Protein pudding chocolade 200 g",
     "brand": "Ehrmann", "image": "",
     "per_100g": _off(values(76, 10, 5.6, 4.3, 1.5, 1, 0.5, 0.13))},
]


def shop_page(url: str) -> dict:
    """As ``importer.shop_page`` when the shop refuses a server: no photo, no
    price, so what the bench sees is what the model read on the page."""
    return {"shop": "", "image": "", "price": 0.0, "price_grams": 0.0, "size": "",
            "values": {}, "error": "the bench asks no shop"}


# Albert Heijn's own range, as importer.ah_products gives it (made up, like the rest)
AH_RANGE = [
    {"barcode": "ah-4711", "shop_id": "4711", "name": "Katjes Sour Alpaca cola",
     "brand": "Katjes", "image": "https://static.ah.nl/bench/4711.jpg",
     "per_100g": _off(values(340, 6.1, 77, 55, 0.5, 0.1, 0.5, 0.2)),
     "price": 2.29, "price_grams": 200.0, "size": "200 g", "shop": "Albert Heijn",
     "values_from": "ah"},
    {"barcode": "ah-205", "shop_id": "205", "name": "AH Halfvolle melk",
     "brand": "AH", "image": "https://static.ah.nl/bench/205.jpg",
     "per_100g": _off(values(46, 3.5, 4.8, 4.8, 1.5, 1, 0, 0.1)),
     "price": 1.25, "price_grams": 1000.0, "size": "1 l", "shop": "Albert Heijn",
     "values_from": "ah"},
]


def ah_products(query: str, limit: int = 3) -> dict:
    """As ``importer.ah_products``, from ``AH_RANGE``: the products that hold
    most of the words asked for (the shop's name left out), best first."""
    from nutrition.importer import without_ah
    words = [w for w in "".join(c if c.isalnum() else " " for c in without_ah(query).lower()
                                ).split() if len(w) > 1]
    scored = []
    for hit in AH_RANGE:
        text = f'{hit["brand"]} {hit["name"]}'.lower()
        score = sum(1 for w in words if w in text)
        if words and score * 2 >= len(words):
            scored.append((-score, hit))
    scored.sort(key=lambda t: t[0])
    return {"hits": [h for _, h in scored[:limit]], "error": None}


def off_products(query: str, limit: int = 5, details: int = 3) -> dict:
    """As ``importer.off_products``, from ``CATALOGUE``: the products that
    hold most of the words asked for, best first."""
    words = [w for w in "".join(c if c.isalnum() else " " for c in (query or "").lower()
                                ).split() if len(w) > 1]
    scored = []
    for hit in CATALOGUE:
        text = f'{hit["brand"]} {hit["name"]}'.lower().replace("'", "")
        score = sum(1 for w in words if w.replace("'", "") in text)
        if words and score * 2 >= len(words):
            scored.append((-score, hit))
    scored.sort(key=lambda t: t[0])
    return {"hits": [h for _, h in scored[:limit]], "error": None}


LABEL_LINES = ["Voedingswaarden per 100 g", "Energie            321 kJ / 76 kcal",
               "Vetten             1,5 g", "  waarvan verzadigd 1,0 g",
               "Koolhydraten       5,6 g", "  waarvan suikers  4,3 g",
               "Eiwitten           10 g", "Zout               0,13 g",
               "", "Ingrediënten: magere melk, melkeiwit,",
               "cacaopoeder, zetmeel, zoetstoffen."]


def _font(size: int):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=size)
    except TypeError:                         # an older Pillow
        return ImageFont.load_default()


def photo(kind: str) -> dict:
    """A photo as the chat gets it (``{"mime", "data"}``), drawn here, with
    its ``kind``: "label", the nutrition label of a chocolate pudding,
    "product", the cup it comes in, "shelf": that cup in the middle of a
    shelf, with other products half in view at the edges, or "plate": a plate
    of fries, meat and salad."""
    import base64
    import io

    from PIL import Image, ImageDraw
    if kind == "label":
        image = Image.new("RGB", (900, 700), "white")
        draw = ImageDraw.Draw(image)
        for n, line in enumerate(LABEL_LINES):
            draw.text((40, 30 + n * 56), line, fill="black", font=_font(40))
        draw.rectangle((20, 15, 880, 480), outline="black", width=3)
    elif kind == "plate":
        image = Image.new("RGB", (900, 900), "#8d8a86")             # the table
        draw = ImageDraw.Draw(image)
        draw.ellipse((80, 80, 820, 820), fill="#f4f2ee", outline="#c9c5bd", width=6)
        for n in range(70):                                          # fries
            x, y = 200 + n * 83 % 430, 230 + n * 47 % 400
            draw.line((x, y, x + 60 - n % 5 * 25, y + 45), fill="#e8b84a", width=16)
        for n in range(22):                                          # meat, salad
            x, y = 290 + n * 61 % 290, 300 + n * 37 % 260
            draw.ellipse((x, y, x + 58, y + 34), fill="#7a4524")
            draw.arc((x + 20, y - 30, x + 90, y + 20), 20, 220, fill="#5d9c3c", width=9)
    elif kind == "shelf":
        image = Image.new("RGB", (1400, 900), "#e8e8e8")
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 760, 1400, 900), fill="#9a9a9a")          # the shelf
        for left, colour, words in ((-170, "#c9a25e", ("AMANDEL", "KRANSJES", "300 g")),
                                    (1180, "#b5651d", ("STROOP", "WAFELS", "10 stuks"))):
            draw.rectangle((left, 300, left + 390, 760), fill=colour)
            for n, line in enumerate(words):
                draw.text((left + 195, 420 + n * 90), line, fill="white", font=_font(54),
                          anchor="mm")
        draw.polygon([(500, 250), (900, 250), (850, 760), (550, 760)], fill="#5b3420")
        draw.ellipse((485, 205, 915, 295), fill="#e9e4dc")           # the lid
        for n, (line, size) in enumerate([("PROTEIN", 52), ("PUDDING", 68),
                                          ("chocolade", 44), ("200 g", 36)]):
            draw.text((700, 380 + n * 90), line, fill="#f6ead7", font=_font(size),
                      anchor="mm")
    else:
        image = Image.new("RGB", (900, 900), "#d9c7a8")             # on a table
        draw = ImageDraw.Draw(image)
        draw.ellipse((170, 770, 730, 860), fill="#bba684")           # its shadow
        draw.polygon([(150, 190), (750, 190), (680, 810), (220, 810)], fill="#5b3420")
        draw.ellipse((130, 130, 770, 250), fill="#e9e4dc")           # the lid
        for n, (line, size) in enumerate([("PROTEIN", 70), ("PUDDING", 92),
                                          ("chocolade", 60), ("200 g", 46)]):
            draw.text((450, 340 + n * 115), line, fill="#f6ead7", font=_font(size),
                      anchor="mm")
    out = io.BytesIO()
    image.save(out, "PNG")
    return {"mime": "image/png", "data": base64.b64encode(out.getvalue()).decode(),
            "kind": kind}
