# Bosto BT-101A Linux driver

[Русская инструкция](README.ru.md)

Experimental Linux support for the **Bosto BT-101A Touch** USB pen display.
The application sends baseline JPEG frames to the RacerTech MI8808 display
controller and uses EVDI to expose a normal DRM monitor to the desktop.

| Component | USB ID | Support |
| --- | --- | --- |
| USB display | `34c7:2700` | Native `1280×800` desktop and test image |
| Pen | `0ed1:7821` | Native Linux HID input; coordinate and barrel-button corrections |
| Touchscreen | `34c7:2700`, interface 1 | KDE output mapping and optional pen-proximity suppression |

Verified on Fedora 44, KDE Plasma Wayland, x86-64, with kernel
`7.3.0-4.cachyrt1.fc44.x86_64`. The hardware test reached **59.4 desktop updates/s**
with a 60 fps target. Pen position, pressure, drawing and touch mapping were
also tested. Other distributions, architectures and Bosto revisions need their
own verification. The driver currently supports one connected display.

## Build

Dependencies: a C compiler, Make, pkg-config, libusb 1.0 development files,
libjpeg-turbo development files, libdrm development files, Python 3, and headers
for the exact running kernel.

Fedora userspace build dependencies:

```bash
sudo dnf install gcc make pkgconf-pkg-config libusb1-devel libjpeg-turbo-devel libdrm-devel
```

Install the matching kernel development package separately. Custom/RT kernels
need their corresponding development package. The build expects
`/lib/modules/$(uname -r)/build` to exist.

```bash
make -j4
make module -j4
make test
```

EVDI source is included at a pinned revision, so these build commands do not
download source code. `make module` builds for the current kernel. Override the
compiler if necessary with `make CC=clang`.

## First hardware test

From the project directory:

```bash
sudo ./build/bosto-display --probe
sudo ./build/bosto-display --pattern
```

`--probe` reads the USB status and EDID. `--pattern` sends a `1280×800` color-bar
image. A successful transfer message confirms the USB transfer; check the
physical screen for the image. EVDI is not required for this test.

## Run manually

```bash
sudo ./run-display.sh
```

The launcher loads the matching local EVDI module if needed, then starts the
display application. Enable the new `DVI-I-1` monitor in desktop display settings
if it is not enabled automatically. Keep the process running; Ctrl+C stops it
and disconnects the virtual monitor.

The default target is 60 fps at JPEG quality 90. The 60 Hz DRM mode and the rate
of changed frames transferred over USB are different measurements.

```bash
sudo ./run-display.sh --fps 60 --stats
```

While measuring, move a window or draw. `--stats` reports changed updates/s,
JPEG throughput and capture/encoding/USB time every two seconds. An idle desktop
needs few or no updates. The target rate is a cap, not a throughput guarantee.

## Install automatic startup

After a successful manual test and build:

```bash
sudo ./scripts/install.sh --autostart
```

The installer copies the application, its EVDI library and the current-kernel
module into a root-owned installation under `/usr/local/lib/bosto-display`.
Systemd and udev start a display service for the matching USB device at boot or
when it is connected, and stop that instance when it is unplugged. A terminal
and password prompt are not needed for subsequent automatic starts. Stop a
manually launched copy before enabling the service so two processes do not
claim the same USB interface.

For optional DKMS registration of the included EVDI module, when DKMS is
installed and no conflicting EVDI registration exists:

```bash
sudo ./scripts/install.sh --autostart --dkms
```

Without DKMS, rebuild and reinstall after a kernel update. DKMS also requires
matching headers for each new kernel. Module signing for Secure Boot is not
automated by this project.

To stage installation files without changing system services:

```bash
./scripts/install.sh --destdir ./build/stage --autostart
```

Remove the installed display service and files with:

```bash
sudo ./scripts/uninstall.sh
```

The pen coordinate override is preserved by default. See the next section for
its separate rollback.

## Pen coordinates and touch mapping

The inspected BT-101A Stylus descriptor makes Linux advertise an incorrect X
maximum of `8191`; the active pen report uses `17920`. A broad distro quirk for
another Bosto model can also give this pen an incorrect physical size. For the
matching inspected revision:

```bash
sudo ./fix-pen.sh
```

The script checks the HID descriptor fingerprint and installs
`/etc/udev/hwdb.d/99-bosto-bt101a.hwdb`. The exact Stylus collection receives
X range `0..17920`, Y range `0..10240`, and axis resolutions `83/76` units/mm.
Pressure and the separate report-`0A` Pen collection are unchanged. Reconnect
the tablet afterward so libinput and the desktop reopen it with the new ranges.

To remove that override, run `sudo ./fix-pen.sh --undo` and reconnect again.

For KDE Plasma Wayland, run this as the logged-in desktop user, **without sudo**,
after the display is enabled:

```bash
python3 tools/map_inputs.py --apply-touch --reset-pen-area
```

It maps the touchscreen and **Stylus** to `DVI-I-1`. The `--reset-pen-area`
option turns off spanning all screens and uses the full area of one monitor.
Use `--output NAME` if the connector differs. The alternate Pen, pressure curve
and button assignments are left alone. The helper creates a backup before
making changes. Use `--restore BACKUP_JSON` to restore it or
`python3 tools/map_inputs.py --show` to inspect current settings without changes.

## Pen side buttons and touch suppression

The inspected firmware also labels its second barrel button bit as constant padding.
An optional HID-BPF correction exposes both barrel buttons and fixes the
report-02 pressure usage that overwrites X. Requires HID-BPF struct_ops kernel
support, `udev-hid-bpf`, clang, and kernel development headers. From the root:

