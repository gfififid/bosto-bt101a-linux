"""Exercise the KDE mapping and rollback paths without using a session bus."""
from contextlib import redirect_stdout
from copy import deepcopy
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("map_inputs", Path(__file__).parents[1] / "tools/map_inputs.py")
mapping = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mapping)


def device(index, name, ids=mapping.PEN_IDS, *, tablet=False, touch=False):
    properties = {
        "name": ("s", name), "vendor": ("u", ids[0]), "product": ("u", ids[1]),
        "tabletTool": ("b", tablet), "touch": ("b", touch), "enabled": ("b", True),
        "outputName": ("s", ""), "outputArea": ("(dddd)", [0., 0., .5, .5]),
        "inputArea": ("(dddd)", [0., 0., 1., 1.]), "mapToWorkspace": ("b", tablet),
        "size": ("(dd)", [217., 135.]), "calibrationMatrix": ("s", "identity"),
    }
    return {"path": mapping.ROOT + "/event" + str(index),
            "properties": {k: {"type": t, "data": v} for k, (t, v) in properties.items()}}


class MappingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "kcminputrc"
        self.pen = device(1, mapping.STYLUS, tablet=True)
        self.alt = device(2, mapping.ALTERNATE, tablet=True)
        self.touch = device(3, mapping.TOUCHSCREEN, mapping.TOUCH_IDS, touch=True)
        self.devices = [self.pen, self.alt, self.touch,
                        device(4, mapping.TOUCHSCREEN, mapping.TOUCH_IDS),
                        device(5, "Unknown", tablet=True), device(6, "Unknown", mapping.TOUCH_IDS, touch=True)]
        self.writes = []
        self.group = mapping.config_group(mapping.identity(self.pen))
        self.config.write_bytes(self.group + b"\nMapToWorkspace=true\nOutputArea=0,0,0.5,0.5\n")

    def bus(self, args):
        if args == ["busctl", "--user", "--list", "tree", mapping.SERVICE]:
            return "\n".join(d["path"] for d in self.devices)
        if "get-property" in args:
            path, _, name = args[-3:]
            props = next(d["properties"] for d in self.devices if d["path"] == path)
            if name not in props:
                raise mapping.MappingError("Property unavailable")
            return json.dumps(props[name])
        self.assertEqual(args[:4], ["busctl", "--user", "set-property", mapping.SERVICE])
        path, interface, name, signature, *values = args[4:]
        self.assertEqual(interface, mapping.IFACE)
        props = next(d["properties"] for d in self.devices if d["path"] == path)
        self.assertEqual(props[name]["type"], signature)
        if signature == "b":
            self.assertIn(values, [["true"], ["false"]])
            data = values[0] == "true"
        elif signature == "(dddd)":
            data = list(map(float, values))
        else:
            data = values[0]
        self.writes.append((path, name))
        props[name]["data"] = data
        return ""

    def invoke(self, *args):
        with patch.object(mapping, "command", self.bus), patch.object(mapping, "ensure_output"), \
                patch.object(mapping, "config_path", return_value=self.config), patch.object(os, "geteuid", return_value=1000), \
                patch.object(sys, "argv", ["map_inputs.py", "--backup-dir", str(self.root), *args]), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(mapping.main(), 0)
            return output.getvalue()

    def test_scoped_mapping_roundtrip_after_reconnect(self):
        original = deepcopy(self.devices)
        self.invoke("--apply-touch", "--reset-pen-area")
        pen = self.pen["properties"]
        self.assertFalse(pen["mapToWorkspace"]["data"])
        self.assertEqual(pen["outputArea"]["data"], [0., 0., 1., 1.])
        self.assertEqual(pen["outputName"]["data"], "DVI-I-1")
        self.assertEqual(self.touch["properties"]["outputName"]["data"], "DVI-I-1")
        self.assertEqual(self.alt, original[1])
        self.assertEqual(self.devices[3:], original[3:])
        self.assertEqual(len(self.writes), 4)
        self.invoke("--apply-touch", "--reset-pen-area")
        self.assertEqual(len(self.writes), 4)
        backup, = self.root.glob("*/backup.json")
        self.config.write_bytes(self.group + b"\nMapToWorkspace=false\nOutputUuid=test\nLeftHanded=true\n")
        self.pen["path"] = mapping.ROOT + "/event12"
        self.invoke("--restore", str(backup))
        self.assertEqual(self.pen["properties"], original[0]["properties"])
        self.assertEqual(self.touch, original[2])
        restored = self.config.read_bytes()
        self.assertIn(b"MapToWorkspace=true", restored)
        self.assertIn(b"LeftHanded=true", restored)
        self.assertNotIn(b"OutputUuid=", restored)

    def test_show_allows_older_kwin_and_does_not_write(self):
        output = self.invoke("--show")
        self.assertIn("(alternate)", output)
        self.assertIn("supportsPressureRange: unavailable", output)
        self.assertEqual(self.writes, [])

    def test_missing_or_ambiguous_stylus_prevents_all_writes(self):
        self.devices.remove(self.pen)
        with self.assertRaisesRegex(mapping.MappingError, "Stylus"):
            self.invoke("--apply-touch", "--reset-pen-area")
        self.devices.extend([self.pen, device(7, mapping.STYLUS, tablet=True)])
        with self.assertRaisesRegex(mapping.MappingError, "Multiple"):
            self.invoke("--reset-pen-area")
        self.assertEqual(self.writes, [])

    def test_alternate_remains_restorable_from_older_backups(self):
        change = {"device": mapping.identity(self.alt), "properties": {"outputName": {"type": "s", "data": ""}}}
        backup = {"schema_version": 1, "uid": os.getuid(), "changes": [change]}
        self.assertEqual(mapping.match_backup(backup, self.devices), [change])
        with self.assertRaisesRegex(mapping.MappingError, "single-pen.sh --undo"):
            mapping.match_backup(backup, [self.pen])
        change["properties"] = {"mapToWorkspace": {"type": "b", "data": True}}
        for target in (self.alt, self.touch):
            change["device"] = mapping.identity(target)
            with self.assertRaises(mapping.MappingError):
                mapping.match_backup(backup, self.devices)
        for invalid in ("false", 1, None):
            with self.assertRaises(mapping.MappingError):
                mapping.validate_property("mapToWorkspace", {"type": "b", "data": invalid})


if __name__ == "__main__":
    unittest.main()
