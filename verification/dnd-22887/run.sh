#!/usr/bin/env bash
set -euo pipefail
phase="$1"
harness="$2"
probe="$3"
logs="$4"
mkdir -p "$logs"
export XDG_RUNTIME_DIR="$(mktemp -d)"
chmod 700 "$XDG_RUNTIME_DIR"
export WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=1 WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1
export LIBGL_ALWAYS_SOFTWARE=1 XDG_SESSION_TYPE=wayland
unset DISPLAY WAYLAND_DISPLAY SWAYSOCK
sway_pid=
cleanup() {
    if [[ -n "$sway_pid" ]]; then kill "$sway_pid" 2>/dev/null || true; wait "$sway_pid" 2>/dev/null || true; fi
    rm -rf "$XDG_RUNTIME_DIR"
}
trap cleanup EXIT
trap 'code=$?; if [[ $code != 0 ]]; then echo "DnD probe failed (exit $code)"; for file in "$logs"/*.log; do if [[ -f "$file" ]]; then echo "=== $file ==="; tail -n 80 "$file"; fi; done; fi' ERR
printf 'xwayland disable\noutput * resolution 1024x768\nseat seat0 fallback true\ndefault_orientation horizontal\n' > "$XDG_RUNTIME_DIR/sway.conf"
sway -c "$XDG_RUNTIME_DIR/sway.conf" -d >"$logs/sway.log" 2>&1 &
sway_pid=$!
for _ in $(seq 1 100); do
    socket="$(find "$XDG_RUNTIME_DIR" -maxdepth 1 -type s -name 'wayland-*' | head -n1)"
    ipc="$(find "$XDG_RUNTIME_DIR" -maxdepth 1 -type s -name 'sway-ipc.*.sock' | head -n1)"
    if [[ -n "$socket" && -n "$ipc" ]]; then break; fi
    kill -0 "$sway_pid"
    sleep .1
done
test -S "$socket"
test -S "$ipc"
export WAYLAND_DISPLAY="$(basename "$socket")" SWAYSOCK="$ipc"
swaymsg -t get_version > "$logs/compositor-version.json"
swaymsg -t get_seats > "$logs/seats.json"
cat /etc/os-release > "$logs/os-release.log"
sway --version | tee "$logs/sway-version.log"
timeout 10s wayland-info > "$logs/wayland-info.log"
python3 - "$logs/wayland-info.log" <<'PY'
import re
import sys

with open(sys.argv[1], encoding="utf-8") as f:
    info = f.read()
versions = {name: int(version) for name, version in re.findall(
    r"interface:\s*'([^']+)',\s*version:\s*(\d+)", info)}
required = {"wl_shm": 1, "wl_compositor": 4, "xdg_wm_base": 3,
            "wl_data_device_manager": 3, "wl_seat": 1, "zwlr_virtual_pointer_manager_v1": 1, "zwp_virtual_keyboard_manager_v1": 1}
for name, minimum in required.items():
    actual = versions.get(name, 0)
    print(f"{name}: advertised={actual}, required={minimum}")
    if actual < minimum:
        sys.exit(f"Incompatible compositor: {name} requires version {minimum} or newer")
PY

export GDK_BACKEND=wayland
dpkg-query -W libgtk-3-dev sway libwayland-dev libxkbcommon-dev > "$logs/packages.log"
build="$logs/build"
mkdir -p "$build"
curl -fsSL --retry 3 https://raw.githubusercontent.com/atx/wtype/d71be3a7b3f93b534a2823fd68cabd7ac2a02359/protocol/virtual-keyboard-unstable-v1.xml -o "$build/virtual-keyboard.xml"
curl -fsSL --retry 3 https://raw.githubusercontent.com/swaywm/wlr-protocols/b010a03648b88d143236de193bddbfea0c08bc84/unstable/wlr-virtual-pointer-unstable-v1.xml -o "$build/virtual-pointer.xml"
test "$(git hash-object "$build/virtual-keyboard.xml")" = 5095c91b817b820edda92f0f5f8d8d0aebd0a22e
test "$(git hash-object "$build/virtual-pointer.xml")" = ea243e7c80e4e19f3a19bf35f0c4b1e8ddee8471
for protocol in virtual-keyboard virtual-pointer; do
    wayland-scanner client-header "$build/$protocol.xml" "$build/$protocol.h"
    wayland-scanner private-code "$build/$protocol.xml" "$build/$protocol.c"
done
cc -std=c11 -O2 -I"$build" "$harness/input.c" "$build/virtual-keyboard.c" "$build/virtual-pointer.c" \
    $(pkg-config --cflags --libs wayland-client xkbcommon) -o "$build/input"
cc -O2 "$harness/source.c" $(pkg-config --cflags --libs gtk+-3.0) -o "$build/source"
python3 "$harness/compare.py" "$phase" "$probe" "$logs"
