# Optional BT-101A touch guard for KDE Wayland

This desktop-user helper disables the BT-101A's touchscreen and its legacy
mouse emulation while its pen is in proximity. It restores interfaces that
were enabled before suppression 400 ms after the pen leaves. Interfaces that
were already disabled are left alone. Pen coordinates, pressure, tilt, and
buttons keep their native input path.

The two USB components are paired by their shared internal USB hub. Known
USB IDs, interface numbers, KWin capabilities and sysfs identity are checked
before a change. Ambiguous identical connected tablets are left untouched.

Dependencies: Python 3, `dbus-python`, `evdev`, KDE Plasma Wayland, systemd
user session. Use the same Python interpreter as the unit (`/usr/bin/python3`).

From this directory, as the logged-in KDE user and **without sudo**:

```sh
/usr/bin/python3 touch_guard.py --status
bash install-touch-guard.sh
```

The installer enables `bosto-touch-guard.service` for graphical sessions and
starts it immediately. It installs only user-owned files under `~/.local/lib`
and `~/.config/systemd/user`.

```sh
systemctl --user status bosto-touch-guard.service
journalctl --user -u bosto-touch-guard.service -n 20 --no-pager
```

To turn it off and restore temporarily suppressed interfaces:

```sh
systemctl --user disable --now bosto-touch-guard.service
```

A private journal in `$XDG_STATE_HOME/bosto-display/touch-guard.json` (default
`~/.local/state/bosto-display/touch-guard.json`) records only interfaces this
helper temporarily disabled. Normal stop and `ExecStopPost` restore them. The
service restarts after failure and recovers journaled changes before resuming.
If KDE or the tablet is unavailable during cleanup, recovery waits for the
next start/reconnect. The physical hardware touch toggle remains independent;
software cannot force a firmware-disabled sensor to report touches.

Tests (no tablet, input grabbing, or settings changes):

```sh
python3 -m unittest -v test_touch_guard.py
```
