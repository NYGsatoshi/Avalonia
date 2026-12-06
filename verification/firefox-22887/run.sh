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
browser_pid=
input_pid=
sway_pid=
cleanup() {
    if [[ -n "$input_pid" ]]; then kill "$input_pid" 2>/dev/null || true; wait "$input_pid" 2>/dev/null || true; fi
    if [[ -n "$browser_pid" ]]; then kill "$browser_pid" 2>/dev/null || true; wait "$browser_pid" 2>/dev/null || true; fi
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
profile="$XDG_RUNTIME_DIR/firefox-profile"
mkdir -p "$profile"
cat > "$profile/user.js" <<'EOF'
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("browser.startup.page", 0);
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("datareporting.healthreport.uploadEnabled", false);
user_pref("toolkit.telemetry.reportingpolicy.firstRun", false);
EOF
cp "$harness/clipboard.html" "$XDG_RUNTIME_DIR/clipboard.html"
WAYLAND_DEBUG=client /usr/bin/firefox --no-remote --new-instance --profile "$profile" "file://$XDG_RUNTIME_DIR/clipboard.html" >"$logs/firefox.log" 2>&1 &
browser_pid=$!

python3 - "$before" "$after" "$logs" <<'PY'
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

before, after = sys.argv[1:3]
logs = Path(sys.argv[3])
original = "日本時間"
plain, utf8 = "text/plain", "text/plain;charset=utf-8"
known = (plain, utf8)

def run(*args, timeout=10):
    return subprocess.check_output(args, timeout=timeout)

def tree():
    return json.loads(run("swaymsg", "-t", "get_tree"))

def find_node(node, title):
    if node.get("name") and title in node["name"] and node.get("app_id"):
        return node
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        found = find_node(child, title)
        if found:
            return found
    return None

def wait_window(title, seconds=45):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        node = find_node(tree(), title)
        if node:
            return node
        time.sleep(.25)
    (logs / "sway-tree.json").write_text(json.dumps(tree(), ensure_ascii=False, indent=2))
    raise RuntimeError("Window not found: " + title)

node = wait_window("Clipboard 22887 READY")
assert node.get("shell") in (None, "xdg_shell"), node
assert "firefox" in node["app_id"].lower(), node
(logs / "browser-window.json").write_text(json.dumps(node, ensure_ascii=False, indent=2))
def sway_command(command):
    result = json.loads(run("swaymsg", "-t", "command", command))
    assert result and all(item.get("success") for item in result), result

def input_command(command, ack):
    fifo = Path(os.environ["XDG_RUNTIME_DIR"]) / "input.fifo"
    with fifo.open("w") as stream:
        stream.write(command + "\n")
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if ack in (logs / "input.log").read_text().splitlines():
            return
        time.sleep(.05)
    raise RuntimeError("Persistent input helper did not acknowledge: " + command)

def focus_and_select():
    sway_command("[con_id=" + str(node["id"]) + "] focus")
    current = find_node(tree(), "Clipboard 22887")
    assert current and current.get("focused"), current
    rect = current["rect"]
    x = rect["x"] + rect["width"] // 2
    y = rect["y"] + rect["height"] // 2
    outputs = json.loads(run("swaymsg", "-t", "get_outputs"))
    active = [o for o in outputs if o.get("active")]
    assert len(active) == 1, active
    output_rect = active[0]["rect"]
    assert output_rect["x"] == output_rect["y"] == 0, output_rect
    input_command(f"click {x} {y} {output_rect['width']} {output_rect['height']}", "ACK click")
    return wait_window("Clipboard 22887 ARMED", 5)

try:
    armed = focus_and_select()
    print("FIREFOX_FOCUSED_SELECTION:", armed["name"], flush=True)
    (logs / "armed-window.json").write_text(json.dumps(armed, ensure_ascii=False, indent=2))
    input_command("copy", "ACK copy")
    copied = wait_window("Clipboard 22887 COPIED", 10)
    (logs / "copied-window.json").write_text(json.dumps(copied, ensure_ascii=False, indent=2))
    print("FIREFOX_NATIVE_COPY_EVENT:", copied["name"], flush=True)
except Exception:
    (logs / "copy-failure-tree.json").write_text(json.dumps(tree(), ensure_ascii=False, indent=2))
    subprocess.run(["grim", str(logs / "copy-failure.png")], timeout=10, check=False)
    browser_log = logs / "firefox.log"
    events = [line for line in browser_log.read_text(errors="replace").splitlines()
              if re.search(r"wl_keyboard[#@]|wl_pointer[#@]|wl_data_(?:device|source)[#@]", line)]
    (logs / "input-protocol-events.log").write_text("\n".join(events) + "\n")
    print("\n".join(events[-100:]), flush=True)
    raise

def offer_list():
    return run("wl-paste", "--list-types").decode("utf-8").splitlines()

deadline = time.monotonic() + 10
while True:
    try:
        types = offer_list()
        if types:
            break
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        pass
    if time.monotonic() >= deadline:
        raise RuntimeError("Firefox did not publish a clipboard offer")
    time.sleep(.2)

(logs / "firefox-offers.log").write_text("\n".join(types) + "\n")
print("FIREFOX_OFFERS:", types, flush=True)
# Independently verify Firefox published its own Wayland data source, not a
# clipboard value supplied by the test harness.
browser_trace = (logs / "firefox.log").read_text(errors="replace")
source_events = [line for line in browser_trace.splitlines()
                 if re.search(r"wl_data_source[#@]\d+\.offer\(|wl_data_device[#@]\d+\.set_selection\(", line)]
(logs / "firefox-source-events.log").write_text("\n".join(source_events) + "\n")
assert any(".set_selection(" in line and "wl_data_source" in line for line in source_events), source_events
assert any('.offer("' + mime + '")' in line for mime in known for line in source_events), source_events
print("\n".join(source_events), flush=True)
payloads = {}
for i, mime in enumerate(types):
    if mime.startswith("text/") or mime in ("UTF8_STRING", "STRING", "TEXT", "COMPOUND_TEXT"):
        data = run("wl-paste", "--no-newline", "--type", mime)
        (logs / f"offer-{i}.bin").write_bytes(data)
        payloads[mime] = data
        print("FIREFOX_PAYLOAD:", mime, repr(data), flush=True)

recognized = [mime for mime in types if mime in known]
assert recognized, "No MIME type recognized as text by the existing Avalonia mapper"
before_mime = recognized[0]
after_mime = utf8 if utf8 in recognized else plain
expected_before = payloads[before_mime].decode("utf-8")
# This is an independent assertion of correctness, not an expectation derived
# from the fixed implementation.
assert payloads[after_mime] == original.encode(), "Preferred Firefox payload is not the original UTF-8"

for phase, probe, mime, expected in (
    ("before", before, before_mime, expected_before),
    ("after", after, after_mime, original),
):
    assert offer_list() == types, "Clipboard offers changed between controls"
    for candidate in recognized:
        assert run("wl-paste", "--no-newline", "--type", candidate) == payloads[candidate], "Clipboard data changed"
    env = dict(os.environ, WAYLAND_DEBUG="client")
    log = logs / (phase + ".probe.log")
    with log.open("wb") as output:
        result = subprocess.run(["dotnet", probe, expected], env=env, stdout=output, stderr=subprocess.STDOUT, timeout=40)
    body = log.read_text(errors="replace")
    print("\n".join(line for line in body.splitlines() if line.startswith(("Clipboard:", "TextBox:", "PROBE_PASS"))), flush=True)
    if result.returncode:
        print("\n".join(body.splitlines()[-100:]), flush=True)
    assert result.returncode == 0 and "PROBE_PASS" in body.splitlines(), f"{phase}: probe failed"
    receives = [m for m in re.findall(r'\.receive\("([^"]+)"', body) if m in known]
    assert receives == [mime, mime], (phase, receives, mime)
    print(f"FIREFOX_CASE_PASS: {phase} mime={mime} result={expected!r}", flush=True)

result = {
    "offers": types,
    "before_mime": before_mime,
    "after_mime": after_mime,
    "before_reproduced": expected_before != original,
    "before_matches_reported_escape": expected_before == "".join("\\%02X" % b for b in original.encode()),
    "after_correct": True,
}
(logs / "comparison.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
print("FIREFOX_COMPARISON:", json.dumps(result, ensure_ascii=False), flush=True)
PY
