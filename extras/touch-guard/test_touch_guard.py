#!/usr/bin/env python3
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from touch_guard import Controller, KWinBackend, PenReader, StateStore, Touch


class Backend:
    def __init__(self, store):
        self.store = store
        self.changes = []
        self.fail = False

    def set_enabled(self, device, enabled):
        if not enabled:
            assert self.store.load()[device.key] is True, "journal must precede suppression"
        self.changes.append((device.key, enabled))
        if self.fail:
            raise RuntimeError("simulated lost D-Bus reply")
        device.enabled = enabled


class TouchGuardTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = StateStore(Path(self.directory.name) / "state.json")
        self.backend = Backend(self.store)
        self.controller = Controller(self.store, self.backend)
        self.touch = Touch("1" * 64, "/touch", "hub1", True, {}, "touchscreen")
        self.mouse = Touch("2" * 64, "/mouse", "hub1", True, {}, "mouse emulation")

    def test_proximity_suppresses_both_touch_and_legacy_mouse(self):
        self.controller.update({"hub1"}, [self.touch, self.mouse], 10)
        self.assertFalse(self.touch.enabled)
        self.assertFalse(self.mouse.enabled)
        self.assertEqual(len(self.store.load()), 2)

    def test_leaving_delays_restore_and_reentry_cancels_it(self):
        self.controller.update({"hub1"}, [self.touch], 10)
        self.controller.update(set(), [self.touch], 11)
        self.controller.update({"hub1"}, [self.touch], 11.2)
        self.controller.update({"hub1"}, [self.touch], 12)
        self.assertFalse(self.touch.enabled)
        self.controller.update(set(), [self.touch], 13)
        self.controller.update(set(), [self.touch], 13.5)
        self.assertTrue(self.touch.enabled)
        self.assertEqual(self.store.load(), {})

    def test_initially_disabled_touch_and_other_hub_untouched(self):
        self.touch.enabled = False
        self.mouse.group = "hub2"
        self.controller.update({"hub1"}, [self.touch, self.mouse], 10)
        self.controller.update(set(), [self.touch, self.mouse], 12)
        self.controller.update(set(), [self.touch, self.mouse], 13)
        self.assertEqual(self.backend.changes, [])
        self.assertFalse(self.touch.enabled)
        self.assertTrue(self.mouse.enabled)

    def test_new_process_recovers_owned_state_after_crash(self):
        self.controller.update({"hub1"}, [self.touch], 10)
        restarted = Controller(self.store, self.backend)
        restarted.restore([self.touch])
        self.assertTrue(self.touch.enabled)
        self.assertEqual(self.store.load(), {})

    def test_missing_interface_retains_recovery_until_replug(self):
        self.controller.update({"hub1"}, [self.touch], 10)
        self.controller.restore([])
        self.assertIn(self.touch.key, self.store.load())
        self.touch.group = "another-port"
        self.controller.restore([self.touch])
        self.assertTrue(self.touch.enabled)

    def test_ambiguous_identical_interfaces_are_not_modified(self):
        duplicate = Touch(self.touch.key, "/other", "hub2", True, {}, "touchscreen")
        self.controller.update({"hub1"}, [self.touch, duplicate], 10)
        self.assertEqual(self.backend.changes, [])

    def test_failed_disable_keeps_journal_and_retries_with_backoff(self):
        self.backend.fail = True
        self.controller.update({"hub1"}, [self.touch], 10)
        self.assertIn(self.touch.key, self.store.load())
        self.controller.update({"hub1"}, [self.touch], 10.1)
        self.assertEqual(len(self.backend.changes), 1)
        self.backend.fail = False
        self.controller.update({"hub1"}, [self.touch], 11.1)
        self.assertFalse(self.touch.enabled)

    def test_invalid_recovery_schema_is_rejected(self):
        self.store.path.write_text('{"schema":999}')
        with self.assertRaises(RuntimeError):
            self.store.load()

    def test_kwin_set_uses_a_dbus_variant(self):
        # Properties.Set has signature ssv; sending ssb is rejected by QtDBus.
        class Properties:
            enabled = True

            def Get(self, iface, name, **kwargs):
                return {"vendor": 0x34c7, "product": 0x2700,
                        "name": "RACERTECH Composite Device", "enabled": self.enabled}[name]

            def Set(self, iface, name, value, **kwargs):
                self_outer.assertEqual(kwargs["signature"], "ssv")
                self_outer.assertEqual(value.variant_level, 1)
                self.enabled = value.value

        self_outer = self
        props = Properties()
        backend = KWinBackend.__new__(KWinBackend)
        backend.dbus = SimpleNamespace(Boolean=lambda value, variant_level:
                                       SimpleNamespace(value=value, variant_level=variant_level))
        backend.properties = lambda path: props
        device = Touch("1" * 64, "/event24", "hub1", True,
                       {"name": "RACERTECH Composite Device"}, "touchscreen")
        with patch("touch_guard.sys_identity", return_value=device.info):
            backend.set_enabled(device, False)
        self.assertFalse(device.enabled)

    def test_dropped_frame_is_ignored_before_querying_current_proximity(self):
        class Pen:
            def read(self):
                return [SimpleNamespace(type=0, code=3, value=0),
                        SimpleNamespace(type=1, code=320, value=0),
                        SimpleNamespace(type=0, code=0, value=0)]

            def active_keys(self):
                return [320]

        reader = PenReader.__new__(PenReader)
        reader.devices = {"event21": (Pen(), {"group": "hub1"}, {320})}
        reader.dropped = set()
        self.assertEqual(reader.read(), {"hub1"})
        self.assertEqual(reader.dropped, set())


if __name__ == "__main__":
    unittest.main()
