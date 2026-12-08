#!/usr/bin/env bash
set -euo pipefail
before="$1"
after="$2"
logs="$3"
harness="$4"
mkdir -p "$logs"
export XDG_RUNTIME_DIR="$(mktemp -d)"
chmod 700 "$XDG_RUNTIME_DIR"
export XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=GNOME
# All settings and the test-only Shell extension live in this job's private
# runtime directory, not in the user's ordinary GNOME profile.
export XDG_CONFIG_HOME="$XDG_RUNTIME_DIR/config"
export XDG_DATA_HOME="$XDG_RUNTIME_DIR/data"
export XDG_CACHE_HOME="$XDG_RUNTIME_DIR/cache"
export MUTTER_TEST_FOCUS_DIR="$XDG_RUNTIME_DIR/focus"
mkdir -p "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME" "$MUTTER_TEST_FOCUS_DIR"
dbus-update-activation-environment XDG_RUNTIME_DIR XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_SESSION_TYPE XDG_CURRENT_DESKTOP
extension="$XDG_DATA_HOME/gnome-shell/extensions/avalonia-22887-ci@localhost"
mkdir -p "$extension"
cp "$harness/focus-extension/metadata.json" "$harness/focus-extension/extension.js" "$extension/"
gsettings set org.gnome.shell welcome-dialog-last-shown-version "$(gnome-shell --version | awk '{print $NF}')"
gsettings set org.gnome.shell disable-user-extensions false
gsettings set org.gnome.shell enabled-extensions "['avalonia-22887-ci@localhost']"
gsettings set org.gnome.desktop.interface enable-animations false
gsettings get org.gnome.shell enabled-extensions | tee "$logs/enabled-extensions.log"
export LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe
export MOZ_ENABLE_WAYLAND=1 GDK_BACKEND=wayland
unset DISPLAY WAYLAND_DISPLAY SWAYSOCK
shell_pid=
pipewire_pid=
cleanup() {
    local code=$?
    trap - EXIT
    if [[ $code != 0 ]]; then
        for file in "$logs"/*.log; do
            if [[ -f "$file" ]]; then echo "=== $file ==="; tail -n 100 "$file"; fi
        done
    fi
    if [[ -n "$shell_pid" ]]; then kill "$shell_pid" 2>/dev/null || true; wait "$shell_pid" 2>/dev/null || true; fi
    if [[ -n "$pipewire_pid" ]]; then kill "$pipewire_pid" 2>/dev/null || true; wait "$pipewire_pid" 2>/dev/null || true; fi
    rm -rf "$XDG_RUNTIME_DIR"
    exit "$code"
}
trap cleanup EXIT
cat /etc/os-release > "$logs/os-release.log"
gnome-shell --version | tee "$logs/gnome-version.log"
mutter --version | tee "$logs/mutter-version.log"
firefox --version | tee "$logs/firefox-version.log"
dpkg-query -W firefox gnome-shell mutter pipewire python3-gi > "$logs/packages.log"
pipewire > "$logs/pipewire.log" 2>&1 &
pipewire_pid=$!
gnome-shell --mode=user --wayland --headless --no-x11 --virtual-monitor 1280x720 \
    --wayland-display wayland-22887 > "$logs/gnome-shell.log" 2>&1 &
shell_pid=$!
for _ in $(seq 1 150); do
    if [[ -S "$XDG_RUNTIME_DIR/wayland-22887" ]] &&
        timeout 2s gdbus introspect --session --dest org.gnome.Mutter.RemoteDesktop \
            --object-path /org/gnome/Mutter/RemoteDesktop > "$logs/remote-desktop-introspection.log" 2>&1; then
        break
    fi
    kill -0 "$shell_pid"
    sleep .2
done
test -S "$XDG_RUNTIME_DIR/wayland-22887"
grep -q 'CreateSession' "$logs/remote-desktop-introspection.log"
export WAYLAND_DISPLAY=wayland-22887
for _ in $(seq 1 150); do
    if [[ -f "$MUTTER_TEST_FOCUS_DIR/ready" ]]; then break; fi
    kill -0 "$shell_pid"
    sleep .2
done
test -f "$MUTTER_TEST_FOCUS_DIR/ready"
gnome-extensions info avalonia-22887-ci@localhost | tee "$logs/focus-extension.log"
timeout 10s wayland-info > "$logs/wayland-info.log"
python3 - "$logs/wayland-info.log" <<'PY'
import re
import sys
from pathlib import Path
info = Path(sys.argv[1]).read_text()
versions = {name: int(version) for name, version in re.findall(
    r"interface:\s*'([^']+)',\s*version:\s*(\d+)", info)}
for name, minimum in {"wl_shm": 1, "wl_compositor": 4, "xdg_wm_base": 3,
                      "wl_data_device_manager": 3, "wl_seat": 1}.items():
    actual = versions.get(name, 0)
    print(f"{name}: advertised={actual}, required={minimum}")
    assert actual >= minimum, (name, actual, minimum)
PY
firefox_harness="$(realpath "$harness/../firefox-22887")"
cp "$firefox_harness/clipboard.html" "$XDG_RUNTIME_DIR/clipboard.html"
export FIREFOX_WEBDRIVER="$(command -v geckodriver)"
export FIREFOX_TEST_PAGE="$XDG_RUNTIME_DIR/clipboard.html"
export FIREFOX_HARNESS="$firefox_harness"
export FIREFOX_BEFORE_PROBE="$before"
export FIREFOX_AFTER_PROBE="$after"
export FIREFOX_LOGS="$logs"
# System Python provides the distribution's Gio introspection bindings.
# Only the private CI D-Bus session is used; no remote desktop listener.
/usr/bin/python3 "$harness/compare.py"
