#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise installation safety in temporary staging roots only."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from test_semantics import array

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("pen_installer", HERE / "install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def invoke(self, *args, success=True):
        result = subprocess.run([sys.executable, str(HERE / "install.py"),
                                 "--destdir", str(self.root), *args],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result

    def test_roundtrip_preserves_original_pen_quirk(self):
        original = self.root / "etc/udev/hwdb.d/99-bosto-bt101a.hwdb"
        original.parent.mkdir(parents=True)
        original.write_text("original calibration\n")
        self.invoke()
        self.invoke()
        state = json.loads((self.root / installer.STATE.lstrip("/")).read_text())
        self.assertEqual(set(state), set(installer.FILES))
        self.invoke("--uninstall")
        self.assertEqual(original.read_text(), "original calibration\n")
        for name in installer.FILES:
            self.assertFalse((self.root / name.lstrip("/")).exists())

    def test_install_preserves_foreign_file_without_partial_writes(self):
        name = next(iter(installer.FILES))
        path = self.root / name.lstrip("/")
        path.parent.mkdir(parents=True)
        path.write_text("foreign file")
        self.invoke(success=False)
        self.assertEqual(path.read_text(), "foreign file")
        self.assertFalse((self.root / installer.STATE.lstrip("/")).exists())

    def test_uninstall_preserves_local_changes_and_all_other_files(self):
        self.invoke()
        name = next(iter(installer.FILES))
        path = self.root / name.lstrip("/")
        path.write_text("local edit")
        self.invoke("--uninstall", success=False)
        self.assertEqual(path.read_text(), "local edit")
        self.assertTrue(all((self.root / entry.lstrip("/")).exists()
                            for entry in installer.FILES))

    def test_symlink_destination_is_refused(self):
        external = self.root / "external"
        external.mkdir()
        (self.root / "etc").symlink_to(external, target_is_directory=True)
        self.invoke(success=False)
        self.assertEqual(list(external.iterdir()), [])

    def test_managed_older_object_can_be_updated(self):
        self.invoke()
        name = next(iter(installer.FILES))
        target = self.root / name.lstrip("/")
        target.write_bytes(b"previous managed object")
        state_path = self.root / installer.STATE.lstrip("/")
        state = json.loads(state_path.read_text())
        state[name] = installer.digest(target.read_bytes())
        state_path.write_text(json.dumps(state))
        self.invoke()
        self.assertEqual(target.read_bytes(), installer.FILES[name].read_bytes())

    def previous_attachment(self, version=1):
        node = self.root / "sys/0003:0ED1:7821.001C"
        node.mkdir(parents=True)
        previous = bytearray(array("bosto_original_descriptor"))
        previous[186:188] = bytes.fromhex("0b30000d00")
        if version == 1:
            previous[17] = 0x5a
            expected = installer.PREVIOUS_SHA256
        else:
            previous[33] = 2
            previous[29] = 6
            previous[22:22] = bytes.fromhex("095a")
            expected = installer.PREVIOUS_V2_SHA256
        self.assertEqual(installer.digest(previous), expected)
        (node / "report_descriptor").write_bytes(previous)
        pins = self.root / "bpffs" / node.name.replace(":", "_").replace(".", "_")
        (pins / installer.PIN_OBJECT).mkdir(parents=True)
        return node, pins

    def test_only_owned_previous_attachment_can_be_replaced(self):
        node, pins = self.previous_attachment()
        self.assertTrue(installer.attachment_plan(node, self.root / "bpffs"))
        (pins / "foreign_program").mkdir()
        with self.assertRaisesRegex(RuntimeError, "Preserved other"):
            installer.attachment_plan(node, self.root / "bpffs")

    def test_missing_ownership_evidence_blocks_replacement(self):
        node, pins = self.previous_attachment()
        (pins / installer.PIN_OBJECT).rmdir()
        pins.rmdir()
        with self.assertRaisesRegex(RuntimeError, "Cannot prove ownership"):
            installer.attachment_plan(node, self.root / "bpffs")

    def test_owned_v2_attachment_can_be_replaced(self):
        node, pins = self.previous_attachment(version=2)
        self.assertTrue(installer.attachment_plan(node, self.root / "bpffs"))
        (pins / "foreign_program").mkdir()
        with self.assertRaisesRegex(RuntimeError, "Preserved other"):
            installer.attachment_plan(node, self.root / "bpffs")

    def test_load_verification_checks_actual_descriptor(self):
        node, _ = self.previous_attachment()
        with self.assertRaisesRegex(RuntimeError, "did not become active"):
            installer.verify_attachment(node, timeout=0)
        (node / "report_descriptor").write_bytes(array("bosto_fixed_descriptor"))
        self.assertIsNone(installer.verify_attachment(node, timeout=0))
        self.assertIsNone(installer.attachment_plan(node, self.root / "bpffs"))


if __name__ == "__main__":
    unittest.main()
