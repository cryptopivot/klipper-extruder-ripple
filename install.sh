#!/bin/bash
# Puts extruder_ripple into Klipper. Usage: ./install.sh [klipper folder]
# It only makes one link. Your printer.cfg is not touched.
set -e
KLIPPER="${1:-$HOME/klipper}"
HERE="$(cd "$(dirname "$0")" && pwd)"

if [ ! -d "$KLIPPER/klippy/extras" ]; then
    echo "No Klipper in $KLIPPER. Try: ./install.sh /path/to/klipper"
    exit 1
fi
if [ ! -f "$KLIPPER/klippy/extras/motion_queuing.py" ]; then
    echo "This Klipper is too old. It needs v0.13.0-196 (August 11, 2025) or newer."
    exit 1
fi
if ! command -v gcc > /dev/null; then
    echo "gcc is missing. Install it first: sudo apt install gcc"
    exit 1
fi

ln -sf "$HERE/extruder_ripple.py" "$KLIPPER/klippy/extras/extruder_ripple.py"
echo "Linked. Now:"
echo "  1. add [extruder_ripple] to printer.cfg (see README.md)"
echo "  2. sudo systemctl restart klipper"
echo "To remove it: take the section out of printer.cfg, delete the link"
echo "  $KLIPPER/klippy/extras/extruder_ripple.py"
echo "and restart Klipper."
