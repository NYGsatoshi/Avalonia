import base64
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import time

from gi.repository import Gio, GLib

from mime_types import decode_mime_types

# Reuse the successfully tested Firefox WebDriver client, not the Sway input
# or clipboard acquisition paths.
import importlib.util
spec = importlib.util.spec_from_file_location(
    "firefox_sway_helpers", Path(os.environ["FIREFOX_HARNESS"]) / "compare.py")
helpers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helpers)
Driver, copy_event, wait_copy = helpers.Driver, helpers.copy_event, helpers.wait_copy

logs = Path(os.environ["FIREFOX_LOGS"])
original = "日本時間"
plain = "text/plain"
utf8 = "text/plain;charset=utf-8"
known = (plain, utf8)
bus = "org.gnome.Mutter.RemoteDesktop"
root = "/org/gnome/Mutter/RemoteDesktop"
session_interface = bus + ".Session"
here = Path(__file__).resolve().parent
focus_dir = Path(os.environ["MUTTER_TEST_FOCUS_DIR"])


def request_focus(phase):
    status = focus_dir / "status.json"
    status.unlink(missing_ok=True)
    temporary = focus_dir / "request.tmp"
    temporary.write_text(phase + "\n")
    temporary.replace(focus_dir / "request")


def wait_focus(phase, seconds=15):
    deadline = time.monotonic() + seconds
    state = None
    while time.monotonic() < deadline:
        try:
            state = json.loads((focus_dir / "status.json").read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            time.sleep(.1)
            continue
        if state.get("request") == phase and state.get("focused") and not state.get("overview") and state.get("normal"):
            (logs / (phase + "-compositor-focus.json")).write_text(json.dumps(state, ensure_ascii=False, indent=2))
            print("MUTTER_FOCUS_PASS:", phase, json.dumps(state, ensure_ascii=False), flush=True)
            return state
        time.sleep(.1)
    raise RuntimeError(f"Mutter did not give normal keyboard focus to {phase}: {state}")


def wait_firefox_keyboard_enter():
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        trace = (logs / "firefox.log").read_text(errors="replace")
        events = [line for line in trace.splitlines()
                  if re.search(r"wl_keyboard[#@]\d+\.(?:enter|leave)\(", line)]
        (logs / "firefox-keyboard-focus.log").write_text("\n".join(events) + "\n")
        if events and ".enter(" in events[-1]:
            print("FIREFOX_WAYLAND_FOCUS:", events[-1], flush=True)
            return
        time.sleep(.1)
    raise RuntimeError("Firefox did not receive wl_keyboard.enter")


class MutterSession:
    def __init__(self):
        self.connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.path = self.connection.call_sync(
            bus, root, bus, "CreateSession", None, GLib.VariantType.new("(o)"),
            Gio.DBusCallFlags.NONE, 10000, None).unpack()[0]
        self.owners = []
        self.subscription = self.connection.signal_subscribe(
            bus, session_interface, "SelectionOwnerChanged", self.path, None,
            Gio.DBusSignalFlags.NONE, self.owner_changed)
        self.call("Start")
        # Read-only observation: omit mime-types so the test never becomes
        # clipboard owner and never sets or writes the selection.
        self.call("EnableClipboard", GLib.Variant("(a{sv})", ({},)))

    def call(self, method, parameters=None):
        return self.connection.call_sync(bus, self.path, session_interface, method,
            parameters, None, Gio.DBusCallFlags.NONE, 10000, None)

    def owner_changed(self, connection, sender, path, interface, signal, parameters):
        options = parameters.unpack()[0]
        self.owners.append(options)
        print("MUTTER_SELECTION_OWNER:", json.dumps(options, ensure_ascii=False), flush=True)

    def drain(self):
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)

    def wait_owner(self):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            self.drain()
            if self.owners and self.owners[-1].get("mime-types"):
                options = self.owners[-1]
                assert not options.get("session-is-owner", False), options
                decoded = decode_mime_types(options["mime-types"])
                if decoded:
                    return decoded
            time.sleep(.05)
        raise RuntimeError("No external selection owner with MIME offers")

    def key(self, keycode, pressed):
        self.call("NotifyKeyboardKeycode", GLib.Variant("(ub)", (keycode, pressed)))
        time.sleep(.15)

    def copy(self):
        # Linux input keycodes for Ctrl+C, on the isolated test seat.
        self.key(29, True)
        try:
            self.key(46, True)
            self.key(46, False)
        finally:
            self.key(29, False)

    def read(self, mime):
        response, fds = self.connection.call_with_unix_fd_list_sync(
            bus, self.path, session_interface, "SelectionRead",
            GLib.Variant("(s)", (mime,)), GLib.VariantType.new("(h)"),
            Gio.DBusCallFlags.NONE, 10000, None, None)
        fd = fds.get(response.unpack()[0])
        chunks = []
        size = 0
        deadline = time.monotonic() + 10
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
                    raise TimeoutError(f"SelectionRead timed out for {mime}")
                chunk = os.read(fd, 65536)
                if not chunk:
                    return b"".join(chunks)
                chunks.append(chunk)
                size += len(chunk)
                assert size <= 1024 * 1024, "Unexpectedly large test clipboard"
        finally:
            os.close(fd)

    def close(self):
        try:
            self.call("DisableClipboard")
        finally:
            try:
                self.call("Stop")
            finally:
                self.connection.signal_unsubscribe(self.subscription)


