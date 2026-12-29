"""Reading a FIT file: the activity file as the watch wrote it. Pure.

Only what the app needs: the messages of the kinds asked for, each with its
numbered fields and the fields a watch app of his own added ("developer
fields"), which the file itself describes by name and unit (Garmin's FIT
protocol 2.0, developer.garmin.com/fit/protocol). Everything else, such as
the raw movement RepCounter also records, is stepped over. Garmin's own
reader (garmin-fit-sdk) decodes every message with its full profile; the test
file was written with its encoder.
"""
from __future__ import annotations

import io
import struct
import zipfile
from dataclasses import dataclass, field

SESSION, RECORD = 18, 20                          # message numbers in Garmin's profile
_FIELD_DESCRIPTION = 206
TIMESTAMP = 253                                   # this field number is it in every message
MAX_BYTES = 60_000_000                            # an unpacked file larger than this is refused

# base type number (its low five bits) -> struct letter, size, the value for "nothing"
_TYPES = {0: ("B", 1, 0xFF), 1: ("b", 1, 0x7F), 2: ("B", 1, 0xFF),
          3: ("h", 2, 0x7FFF), 4: ("H", 2, 0xFFFF), 5: ("i", 4, 0x7FFFFFFF),
          6: ("I", 4, 0xFFFFFFFF), 8: ("f", 4, None), 9: ("d", 8, None),
          10: ("B", 1, 0), 11: ("H", 2, 0), 12: ("I", 4, 0), 13: ("B", 1, 0xFF),
          14: ("q", 8, 0x7FFFFFFFFFFFFFFF), 15: ("Q", 8, 0xFFFFFFFFFFFFFFFF),
          16: ("Q", 8, 0)}
_TEXT = 7


class FitError(ValueError):
    """The bytes are not a FIT file the app can read."""


@dataclass
class Message:
    number: int
    fields: dict[int, object]                     # by field number, unscaled
    custom: dict[str, object] = field(default_factory=dict)      # by name


@dataclass
class File:
    messages: list[Message]
    # what custom fields the file describes: name -> unit
    custom: dict[str, str]


def unzip(data: bytes) -> bytes:
    """The FIT file inside the ZIP that Garmin sends (or the bytes themselves
    when they are one already)."""
    if data[8:12] == b".FIT":
        return data
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as packed:
            for info in packed.infolist():
                if info.filename.lower().endswith(".fit"):
                    if info.file_size > MAX_BYTES:
                        raise FitError("The activity file is too large.")
                    return packed.read(info)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError):
        raise FitError("Garmin's answer is not a ZIP file.") from None
    raise FitError("There is no FIT file in Garmin's ZIP.")


def _value(raw: bytes, base_type: int, order: str):
    """One field's value; None when the file marks it as nothing."""
    kind = base_type & 0x1F
    if kind == _TEXT:
        return raw.split(b"\0", 1)[0].decode("utf-8", "replace") or None
    if kind not in _TYPES:
        return None
    letter, size, nothing = _TYPES[kind]
    if not raw or len(raw) % size:
        return None
    values = struct.unpack(f"{order}{len(raw) // size}{letter}", raw)
    # a float that is "nothing" is NaN, the only value that differs from itself
    tidy = [None if v == nothing or v != v else v for v in values]
    return tidy[0] if len(tidy) == 1 else tidy


def read(data: bytes, kinds: tuple[int, ...] = (SESSION, RECORD)) -> File:
    """The messages of ``kinds`` in the order of the file. ``FitError`` when
    it is not a FIT file or stops half way."""
    out = File([], {})
    try:
        at = 0
        while at < len(data):                     # files may stand one after another
            at = _one(data, at, kinds, out)
    except (struct.error, IndexError):
        raise FitError("The activity file is cut off or damaged.") from None
    return out


def _one(data: bytes, start: int, kinds, out: File) -> int:
    header = data[start]
    if header < 12 or data[start + 8:start + 12] != b".FIT":
        raise FitError("This is not a FIT file.")
    size, = struct.unpack_from("<I", data, start + 4)
    at, end = start + header, start + header + size
    if end > len(data):
        raise FitError("The activity file is cut off or damaged.")
    shapes: dict[int, tuple] = {}                 # local number -> what its messages look like
    described: dict[tuple[int, int], tuple] = {}  # (app, field) -> name, base type
    moment = None                                 # the last full timestamp
    while at < end:
        head = data[at]
        at += 1
        if head & 0x40 and not head & 0x80:       # a definition
            order = ">" if data[at + 1] else "<"
            number, = struct.unpack_from(order + "H", data, at + 2)
            count = data[at + 4]
            at += 5
            own = [tuple(data[at + 3 * n:at + 3 * n + 3]) for n in range(count)]
            at += 3 * count
            theirs = []
            if head & 0x20:
                count = data[at]
                at += 1
                theirs = [tuple(data[at + 3 * n:at + 3 * n + 3]) for n in range(count)]
                at += 3 * count
            length = sum(f[1] for f in own) + sum(f[1] for f in theirs)
            shapes[head & 0x0F] = (number, order, own, theirs, length)
            continue
        local = (head >> 5) & 0x03 if head & 0x80 else head & 0x0F
        if local not in shapes:
            raise FitError("The activity file is cut off or damaged.")
        number, order, own, theirs, length = shapes[local]
        body, at = data[at:at + length], at + length
        if at > end:
            raise FitError("The activity file is cut off or damaged.")
        wanted = number in kinds or number == _FIELD_DESCRIPTION
        fields, custom, offset = {}, {}, 0
        for key, width, base_type in own:
            if wanted or key == TIMESTAMP:
                fields[key] = _value(body[offset:offset + width], base_type, order)
            offset += width
        if fields.get(TIMESTAMP) is not None:
            moment = fields[TIMESTAMP]
        elif head & 0x80 and moment is not None:  # only the last five bits of the time
            moment += ((head & 0x1F) - moment) & 0x1F
            fields[TIMESTAMP] = moment
        if number == _FIELD_DESCRIPTION:
            name, unit, base_type = (_first(fields.get(n)) for n in (3, 8, 2))
            if name and base_type is not None:
                described[(fields.get(0), fields.get(1))] = (name, base_type)
                out.custom[name] = unit or ""
        if number not in kinds:
            continue
        for key, width, app in theirs:
            name, base_type = described.get((app, key), ("", 0))
            if name:
                custom[name] = _value(body[offset:offset + width], base_type, order)
            offset += width
        out.messages.append(Message(number, fields, custom))
    return end + 2                                # the checksum


def _first(value):
    return value[0] if isinstance(value, list) else value
