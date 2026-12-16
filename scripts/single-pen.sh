#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Optional libinput filter for BT-101A Touch units using the Stylus collection.
set -euo pipefail

src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
rule=99-bosto-bt101a-single-pen.rules
source_rule="$src/udev/$rule"
target="/etc/udev/rules.d/$rule"

fail() { printf '%s\n' "$*" >&2; exit 1; }
if (( $# > 1 )); then fail "Usage: $0 [--check|--undo]"; fi
case ${1:-} in
    --check)
        ;;
    --undo|"")
        (( EUID == 0 )) || fail "Run with sudo to change the libinput rule, or use --check to inspect."
        command -v udevadm >/dev/null || fail "udevadm is required to reload rules."
        [[ ! -L "$target" ]] || fail "Refusing a symlink: $target"
        if [[ -e "$target" ]]; then
            [[ -f "$target" ]] && cmp -s -- "$source_rule" "$target" ||
                fail "Preserving a different rule: $target"
        fi
        if [[ ${1:-} == --undo ]]; then
            if [[ -f "$target" ]]; then rm -- "$target"; fi
            udevadm control --reload-rules
            echo "Filter removed. Reconnect the tablet to expose both pen collections again."
            exit 0
        fi
        ;;
    *) fail "Usage: $0 [--check|--undo]" ;;
esac

[[ -x /usr/bin/sha256sum ]] || fail "The udev rule needs /usr/bin/sha256sum."
python3 -I -B - "$src" <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, str(Path(sys.argv[1]) / 'tools'))
from calibrate_pen import DESCRIPTOR_SHA256, FIXED_DESCRIPTOR_SHA256, find_device, text

try:
    stylus = find_device()
except (OSError, RuntimeError) as error:
    sys.exit(str(error))
if stylus['descriptor_sha256'] not in (DESCRIPTOR_SHA256, FIXED_DESCRIPTOR_SHA256):
    sys.exit('Expected the original or current BT-101A descriptor.')
primary = Path('/sys/class/input') / Path(stylus['node']).name / 'device'
hid = (primary / 'device').resolve(strict=True)
alias = 'input:b0003v0ED1p7821e0111-e0,1,3,4,k140,141,14A,14B,ra0,1,18,1A,1B,m4,lsfw'
alternate = [node for node in (hid / 'input').glob('input*/event*')
             if text(node / 'device/name') == 'Pen Tablet  Pen Tablet  Pen'
             and text(node / 'device/modalias') == alias]
if len(alternate) != 1 or text(hid.parent / 'bInterfaceNumber') != '00':
    sys.exit('Expected exactly one known report-0A Pen alongside the BT-101A Stylus.')
print('Keep Stylus:', stylus['node'], ' /  Filter Pen only:', alternate[0].name)
PY
if [[ ${1:-} == --check ]]; then
    if [[ -L "$target" ]] || { [[ -e "$target" ]] && ! cmp -s -- "$source_rule" "$target"; }; then
        fail "Found a different rule at $target. No changes made."
    elif [[ -f "$target" ]]; then
        echo "Rule installed. Reconnect after installation, then check KDE for one Stylus."
    else
        echo "Rule absent. Confirm that only Stylus receives strokes before enabling it."
    fi
    exit 0
fi
if [[ ! -e "$target" ]]; then
    [[ -d /etc/udev/rules.d ]] || install -d -m 755 -- /etc/udev/rules.d
    install -m 644 -- "$source_rule" "$target"
fi
udevadm control --reload-rules
echo "Filter installed. Reconnect the tablet. Undo with sudo $src/scripts/single-pen.sh --undo."