def source_trace():
    body = (logs / "firefox.log").read_text(errors="replace")
    sources = [line for line in body.splitlines()
               if re.search(r"wl_data_(?:source|device)[#@]\d+\.(?:offer|set_selection|send|cancelled)\(", line)]
    (logs / "firefox-source-events.log").write_text("\n".join(sources) + "\n")
    return sources


def run_probe(phase, path, payloads):
    output = logs / (phase + ".probe.log")
    expected = "--observe" if phase == "before" else original
    request_focus(phase)
    gate = focus_dir / (phase + ".go")
    gate.unlink(missing_ok=True)
    with output.open("wb") as log:
        process = subprocess.Popen(["dotnet", path, expected],
            env=dict(os.environ, WAYLAND_DEBUG="client", MUTTER_PROBE_GATE=str(gate)),
            stdout=log, stderr=subprocess.STDOUT)
        try:
            wait_focus(phase)
            gate.write_text("focused\n")
            returncode = process.wait(timeout=45)
        except BaseException:
            if process.poll() is None:
                process.kill()
                process.wait()
            print("\n".join(output.read_text(errors="replace").splitlines()[-100:]), flush=True)
            raise
    body = output.read_text(errors="replace")
    lines = body.splitlines()
    print("\n".join(line for line in lines if line.startswith(
        ("Clipboard:", "TextBox:", "PROBE_PASS"))), flush=True)
    if returncode:
        print("\n".join(lines[-100:]), flush=True)
    assert returncode == 0 and "PROBE_PASS" in lines, phase
    assert any(re.search(r"wl_keyboard[#@]\d+\.enter\(", line) for line in lines), (phase, "No Wayland keyboard focus")
    clipboard = base64.b64decode(re.search(r"^CLIPBOARD_BASE64 (.*)$", body, re.M).group(1), validate=True)
    textbox = base64.b64decode(re.search(r"^TEXTBOX_BASE64 (.*)$", body, re.M).group(1), validate=True)

    # Inspect the actual client-side offers, not the order reported by a
    # different clipboard consumer or by the source.
    received = []
    offers = {}
    selected = None
    for line in lines:
        new_offer = re.search(r"\.data_offer\(new id wl_data_offer[#@](\d+)", line)
        if new_offer:
            offers[new_offer.group(1)] = []
        offer = re.search(r'wl_data_offer[#@](\d+)\.offer\("([^"]+)"', line)
        if offer:
            offers.setdefault(offer.group(1), []).append(offer.group(2))
        selection = re.search(r"\.selection\(wl_data_offer[#@](\d+)", line)
        if selection:
            selected = selection.group(1)
        receive = re.search(r'wl_data_offer[#@](\d+)\.receive\("([^"]+)"', line)
        if receive and receive.group(2) in known:
            oid, mime = receive.groups()
            assert selected == oid, (phase, selected, oid)
            received.append((mime, list(offers.get(oid, []))))

    assert len(received) == 2, (phase, received)
    assert received[0] == received[1], (phase, received)
    mime, actual_offers = received[0]
    recognized = [m for m in actual_offers if m in known]
    assert recognized, (phase, actual_offers)
    preferred = recognized[0] if phase == "before" else (utf8 if utf8 in recognized else plain)
    assert mime == preferred, (phase, actual_offers, mime, preferred)
    assert mime in payloads, (phase, mime, payloads.keys())
    # Independent read through Mutter, not the Avalonia code under test.
    assert clipboard == textbox == payloads[mime], (phase, clipboard, textbox, payloads[mime])
    if phase == "after":
        assert clipboard == original.encode("utf-8"), clipboard
    record = {"offers": actual_offers, "selected_mime": mime,
              "value": clipboard.decode("utf-8")}
    print("MUTTER_PROBE_PASS:", phase, json.dumps(record, ensure_ascii=False), flush=True)
    return record


