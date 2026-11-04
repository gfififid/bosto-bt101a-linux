#!/usr/bin/env python3
"""Suppress only BT-101A touch while its pen is in proximity (KDE Wayland).

Run as the desktop user. Requires dbus-python and python-evdev; never grabs,
rewrites, or synthesizes pen events. A private recovery journal allows the
user service's ExecStopPost and next startup to undo owned changes.
"""

import argparse
from dataclasses import dataclass
import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import signal
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

SERVICE = "org.kde.KWin"
IFACE = "org.kde.KWin.InputDevice"
ROOT = "/org/kde/KWin/InputDevice"
PEN_IDS = (0x0ED1, 0x7821)
TOUCH_IDS = (0x34C7, 0x2700)
PEN_NAMES = {"Pen Tablet  Pen Tablet  Stylus", "Pen Tablet  Pen Tablet  Pen"}
LOG = logging.getLogger("bosto-touch-guard")


def read_text(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def sys_identity(event):
    """Return a USB identity, excluding event numbers and transient HID IDs."""
    path = (Path("/sys/class/input") / event / "device").resolve()
    try:
        ids = (int(read_text(path / "id/vendor"), 16),
               int(read_text(path / "id/product"), 16))
    except ValueError:
        return None
    if ids not in (PEN_IDS, TOUCH_IDS):
        return None
    interface = next((p for p in (path, *path.parents)
                      if (p / "bInterfaceNumber").is_file()), None)
    usb = next((p for p in (path, *path.parents)
                if (p / "idVendor").is_file() and (p / "idProduct").is_file()), None)
    if interface is None or usb is None:
        return None
    return {"ids": ids, "name": read_text(path / "name"),
            "interface": read_text(interface / "bInterfaceNumber").lower(),
            "serial": read_text(usb / "serial"), "group": str(usb.parent),
            "event": event, "sys_path": str(path)}


def touch_key(info, kind):
    # KWin persists enabled by vendor/product/name rather than USB port. Use
    # interface + serial + kind to recover after reconnect on a different port.
    identity = [*info["ids"], info["name"], info["interface"], info["serial"], kind]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=True).encode()).hexdigest()


@dataclass
class Touch:
    key: str
    path: str
    group: str
    enabled: bool
    info: dict
    kind: str


class StateStore:
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        if not self.path.exists():
            return {}
        if self.path.is_symlink() or self.path.stat().st_uid != os.getuid():
            raise RuntimeError("Recovery file must be owned by the desktop user")
        saved = json.loads(self.path.read_text())
        if saved.get("schema") != 1 or saved.get("uid") != os.getuid():
            raise RuntimeError("Unsupported recovery file or user")
        records = saved.get("owned")
        if not isinstance(records, dict) or any(
                not re.fullmatch(r"[0-9a-f]{64}", key) or value is not True
                for key, value in records.items()):
            raise RuntimeError("Invalid recovery records")
        return records

    def save(self, owned):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.path.is_symlink():
            raise RuntimeError("Refusing a symlink recovery file")
        with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent,
                                         prefix=".touch-guard-", delete=False) as stream:
            temporary = Path(stream.name)
            try:
                json.dump({"schema": 1, "uid": os.getuid(), "owned": owned}, stream)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
                os.chmod(temporary, 0o600)
                os.replace(temporary, self.path)
            finally:
                temporary.unlink(missing_ok=True)


