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
source_pid=
sway_pid=
cleanup() {
    if [[ -n "$source_pid" ]]; then kill "$source_pid" 2>/dev/null || true; wait "$source_pid" 2>/dev/null || true; fi
    if [[ -n "$sway_pid" ]]; then kill "$sway_pid" 2>/dev/null || true; wait "$sway_pid" 2>/dev/null || true; fi
    rm -rf "$XDG_RUNTIME_DIR"
}
trap cleanup EXIT
trap 'code=$?; if [[ $code != 0 ]]; then echo "Native probe failed (exit $code)"; for file in "$logs"/*.log; do if [[ -f "$file" ]]; then echo "=== $file ==="; tail -n 80 "$file"; fi; done; fi' ERR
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

wayland-scanner client-header "$harness/wlr-data-control.xml" "$logs/data-control.h"
wayland-scanner private-code "$harness/wlr-data-control.xml" "$logs/data-control.c"
cc -O2 -I"$logs" "$harness/source.c" "$logs/data-control.c" $(pkg-config --cflags --libs wayland-client) -o "$logs/source"

original='日本時間'
escaped='\E6\97\A5\E6\9C\AC\E6\99\82\E9\96\93'
run_case() {
    local name="$1" order="$2" p="$3" u="$4" expected="$5" mime="$6"
    "$logs/source" "$order" "$p" "$u" > "$logs/$name.source.log" 2>&1 &
    source_pid=$!
    for _ in $(seq 1 100); do
        if grep -qx READY "$logs/$name.source.log"; then break; fi
        kill -0 "$source_pid"
        sleep .1
    done
    grep -qx READY "$logs/$name.source.log"
    timeout 10s wl-paste --list-types > "$logs/$name.offers.log"
    case "$order" in
        plain-first) printf 'text/plain\ntext/plain;charset=utf-8\n' ;;
        utf8-first) printf 'text/plain;charset=utf-8\ntext/plain\n' ;;
        plain-only) printf 'text/plain\n' ;;
        utf8-only) printf 'text/plain;charset=utf-8\n' ;;
    esac > "$logs/$name.expected-offers.log"
    diff -u "$logs/$name.expected-offers.log" "$logs/$name.offers.log"
    WAYLAND_DEBUG=client timeout 35s dotnet "$probe" "$expected" > "$logs/$name.probe.log" 2>&1 || { tail -n 100 "$logs/$name.probe.log"; return 1; }
    grep -qx PROBE_PASS "$logs/$name.probe.log"
    test "$(grep -c '^SENT ' "$logs/$name.source.log")" -eq 2
    test "$(grep -Fxc "SENT $mime" "$logs/$name.source.log")" -eq 2
    grep -E '^(Clipboard:|TextBox:|PROBE_PASS)' "$logs/$name.probe.log"
    echo "CASE PASS: $phase $name ($mime)"
    kill "$source_pid" 2>/dev/null || true
    wait "$source_pid" 2>/dev/null || true
    source_pid=
}
if [[ "$phase" == before ]]; then
    run_case plain-first plain-first "$escaped" "$original" "$escaped" text/plain
else
    run_case plain-first plain-first "$escaped" "$original" "$original" 'text/plain;charset=utf-8'
fi
run_case utf8-first utf8-first "$escaped" "$original" "$original" 'text/plain;charset=utf-8'
run_case plain-only plain-only "$original" "$original" "$original" text/plain
run_case utf8-only utf8-only "$escaped" "$original" "$original" 'text/plain;charset=utf-8'
run_case literal utf8-only "$original" "$escaped" "$escaped" 'text/plain;charset=utf-8'