```bash
make -C extras/pen-hid-bpf
make test-pen-bpf
sudo ./extras/pen-hid-bpf/install.sh
```

The complete original descriptor is checked before any change. The installer
adds its own physical-size override and loads automatically on future connects.
It does not flash firmware. Uninstall with
`sudo ./extras/pen-hid-bpf/uninstall.sh`, then reconnect the tablet.

In KDE configure **Pen Tablet Pen Tablet Stylus** and save assignments with
Apply. The separate **Pen** entry is a firmware-advertised alternative report
format; its settings do not control the active Stylus device.
Pen button 1 is closer to the nib and Pen button 2 is farther away, matching
the illustration in KDE settings.

If keyboard assignments such as Ctrl+Z do nothing with a non-English layout,
try the English layout. This matches [KDE bug 507462](https://bugs.kde.org/show_bug.cgi?id=507462);
the tested KWin logged a keycode-conversion error despite receiving both buttons.

To disable touch whenever the pen is near and restore it 400 ms after leaving,
install the optional session helper as the logged-in KDE user, **without sudo**:

```bash
bash extras/touch-guard/install-touch-guard.sh
```

Dependencies: `dbus-python`, `evdev` (Fedora: `python3-dbus`, `python3-evdev`),
and read access to the native pen event devices. The tested user already had
that access. The helper starts at KDE login and temporarily disables only the
same tablet's touch and mouse-emulation interfaces. Stop/crash recovery uses a
private journal. Leave the physical touch switch enabled.

To disable the helper and restore its changes:

```bash
systemctl --user disable --now bosto-touch-guard.service
```

See [pen correction](extras/pen-hid-bpf/README.md) and
[touch helper](extras/touch-guard/README.md) for details.

## Optional single pen in KDE

On the tested BT-101A Touch, only **Stylus** delivered motion, pressure and tilt.
The firmware's alternate **Pen** collection stayed idle. The optional filter
applies to all users and all [libinput](https://wayland.freedesktop.org/libinput/doc/latest/ignoring-devices.html)
clients on this computer. Both evdev nodes remain available to diagnostics
and the touch guard.

1. Connect one tablet and run `./scripts/single-pen.sh --check`. This checks
   device compatibility and rule installation. It cannot tell which collection
   delivers strokes.
2. Run `python3 tools/inspect_pen.py --seconds 10` and draw several strokes.
   Confirm that `tip_down_frames` is positive for **Stylus** and both frame
   counters stay at zero for **Pen**. Keep both devices if **Pen** is active
   or the diagnostic reports read errors.
3. Run `sudo ./scripts/single-pen.sh` and reconnect the USB data cable.
   KDE should show only **Stylus**. The selector disappears when there is
   just one tablet.

To undo, run `sudo ./scripts/single-pen.sh --undo` and reconnect the USB cable.
Also do this before restoring a legacy mapping backup that contains **Pen**.

### KDE Plasma 6.8.4 on Wayland

| Setting | Observed behavior |
| --- | --- |
| Display and mapped area | Choose the Bosto output to draw on its screen. [KDE disables the area selector](https://github.com/KDE/plasma-desktop/blob/v6.8.4/kcms/tablet/ui/DisplayTab.qml#L96-L110) with “Follow current screen”. Cropping the physical input surface is unavailable. |
| Orientation and calibration | Rotation and calibration offsets affect coordinates. Left-handed mode rotates coordinates by 180°. |
| Pen and Mouse | Pen tracks the tip directly. Mouse moves the cursor by relative motion. Cursor sync lets a physical mouse continue from the last pen position. |
| Pressure | The curve and upper pressure limit affect the values sent to applications. Move the pen out of proximity and back after changing the range. |
| Pad | The physical touch switch does not expose a configurable pad button. [KDE shows this tab even on devices without pad controls](https://github.com/KDE/plasma-desktop/blob/v6.8.4/kcms/tablet/ui/main.qml#L195-L206) and offers no per-model switch to hide it. |

After reconnecting, KDE may show “Follow current screen” while the saved
mapping still works. To edit the mapped area, select the Bosto output again
and click Apply.

## Diagnostics and limits

```bash
python3 tools/diagnose.py
python3 tools/calibrate_pen.py --show
python3 tools/inspect_pen.py --seconds 20
```

These commands read device information or a short, tablet-only input sample.
The diagnostics exclude keyboard input and serial properties. The calibration
helper's explicit `--apply`/`--restore` actions are for a temporary, backed-up
axis correction; the persistent solution is `fix-pen.sh`.

Supported desktop buffers are 32-bit XRGB/ARGB, with frame dimensions aligned
to 16×8 pixels and within the native panel. Full-frame transfer is the tested
default. `--damage` enables experimental partial updates; hardware validation
of that option is still outstanding. Brightness control, audio, DDC/CI,
suspend/resume and broader device support are not implemented or validated.
The display application exits on a USB error; automatic startup manages a new
service instance for a reconnected USB device.

Protocol details and firmware fingerprints are in [PROTOCOL.md](PROTOCOL.md).
This repository contains source only; build outputs and local diagnostic
backups should not be committed.

## License

The original Bosto application, tools and packaging are under [MIT](LICENSE),
except the optional `extras/pen-hid-bpf/` correction (GPL-2.0-only).
Vendored EVDI keeps its own licenses: GPL-2.0 for the kernel module,
LGPL-2.1-or-later for the library, and MIT for other upstream portions.
See [THIRD_PARTY.md](THIRD_PARTY.md) and [UPSTREAM.md](UPSTREAM.md).
Proprietary Windows/macOS driver binaries are not included.
