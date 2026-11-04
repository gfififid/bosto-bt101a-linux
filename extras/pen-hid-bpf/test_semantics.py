#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Decode the HID descriptor to verify actual meanings, not just offsets."""
import hashlib
from pathlib import Path
import re
import unittest


def array(name):
    header = (Path(__file__).parent / "bosto_descriptor.h").read_text()
    body = header.split(f"static const unsigned char {name}[] = {{", 1)[1].split("};", 1)[0]
    return bytes(int(value, 16) for value in re.findall(r"0x([0-9a-f]{2})", body))


def decode(data):
    """Small HID short-item decoder for this descriptor's input/feature fields.

    Explicit four-byte local usages carry their own page. Global PUSH/POP and
    report-ID-specific offsets are necessary for this device's mixed reports.
    """
    state = {"page": 0, "size": 0, "count": 0, "id": 0}
    stack, usages, minimum, fields, offsets = [], [], None, {}, {}
    pos = 0
    while pos < len(data):
        prefix = data[pos]
        pos += 1
        if prefix == 0xfe:
            raise ValueError("Long HID item is not expected")
        size = (0, 1, 2, 4)[prefix & 3]
        payload = data[pos:pos + size]
        if len(payload) != size:
            raise ValueError("Truncated HID item")
        pos += size
        value = int.from_bytes(payload, "little")
        kind, tag = (prefix >> 2) & 3, prefix >> 4
        if kind == 1:  # Global
            if tag == 0:
                state["page"] = value
            elif tag == 7:
                state["size"] = value
            elif tag == 8:
                state["id"] = value
            elif tag == 9:
                state["count"] = value
            elif tag == 10:
                stack.append(state.copy())
            elif tag == 11:
                state = stack.pop()
        elif kind == 2:  # Local
            usage = value if size == 4 else (state["page"] << 16) | value
            if tag == 0:
                usages.append(usage)
            elif tag == 1:
                minimum = usage
            elif tag == 2:
                if minimum is None:
                    raise ValueError("Usage maximum without minimum")
                usages.extend(range(minimum, usage + 1))
        elif kind == 0:  # Main
            if tag in (8, 9, 11):  # Input, Output, Feature
                key = (tag, state["id"])
                offset = offsets.get(key, 0)
                result = fields.setdefault(key, [])
                for index in range(state["count"]):
                    constant = bool(value & 1)
                    usage = None if constant or not usages else usages[min(index, len(usages) - 1)]
                    result.append((offset, state["size"], usage, constant, value))
                    offset += state["size"]
                offsets[key] = offset
            usages, minimum = [], None
    if stack:
        raise ValueError("Unbalanced HID global stack")
    return fields, offsets


class SemanticsTests(unittest.TestCase):
    def setUp(self):
        self.original = array("bosto_original_descriptor")
        self.fixed = array("bosto_fixed_descriptor")
        self.fields, self.lengths = decode(self.fixed)

    def test_flags_have_the_intended_meanings(self):
        expected = (0xd0042, 0xd005a, 0xd0045, 0xd003c, 0xd0032, 0xd0044)
        flags = self.fields[(8, 1)][:8]
        self.assertEqual(flags[:6], [(i, 1, usage, False, 2) for i, usage in enumerate(expected)])
        self.assertEqual(flags[6:], [(6, 1, None, True, 3), (7, 1, None, True, 3)])

    def test_axes_and_report_lengths_are_preserved(self):
        axes = self.fields[(8, 1)][8:]
        self.assertEqual([(f[0], f[1], f[2]) for f in axes], [
            (8, 16, 0x10030), (24, 16, 0x10031), (40, 16, 0xd0030),
            (56, 8, 0xd003d), (64, 8, 0xd003e)])
        self.assertEqual(self.lengths, decode(self.original)[1])
        self.assertEqual(self.lengths[(8, 1)], 72)  # 10 bytes including report ID
        self.assertEqual(self.lengths[(8, 2)], 56)  # 8 bytes including report ID
        self.assertEqual(self.lengths[(8, 0xa)], 72)

    def test_near_button_is_primary_and_far_button_is_secondary(self):
        fields_by_bit = {field[0]: field for field in self.fields[(8, 1)]}
        self.assertEqual(fields_by_bit[5][2], 0xd0044)  # physical near button -> BTN_STYLUS
        self.assertEqual(fields_by_bit[1][2], 0xd005a)  # physical farther button -> BTN_STYLUS2

    def test_only_three_field_meanings_change(self):
        original, _ = decode(self.original)
        expected = {key: list(value) for key, value in original.items()}
        expected[(8, 1)][1] = (1, 1, 0xd005a, False, 2)
        expected[(8, 1)][5] = (5, 1, 0xd0044, False, 2)
        pressure = expected[(8, 2)][9]
        self.assertEqual(pressure[:3], (40, 16, 0x10030))
        expected[(8, 2)][9] = (40, 16, 0xd0030, False, pressure[4])
        self.assertEqual(self.fields, expected)
        # Report02's feature retains Generic Desktop usage0x40.
        self.assertEqual(self.fields[(11, 2)][0][2], 0x10040)

    def test_fingerprints(self):
        self.assertEqual(len(self.original), 457)
        self.assertEqual(len(self.fixed), 462)
        self.assertEqual(hashlib.sha256(self.fixed).hexdigest(),
                         "618185c29f6b4ae5fe70c4cb847304d3fb67469f979eb79d65dd485ac00d699b")


if __name__ == "__main__":
    unittest.main()
