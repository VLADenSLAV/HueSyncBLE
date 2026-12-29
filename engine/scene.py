"""Validate coordinates and decode unique, length-checked TLV fields."""

import struct

TOLERANCE = 131  # <=0.002 per coordinate in unsigned 16-bit space


def xy_pair(data):
    x, y = struct.unpack("<HH", bytes.fromhex(data))
    if not x or not y or x + y > 65535:
        raise ValueError("invalid xy")
    return x, y


def xy_text(data):
    if data is None:
        return "—"
    x, y = xy_pair(data)
    return f"x={x / 65535:.5f} y={y / 65535:.5f}"


def xy_near(a, b):
    if not a or not b:
        return False
    return all(abs(u - v) <= TOLERANCE for u, v in zip(xy_pair(a), xy_pair(b)))


def parse_tlv(raw):
    fields = {}
    while raw:
        if len(raw) < 2 or len(raw) < raw[1] + 2 or raw[0] in fields:
            raise ValueError("bad TLV")
        tag, n = raw[:2]
        fields[tag] = raw[2 : n + 2]
        raw = raw[n + 2 :]
    return fields