def verify(driver, remote):
    # Prime the virtual keyboard while only the isolated shell is running.
    remote.key(42, True)
    remote.key(42, False)
    request_focus("firefox")
    driver.open()
    wait_focus("firefox")
    wait_firefox_keyboard_enter()
    driver.click_payload()
    assert driver.script("return window.selectPayload();") == original
    state = driver.state("selected")
    assert state["focused"] and state["selection"] == original, state
    wait_focus("firefox")
    remote.copy()
    state = wait_copy(driver, "after-mutter-keyboard-copy")
    copy_method = "mutter-native-keyboard"
    if not copy_event(state):
        assert driver.script("return window.selectPayload();") == original
        driver.keyboard_copy()
        state = wait_copy(driver, "after-webdriver-copy")
        copy_method = "webdriver-keyboard"
    assert copy_event(state), "No trusted Firefox copy event"
    types = remote.wait_owner()
    print("MUTTER_OFFERS:", types, flush=True)
    sources = source_trace()
    selection_events = [line for line in sources if ".set_selection(" in line and "wl_data_source" in line]
    assert selection_events, sources
    serials = [int(match.group(1)) for line in selection_events
               for match in re.finditer(r"\.set_selection\(wl_data_source[#@]\d+,\s*(\d+)\)", line)]
    assert serials and all(serial > 0 for serial in serials), ("Invalid input serial", selection_events)
    assert any('.offer("' + mime + '")' in line for mime in known for line in sources), sources

    payloads = {}
    for i, mime in enumerate(dict.fromkeys(types)):
        if mime not in (plain, utf8, "UTF8_STRING", "STRING", "TEXT", "COMPOUND_TEXT"):
            continue
        data = remote.read(mime)
        payloads[mime] = data
        (logs / f"mutter-offer-{i}.bin").write_bytes(data)
        print("MUTTER_PAYLOAD:", mime, repr(data), flush=True)
    assert utf8 in payloads and payloads[utf8] == original.encode("utf-8"), payloads
    (logs / "mutter-offers.json").write_text(json.dumps(types, ensure_ascii=False, indent=2))
    print("MUTTER_CAPTURE_PASS", flush=True)
    subprocess.run(["bash", str(here / "build-probes.sh")], check=True, timeout=1200)

    records = {}
    for phase, envvar in (("before", "FIREFOX_BEFORE_PROBE"), ("after", "FIREFOX_AFTER_PROBE")):
        assert remote.wait_owner() == types, "Selection changed between controls"
        for mime, data in payloads.items():
            assert remote.read(mime) == data, (phase, mime, "Selection data changed")
        records[phase] = run_probe(phase, os.environ[envvar], payloads)

    # Validate that Firefox was the data provider for the comparisons.
    all_sources = source_trace()
    ids = {m.group(1) for line in all_sources if ".set_selection(" in line
           for m in re.finditer(r"wl_data_source[#@](\d+)", line)}
    assert len(ids) == 1, ids
    source_id = next(iter(ids))
    assert not any(re.search(rf"wl_data_source[#@]{source_id}\.cancelled\(", line)
                   for line in all_sources), "Firefox lost ownership during comparison"
    for record in records.values():
        pattern = rf'wl_data_source[#@]{source_id}\.send\("{re.escape(record["selected_mime"])}"'
        assert any(re.search(pattern, line) for line in all_sources), record

    # Preserve the order and duplicates in the actual Wayland offers. Both
    # revisions must receive the same input from the same selection owner.
    assert records["before"]["offers"] == records["after"]["offers"], records
    assert remote.wait_owner() == types, "Selection changed during probes"
    before = records["before"]["value"]
    result = {
        "compositor": "GNOME Shell / Mutter", "copy_method": copy_method,
        "source_id": source_id, "mutter_offers": types,
        "before": records["before"], "after": records["after"],
        "before_reproduced": before != original,
        "before_matches_reported_escape": before == "".join("\\%02X" % b for b in original.encode()),
        "before_matches_unicode_escape": before == "".join("\\u%04x" % ord(c) for c in original),
        "after_correct": records["after"]["value"] == original,
    }
    (logs / "mutter-comparison.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print("MUTTER_COMPARISON:", json.dumps(result, ensure_ascii=False), flush=True)


def main():
    remote = MutterSession()
    driver = Driver()
    try:
        verify(driver, remote)
    except Exception:
        if driver.session:
            try:
                driver.state("failure-dom")
                driver.screenshot("failure-webpage")
            except Exception as error:
                print("Could not capture Firefox state:", error, flush=True)
        raise
    finally:
        source_trace()
        (logs / "owner-events.json").write_text(json.dumps(remote.owners, ensure_ascii=False, indent=2))
        try:
            driver.close()
        finally:
            remote.close()


if __name__ == "__main__":
    main()
