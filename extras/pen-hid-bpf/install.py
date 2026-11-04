#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Install only the guarded pen correction; preserve display and original hwdb.

Use --destdir to stage files without root or system changes. The real installation
loads the correction on an attached matching device unless --no-load is supplied.
Uninstall removes only unchanged files recorded by this installer. Reconnect
after uninstalling to release any still-active kernel attachment.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

SOURCE = Path(__file__).resolve().parent
OBJECT = "0010-Bosto__BT-101A.bpf.o"
FILES = {
    f"/etc/udev-hid-bpf/{OBJECT}": SOURCE / "build" / OBJECT,
    "/etc/udev/hwdb.d/99-bosto-bt101a-buttons.hwdb": SOURCE / "99-bosto-bt101a-buttons.hwdb",
    "/etc/udev/rules.d/99-bosto-bt101a-buttons.rules": SOURCE / "99-bosto-bt101a-buttons.rules",
}
STATE = "/var/lib/bosto-pen-buttons/manifest.json"
ORIGINAL_SHA256 = "6f04ee782e6f0a79f3ab349bf4839c4ac1602795fa7534f73e4ce23c98ce23b5"
PREVIOUS_SHA256 = "d8087c1c59717519e3417be720ecf575f1e9b05edfa81301fb8daec74e3d7e27"
PREVIOUS_V2_SHA256 = "352ce78c6d2d221194999561ede19d0d33616017aa7e78e691a501b73c0d249b"
FIXED_SHA256 = "618185c29f6b4ae5fe70c4cb847304d3fb67469f979eb79d65dd485ac00d699b"
REPLACEABLE_SHA256 = {PREVIOUS_SHA256, PREVIOUS_V2_SHA256}
KNOWN = {ORIGINAL_SHA256, FIXED_SHA256, *REPLACEABLE_SHA256}
BPFFS = Path("/sys/fs/bpf/hid")
PIN_OBJECT = Path(OBJECT).stem.replace(":", "_").replace(".", "_")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe_path(root, name):
    path = root / name.lstrip("/")
    for candidate in (path, *path.parents):
        if candidate == root.parent:
            break
        if candidate.is_symlink():
            raise RuntimeError(f"Refusing symlink: {candidate}")
    return path


def atomic_write(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".bosto-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def refresh():
    subprocess.run(["systemd-hwdb", "update"], check=True)
    subprocess.run(["udevadm", "control", "--reload-rules"], check=True)


def attachment_plan(node, bpffs=BPFFS):
    """Replacement is allowed only for our recognized older correction.

    The loader's --replace removes all pins for one device. Therefore require
    that its directory contains exactly our object before using that option;
    an event-only foreign attachment would otherwise be invisible in the
    report-descriptor fingerprint.
    """
    fingerprint = digest((node / "report_descriptor").read_bytes())
    if fingerprint == FIXED_SHA256:
        return None
    if fingerprint == ORIGINAL_SHA256:
        return False
    if fingerprint not in REPLACEABLE_SHA256:
        raise RuntimeError(f"Unrecognized firmware descriptor; preserved device: {node}")
    pins = bpffs / node.name.replace(":", "_").replace(".", "_")
    if pins.is_symlink() or not pins.is_dir():
        raise RuntimeError(f"Cannot prove ownership of the current attachment: {pins}")
    entries = list(pins.iterdir())
    if len(entries) != 1 or entries[0].name != PIN_OBJECT or entries[0].is_symlink():
        raise RuntimeError(f"Preserved other HID-BPF attachments on {node.name}; reconnect after --no-load installation")
    return True


def verify_attachment(node, timeout=5):
    deadline = time.monotonic() + timeout
    while True:
        try:
            actual = digest((node / "report_descriptor").read_bytes())
        except FileNotFoundError:
            actual = "device temporarily absent"
        if actual == FIXED_SHA256:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Correction did not become active on {node.name}: {actual}; expected {FIXED_SHA256}")
        time.sleep(0.05)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destdir", type=Path)
    parser.add_argument("--no-load", action="store_true")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    staged = args.destdir is not None
    root = args.destdir.resolve() if staged else Path("/")
    if not staged and os.geteuid() != 0:
        raise RuntimeError("Run with sudo, or use --destdir for staging")
    if not staged and not Path("/usr/bin/udev-hid-bpf").is_file():
        raise RuntimeError("Install the distribution's udev-hid-bpf package first")

    state_path = safe_path(root, STATE)
    previous = json.loads(state_path.read_text()) if state_path.exists() else {}
    if args.uninstall:
        if not previous:
            print("No recorded pen correction installation; no files removed.")
            return
        refused = []
        removals = []
        for name in FILES:
            target = safe_path(root, name)
            if not target.exists():
                continue
            if digest(target.read_bytes()) != previous.get(name):
                refused.append(str(target))
                continue
            removals.append(target)
        if refused:
            raise RuntimeError("Preserved locally modified files: " + ", ".join(refused))
        for target in removals:
            target.unlink()
        state_path.unlink()
        if not staged:
            refresh()
        print("Pen correction removed. Reconnect the tablet to restore its original descriptor.")
        return

    load_plan = []
    if not staged and not args.no_load:
        for node in Path("/sys/bus/hid/devices").glob("0003:0ED1:7821.*"):
            replace = attachment_plan(node)
            if replace is None:
                print(f"Pen correction already active: {node.name}")
            else:
                load_plan.append((node, replace))

    payloads = {name: source.read_bytes() for name, source in FILES.items()}
    # Validate all destinations before changing any files. Never replace an
    # untracked file with different content, or overwrite a local modification.
    for name, data in payloads.items():
        target = safe_path(root, name)
        if target.exists():
            current = digest(target.read_bytes())
            if current != digest(data) and current != previous.get(name):
                raise RuntimeError(f"Preserved existing file with different content: {target}")

    before = {}
    try:
        for name, data in payloads.items():
            target = safe_path(root, name)
            before[target] = target.read_bytes() if target.exists() else None
            atomic_write(target, data)
        manifest = {name: digest(data) for name, data in payloads.items()}
        atomic_write(state_path, (json.dumps(manifest, indent=2) + "\n").encode(), 0o600)
    except BaseException:
        for target, data in before.items():
            if data is None:
                target.unlink(missing_ok=True)
            else:
                atomic_write(target, data)
        raise
    if staged:
        print(f"Staged pen correction in {root}; no system changes.")
        return

    refresh()
    print("Pen button correction and its calibrated axis ranges installed.")
    for node, replace in load_plan:
        command = ["/usr/bin/udev-hid-bpf", "add"]
        if replace:
            # Recheck just before removing pins, after the files are installed.
            if attachment_plan(node) is not True:
                raise RuntimeError(f"Device attachment changed during installation: {node.name}")
            command.append("--replace")
        command += [str(node), f"/etc/udev-hid-bpf/{OBJECT}"]
        subprocess.run(command, check=True)
        verify_attachment(node)
        print(f"Verified corrected pen descriptor on {node.name} (462 bytes).")
    print("Automatic loading is enabled for future tablet connections.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Pen correction: {exc}", file=sys.stderr)
        sys.exit(1)
