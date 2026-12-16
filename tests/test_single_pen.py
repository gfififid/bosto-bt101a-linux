"""Check the opt-in rule without installing it or accessing the host's devices."""
from fnmatch import fnmatchcase
import importlib.util
from pathlib import Path
import re
import shutil
import subprocess
import unittest


ROOT = Path(__file__).parents[1]
RULE = ROOT / "udev/99-bosto-bt101a-single-pen.rules"
spec = importlib.util.spec_from_file_location("calibrate_pen", ROOT / "tools/calibrate_pen.py")
cal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cal)


class SinglePenTests(unittest.TestCase):
    def setUp(self):
        lines = [line for line in RULE.read_text().splitlines() if not line.startswith("#")]
        rule, = "\n".join(lines).replace("\\\n", "").strip().splitlines()
        self.conditions = dict(re.findall(r'([\w{}]+)=="([^"]+)"', rule))
        self.assertEqual(re.findall(r'([\w{}]+)="([^"]+)"', rule), [("ENV{LIBINPUT_IGNORE_DEVICE}", "1")])

    def test_exact_alternate_collection_only(self):
        expected = {
            "ACTION": "add|change", "SUBSYSTEM": "input", "KERNEL": "event[0-9]*",
            "ENV{ID_BUS}": "usb", "ENV{ID_VENDOR_ID}": "0ed1", "ENV{ID_MODEL_ID}": "7821",
            "ENV{ID_USB_INTERFACE_NUM}": "00", "ENV{ID_INPUT_TABLET}": "1",
            "ATTRS{name}": "Pen Tablet  Pen Tablet  Pen",
            "ATTRS{modalias}": "input:b0003v0ED1p7821e0111-e0,1,3,4,k140,141,14A,14B,ra0,1,18,1A,1B,m4,lsfw",
        }
        for key, value in expected.items():
            self.assertEqual(self.conditions[key], value, key)
        self.assertFalse(fnmatchcase(cal.NAME, self.conditions["ATTRS{name}"]))

    def test_only_original_and_current_descriptor(self):
        self.assertEqual(self.conditions["PROGRAM"], "/usr/bin/sha256sum /sys%p/device/device/report_descriptor")
        patterns = self.conditions["RESULT"].split("|")
        self.assertCountEqual(patterns, [digest + " *" for digest in
                                        (cal.DESCRIPTOR_SHA256, cal.FIXED_DESCRIPTOR_SHA256)])
        for digest in ("0" * 64, *cal.OLDER_FIXED_DESCRIPTORS):
            self.assertFalse(any(fnmatchcase(digest + "  /sys/example", p) for p in patterns))

    @unittest.skipUnless(shutil.which("udevadm"), "udevadm unavailable")
    def test_udev_syntax(self):
        if "verify" not in subprocess.check_output(["udevadm", "--help"], text=True):
            self.skipTest("udevadm lacks verify")
        subprocess.run(["udevadm", "verify", str(RULE)], check=True)


if __name__ == "__main__":
    unittest.main()