class Controller:
    def __init__(self, store, backend, delay=0.4):
        self.store, self.backend, self.delay = store, backend, delay
        self.owned = store.load()
        self.previous = set()
        self.release_at = {}
        self.retry_at = {}

    @staticmethod
    def unique_devices(devices):
        buckets = {}
        for device in devices:
            buckets.setdefault(device.key, []).append(device)
        # Refuse ambiguous identical tablets rather than touching another unit.
        return {key: items[0] for key, items in buckets.items() if len(items) == 1}

    def restore(self, devices, only=None, now=None):
        now = time.monotonic() if now is None else now
        available = self.unique_devices(devices)
        for key in list(self.owned):
            if only is not None and key not in only:
                continue
            if now < self.retry_at.get(key, 0):
                continue
            device = available.get(key)
            if device is None:
                continue  # Keep recovery ownership across a disconnect.
            try:
                if not device.enabled:
                    self.backend.set_enabled(device, True)
                del self.owned[key]
                self.store.save(self.owned)
                self.retry_at.pop(key, None)
                LOG.info("Touch restored (%s)", device.kind)
            except Exception as exc:
                self.retry_at[key] = now + 1
                LOG.warning("Cannot restore touch yet: %s", exc)

    def update(self, groups, devices, now):
        groups = set(groups)
        for group in self.previous - groups:
            self.release_at[group] = now + self.delay
        for group in groups:
            self.release_at.pop(group, None)
        self.previous = groups
        waiting = {group for group, deadline in self.release_at.items() if now < deadline}
        self.release_at = {group: deadline for group, deadline in self.release_at.items()
                           if now < deadline}
        suppressed = groups | waiting
        available = self.unique_devices(devices)
        restore = {key for key, device in available.items() if device.group not in suppressed}
        self.restore(devices, only=restore, now=now)
        for key, device in available.items():
            if device.group not in suppressed or not device.enabled or now < self.retry_at.get(key, 0):
                continue
            # Record before Set: even a lost D-Bus reply can be recovered.
            if key not in self.owned:
                self.owned[key] = True
                self.store.save(self.owned)
            try:
                self.backend.set_enabled(device, False)
                self.retry_at.pop(key, None)
                LOG.info("Touch suppressed (%s)", device.kind)
            except Exception as exc:
                self.retry_at[key] = now + 1
                LOG.warning("Cannot suppress touch yet: %s", exc)


class KWinBackend:
    def __init__(self):
        import dbus
        self.dbus = dbus
        self.bus = dbus.SessionBus()

    def owner(self):
        try:
            return self.bus.get_name_owner(SERVICE)
        except self.dbus.DBusException:
            return None

    def properties(self, path):
        proxy = self.bus.get_object(SERVICE, path, introspect=False)
        return self.dbus.Interface(proxy, "org.freedesktop.DBus.Properties")

    def discover(self):
        if self.owner() is None:
            return []
        proxy = self.bus.get_object(SERVICE, ROOT, introspect=False)
        xml = self.dbus.Interface(proxy, "org.freedesktop.DBus.Introspectable").Introspect(timeout=2)
        devices = []
        for node in ET.fromstring(str(xml)).findall("node"):
            event = node.get("name", "")
            if not re.fullmatch(r"event\d+", event):
                continue
            info = sys_identity(event)
            if info is None or info["ids"] != TOUCH_IDS:
                continue
            path = ROOT + "/" + event
            props = self.properties(path).GetAll(IFACE, timeout=2)
            ids = (int(props.get("vendor", -1)), int(props.get("product", -1)))
            if ids != TOUCH_IDS or str(props.get("name")) != info["name"]:
                continue
            if info["interface"] == "01" and bool(props.get("touch")):
                kind = "touchscreen"
            elif info["interface"] == "02" and bool(props.get("pointer")):
                kind = "mouse emulation"
            else:
                continue
            devices.append(Touch(touch_key(info, kind), path, info["group"],
                                 bool(props["enabled"]), info, kind))
        return devices

    def set_enabled(self, device, enabled):
        event = device.path.rsplit("/", 1)[-1]
        current = sys_identity(event)
        if current is None or current != device.info:
            raise RuntimeError("Input device changed while applying touch state")
        props = self.properties(device.path)
        ids = (int(props.Get(IFACE, "vendor", timeout=2)),
               int(props.Get(IFACE, "product", timeout=2)))
        if ids != TOUCH_IDS or str(props.Get(IFACE, "name", timeout=2)) != device.info["name"]:
            raise RuntimeError("KWin input device identity changed")
        props.Set(IFACE, "enabled", self.dbus.Boolean(enabled, variant_level=1),
                  signature="ssv", timeout=2)
        if bool(props.Get(IFACE, "enabled", timeout=2)) != enabled:
            raise RuntimeError("KWin did not retain touch state")
        device.enabled = enabled


