"""Cropping a food's photo (the picture handling; the dialog is browser-side)."""
from __future__ import annotations

import io

import pytest
from PIL import Image

from nutrition import photo_crop


def _png(width: int, height: int, color=(200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, "PNG")
    return buf.getvalue()


def _size(data: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(data)).size


def test_the_box_is_cut_out_of_the_picture():
    data, ext = photo_crop.crop_image(_png(200, 100), (0.25, 0.0, 0.75, 1.0))
    assert _size(data) == (100, 100)
    assert ext == ".jpg"


def test_the_whole_picture_stays_the_same_size():
    data, _ = photo_crop.crop_image(_png(120, 80), (0, 0, 1, 1))
    assert _size(data) == (120, 80)


def test_a_box_outside_the_picture_is_clamped_to_it():
    data, _ = photo_crop.crop_image(_png(100, 100), (-0.5, 0.5, 2.0, 3.0))
    assert _size(data) == (100, 50)


def test_a_picture_with_transparency_stays_a_png():
    buf = io.BytesIO()
    Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(buf, "PNG")
    data, ext = photo_crop.crop_image(buf.getvalue(), (0, 0, 0.5, 0.5))
    assert ext == ".png"
    assert _size(data) == (20, 20)


@pytest.mark.parametrize("box", [(0.5, 0, 0.5, 1), (0.6, 0, 0.4, 1), (0, 0.5, 1, 0.5),
                                 (0, 0, 1), "abc", None, (0, 0, "x", 1)])
def test_an_empty_or_malformed_box_is_refused(box):
    with pytest.raises(ValueError):
        photo_crop.crop_image(_png(50, 50), box)


def test_something_that_is_not_a_picture_is_refused():
    with pytest.raises(ValueError):
        photo_crop.crop_image(b"this is not an image", (0, 0, 1, 1))


def test_a_very_thin_box_still_gives_at_least_one_pixel():
    data, _ = photo_crop.crop_image(_png(100, 100), (0.5, 0.5, 0.5001, 0.5001))
    assert min(_size(data)) >= 1
