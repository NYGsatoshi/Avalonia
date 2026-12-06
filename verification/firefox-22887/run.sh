#!/usr/bin/env bash
set -euo pipefail
before="$1"
after="$2"
logs="$3"
harness="$4"
mkdir -p "$logs"
export XDG_RUNTIME_DIR="$(mktemp -d)"
chmod 700 "$XDG_RUNTIME_DIR"
export WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=1 WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1
export LIBGL_ALWAYS_SOFTWARE=1 XDG_SESSION_TYPE=wayland
unset DISPLAY WAYLAND_DISPLAY SWAYSOCK
input_pid=
sway_pid=
cleanup() {
    if [[ -n "$input_pid" ]]; then kill "$input_pid" 2>/dev/null || true; wait "$input_pid" 2>/dev/null || true; fi
    if [[ -n "$sway_pid" ]]; then kill "$sway_pid" 2>/dev/null || true; wait "$sway_pid" 2>/dev/null || true; fi
    rm -rf "$XDG_RUNTIME_DIR"
}
trap cleanup EXIT
trap 'code=$?; if [[ $code != 0 ]]; then echo "Firefox probe failed (exit $code)"; for file in "$logs"/*.log; do if [[ -f "$file" ]]; then echo "=== $file ==="; tail -n 80 "$file"; fi; done; fi' ERR
printf 'xwayland disable\noutput * resolution 1024x768\nseat seat0 fallback true\n' > "$XDG_RUNTIME_DIR/sway.conf"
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
            "wl_data_device_manager": 3, "wl_seat": 1, "zwlr_data_control_manager_v1": 1}
for name, minimum in required.items():
    actual = versions.get(name, 0)
    print(f"{name}: advertised={actual}, required={minimum}")
    if actual < minimum:
        sys.exit(f"Incompatible compositor: {name} requires version {minimum} or newer")
PY

# No X11 fallback is available in this session.
export MOZ_ENABLE_WAYLAND=1 GDK_BACKEND=wayland
firefox --version | tee "$logs/firefox-version.log"
dpkg-query -W firefox libgtk-3-0t64 sway wl-clipboard grim libwayland-dev libxkbcommon-dev > "$logs/packages.log" || dpkg-query -W firefox sway wl-clipboard grim libwayland-dev libxkbcommon-dev > "$logs/packages.log"

# Obtain fixed upstream protocol definitions, verifying their Git blob hashes.
mkdir -p "$logs/input-build"
build="$logs/input-build"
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
mkfifo "$XDG_RUNTIME_DIR/input.fifo"
exec 9<>"$XDG_RUNTIME_DIR/input.fifo"
WAYLAND_DEBUG=client "$build/input" <&9 >"$logs/input.log" 2>"$logs/input-wayland.log" &
input_pid=$!
for _ in $(seq 1 100); do
    if grep -qx 'READY seat0' "$logs/input.log"; then break; fi
    kill -0 "$input_pid"
    sleep .1
done
grep -qx 'READY seat0' "$logs/input.log"
swaymsg -t get_seats > "$logs/seats-with-input.json"
swaymsg -t get_inputs > "$logs/persistent-inputs.json"
cp "$harness/clipboard.html" "$XDG_RUNTIME_DIR/clipboard.html"
export FIREFOX_WEBDRIVER="$(command -v geckodriver)"
export FIREFOX_TEST_PAGE="$XDG_RUNTIME_DIR/clipboard.html"
export FIREFOX_HARNESS="$harness"
export FIREFOX_BEFORE_PROBE="$before"
export FIREFOX_AFTER_PROBE="$after"
export FIREFOX_LOGS="$logs"
python3 "$harness/compare.py"
