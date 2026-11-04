#!/usr/bin/env bash
set -euo pipefail
if [[ ${EUID} == 0 ]]; then
    echo 'Run this as your KDE desktop user, without sudo.' >&2
    exit 1
fi
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
/usr/bin/python3 -c 'import dbus, evdev' || {
    echo 'Install dbus-python and python3-evdev first.' >&2
    exit 1
}
if systemctl --user is-active --quiet bosto-touch-guard.service; then
    systemctl --user stop bosto-touch-guard.service
fi
install -d -m 700 -- "${HOME}/.local/lib/bosto-display"
install -m 644 -- "${source_dir}/touch_guard.py" "${HOME}/.local/lib/bosto-display/touch_guard.py"
install -d -- "${HOME}/.config/systemd/user"
install -m 644 -- "${source_dir}/bosto-touch-guard.service" "${HOME}/.config/systemd/user/bosto-touch-guard.service"
systemctl --user daemon-reload
systemctl --user enable --now bosto-touch-guard.service
echo 'Touch guard installed. Stop it with: systemctl --user disable --now bosto-touch-guard.service'
