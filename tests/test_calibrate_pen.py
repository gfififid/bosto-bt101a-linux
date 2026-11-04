"""Descriptor-specific calibration guards prevent accidental range changes."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("calibrate_pen", Path(__file__).parents[1] / "tools/calibrate_pen.py")
cal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cal)


class CalibrationGuardTests(unittest.TestCase):
    def device(self, digest):
        return {"name": cal.NAME, "usb_id": "0ed1:7821", "descriptor_sha256": digest}

    def test_known_original_and_fixed_ranges(self):
        self.assertEqual(cal.expected_max(self.device(cal.DESCRIPTOR_SHA256))["x"], 8191)
        self.assertEqual(cal.expected_max(self.device(cal.FIXED_DESCRIPTOR_SHA256))["x"], 17920)
        for digest in cal.OLDER_FIXED_DESCRIPTORS:
            self.assertEqual(cal.expected_max(self.device(digest))["x"], 17920)
        with self.assertRaises(RuntimeError):
            cal.expected_max(self.device("0" * 64))

    def test_backups_cannot_cross_descriptor_revisions(self):
        for digest in (cal.DESCRIPTOR_SHA256, cal.FIXED_DESCRIPTOR_SHA256):
            device = self.device(digest)
            axes = {axis: dict(value=0, minimum=0, maximum=maximum, fuzz=0, flat=0, resolution=100)
                    for axis, maximum in cal.expected_max(device).items()}
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "backup.json"
                cal.save_backup(path, device, axes)
                self.assertEqual(cal.load_backup(path, device), axes)
                other = cal.FIXED_DESCRIPTOR_SHA256 if digest == cal.DESCRIPTOR_SHA256 else cal.DESCRIPTOR_SHA256
                with self.assertRaises(RuntimeError):
                    cal.load_backup(path, self.device(other))
                data = json.loads(path.read_text())
                data["original_axes"]["x"]["maximum"] = 12345
                path.write_text(json.dumps(data))
                with self.assertRaises(RuntimeError):
                    cal.load_backup(path, device)


if __name__ == "__main__":
    unittest.main()