class PenReader:
    def __init__(self):
        import evdev
        self.evdev = evdev
        self.devices = {}
        self.warned = set()
        self.dropped = set()

    def scan(self):
        present = {}
        for event in Path("/sys/class/input").glob("event*"):
            info = sys_identity(event.name)
            if info is None or info["ids"] != PEN_IDS or info["name"] not in PEN_NAMES:
                continue
            if info["interface"] != "00":
                continue
            present[event.name] = info
        for name, (device, info, active) in list(self.devices.items()):
            if present.get(name) != info:
                device.close()
                del self.devices[name]
                self.dropped.discard(name)
        for name, info in present.items():
            if name in self.devices:
                continue
            try:
                device = self.evdev.InputDevice("/dev/input/" + name)
                if (device.info.vendor, device.info.product) != PEN_IDS or device.name not in PEN_NAMES:
                    device.close()
                    continue
                keys = device.capabilities().get(self.evdev.ecodes.EV_KEY, [])
                if not ({320, 321} & set(keys)):
                    device.close()
                    continue
                active = set(device.active_keys()) & {320, 321}
                self.devices[name] = (device, info, active)
                self.warned.discard(name)
            except OSError as exc:
                if name not in self.warned:
                    LOG.warning("Cannot read tablet pen %s: %s", name, exc)
                    self.warned.add(name)

    def read(self):
        for name, (device, info, active) in list(self.devices.items()):
            try:
                for event in device.read():
                    if event.type == 0 and event.code == 3:  # SYN_DROPPED
                        self.dropped.add(name)
                        continue
                    if name in self.dropped:
                        # Kernel contract: ignore the incomplete queued frame,
                        # then query current state after the next SYN_REPORT.
                        if event.type == 0 and event.code == 0:
                            active.clear()
                            active.update(set(device.active_keys()) & {320, 321})
                            self.dropped.discard(name)
                        continue
                    if event.type == 1 and event.code in (320, 321):
                        (active.add if event.value else active.discard)(event.code)
            except BlockingIOError:
                pass
            except OSError:
                device.close()
                del self.devices[name]
                self.dropped.discard(name)
        return {info["group"] for _, info, active in self.devices.values() if active}

    def close(self):
        for device, _, _ in self.devices.values():
            device.close()
        self.devices.clear()
        self.dropped.clear()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore", action="store_true", help="recover only changes owned by this helper")
    parser.add_argument("--status", action="store_true", help="read-only device and recovery status")
    parser.add_argument("--release-delay", type=float, default=0.4)
    args = parser.parse_args(argv)
    if os.getuid() == 0:
        parser.error("Run as the logged-in KDE desktop user, without sudo")
    if not 0.1 <= args.release_delay <= 2:
        parser.error("Release delay must be between 0.1 and 2 seconds")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    state_home = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local/state")))
    store = StateStore(state_home / "bosto-display/touch-guard.json")
    backend = KWinBackend()
    if args.status:
        devices = backend.discover()
        print(json.dumps({"kwin_running": bool(backend.owner()), "owned_interfaces": len(store.load()),
                          "devices": [{"kind": d.kind, "enabled": d.enabled,
                                       "usb_group": d.group} for d in devices]}, indent=2))
        return 0
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/{}".format(os.getuid())))
    with (runtime / "bosto-touch-guard.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            LOG.error("Another touch guard instance is already running")
            return 1
        controller = Controller(store, backend, args.release_delay)
        if args.restore:
            for attempt in range(5):
                try:
                    controller.restore(backend.discover())
                except Exception as exc:
                    LOG.warning("Touch recovery waiting for KDE: %s", exc)
                if not controller.owned:
                    break
                time.sleep(0.2)
            return 0  # Disconnected interfaces remain journaled for next login.
        reader = PenReader()
        stopped = False

        def stop(signum, frame):
            nonlocal stopped
            stopped = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        owner, devices, next_scan = None, [], 0
        LOG.info("BT-101A touch guard running; pen events remain native")
        try:
            while not stopped:
                now = time.monotonic()
                if now >= next_scan:
                    reader.scan()
                    current_owner = backend.owner()
                    try:
                        devices = backend.discover()
                        if current_owner != owner:
                            controller.restore(devices)
                        owner = current_owner
                    except Exception as exc:
                        devices = []
                        LOG.warning("Waiting for KDE input devices: %s", exc)
                    next_scan = now + 1
                groups = reader.read()
                controller.update(groups, devices, now)
                time.sleep(0.02)
        finally:
            reader.close()
            try:
                controller.restore(backend.discover())
            except Exception as exc:
                LOG.warning("Touch recovery retained for next startup: %s", exc)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        LOG.error("Touch guard failed: %s", exc)
        sys.exit(1)
