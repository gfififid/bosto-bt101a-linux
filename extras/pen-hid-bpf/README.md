# BT-101A pen buttons (optional HID-BPF correction)

The inspected 0ed1:7821 firmware declares the second barrel button's bit 5
as constant padding. Linux consequently exposes BTN_STYLUS but not BTN_STYLUS2.
The same descriptor labels report-02 pressure as X and overwrites the X range.
This correction exposes both buttons in physical order: the button closer to
the nib (firmware bit 5) is primary, `BTN_STYLUS`, and the farther button
(firmware bit 1) is secondary, `BTN_STYLUS2`. It also repairs pressure.
The separate eraser/invert bits are preserved. All other reports, including the
alternative report-0A Pen collection and keyboard collection, stay unchanged.
Both the loader probe and kernel fixup compare the complete original descriptor
byte for byte, so an unknown firmware revision is left untouched.

Requires a kernel with HID-BPF struct_ops support, the distribution's
`udev-hid-bpf` loader, clang with the BPF target, and kernel development headers.
The Makefile uses `vmlinux.h` and libbpf headers supplied by Fedora kernel-devel;
on other distributions override `KERNEL_TREE` and `BPF_INCLUDES` as needed.

From this directory:

```bash
make
make test
sudo ./install.sh
```

Installation copies the BPF object, an automatic-loading udev rule, and a new
calibration hwdb override. It preserves the older coordinate fix and display
service. The attached pen is reopened when its descriptor changes; the USB
display does not need to restart. Reconnect the tablet if the desktop still
shows its previous capabilities.

In KDE configure **Pen Tablet Pen Tablet Stylus**, the active report-01 device.
The separate **Pen** entry is a firmware-advertised alternative report format.
KDE side-button assignments must be saved with Apply. With no custom assignment,
KDE may translate the first barrel event to middle click.
KDE's **Pen button 1** controls the button closer to the nib; **Pen button 2**
controls the farther button.

Keyboard-sequence assignments can fail with a non-English keyboard layout
([KDE bug 507462](https://bugs.kde.org/show_bug.cgi?id=507462)). Try the English
layout if KWin logs a failure to convert QKeySequence to keycode.

To uninstall:

```bash
sudo ./uninstall.sh
```

Then reconnect the tablet to release the active kernel attachment. Only unchanged
files recorded by this installer are removed. `--destdir PATH` can stage install
and uninstall operations without root or host changes. This directory uses
GPL-2.0-only; see [LICENSE](LICENSE).
