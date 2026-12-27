"""The photos beside a pie's slices: on a phone those of the largest slices
shrank to nothing (27 December)."""
import json
import re

from nutrition import ui as kit
from tests.test_storage import picture


def _on_a_phone(expression: str):
    """What ``ui._by_width`` gives in a narrow window."""
    return json.loads(re.search(r"\? (.*) : ", expression).group(1))


def test_a_photo_keeps_its_size_whatever_the_room_beside_the_pie(db):
    name = db.photos.save(picture((300, 700)), ".jpg")
    for share in (5, 7, 45, 48, 100):
        label = kit.pie_slice_label(share, 100, name)
        photo = label["rich"]["img"]
        # a label without a width is squeezed by ECharts, photo and all
        assert label["width"] == photo["width"] == photo["height"] >= 28


def test_the_largest_photo_fits_beside_the_pie_on_a_small_phone(db):
    name = db.photos.save(picture((300, 300)), ".jpg")
    photo = kit.pie_slice_label(100, 100, name)["width"]
    _, series = kit.pie_responsive()
    chart = 252                       # px wide on a phone of 340
    radius = chart / 2 * float(_on_a_phone(series[":radius"])[1].rstrip("%")) / 100
    line = sum(_on_a_phone(series[":labelLine"]).values()) + 5   # and its gap
    assert radius + line + photo <= chart / 2


def test_a_slice_without_a_photo_says_its_name(db):
    assert "{b}" in kit.pie_slice_label(40, 100, "")["formatter"]
