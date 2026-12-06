import base64
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time
import urllib.error
import urllib.request

before = os.environ["FIREFOX_BEFORE_PROBE"]
after = os.environ["FIREFOX_AFTER_PROBE"]
logs = Path(os.environ["FIREFOX_LOGS"])
harness = Path(os.environ["FIREFOX_HARNESS"])
original = "日本時間"
plain, utf8 = "text/plain", "text/plain;charset=utf-8"
known = (plain, utf8)

def run(*args, timeout=10):
    return subprocess.check_output(args, timeout=timeout)

def tree():
    return json.loads(run("swaymsg", "-t", "get_tree"))

def find_node(node, title):
    if title in (node.get("name") or "") and node.get("app_id"):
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
    raise RuntimeError("Window not found: " + title)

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

class Driver:
    def __init__(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.session = None
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.log = (logs / "firefox.log").open("wb")
        self.process = subprocess.Popen(
            [os.environ["FIREFOX_WEBDRIVER"], "--host", "127.0.0.1", "--port", str(port), "--log", "info"],
            stdout=self.log, stderr=subprocess.STDOUT,
            env=dict(os.environ, WAYLAND_DEBUG="client"),
        )

    def request(self, method, path, body=None, timeout=60):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with self.http.open(request, timeout=timeout) as response:
                return json.load(response)["value"]
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"WebDriver {method} {path}: {error.read().decode(errors='replace')}") from error

    def command(self, method, path, body=None):
        return self.request(method, f"/session/{self.session}{path}", body)

    def script(self, script, *args):
        return self.command("POST", "/execute/sync", {"script": script, "args": args})

    def open(self):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("geckodriver exited before listening")
            try:
                if self.request("GET", "/status", timeout=2)["ready"]:
                    break
            except (urllib.error.URLError, TimeoutError):
                pass
            time.sleep(.1)
        else:
            raise RuntimeError("geckodriver did not become ready")
        result = self.request("POST", "/session", {
            "capabilities": {"alwaysMatch": {"browserName": "firefox",
                "moz:firefoxOptions": {"binary": "/usr/bin/firefox", "prefs": {
                    "browser.aboutwelcome.enabled": False,
                    "browser.shell.checkDefaultBrowser": False,
                    "browser.startup.homepage_override.mstone": "ignore",
                    "browser.startup.page": 0,
                    "browser.sessionstore.resume_from_crash": False,
                    "datareporting.healthreport.uploadEnabled": False,
                    "toolkit.telemetry.reportingpolicy.firstRun": False,
                }}
            }}
        }, timeout=90)
        self.session = result["sessionId"]
        caps = result["capabilities"]
        assert caps.get("browserName") == "firefox", caps
        (logs / "webdriver-capabilities.json").write_text(json.dumps(caps, indent=2))
        self.command("POST", "/url", {"url": Path(os.environ["FIREFOX_TEST_PAGE"]).as_uri()})

    def state(self, label):
        value = self.script("return window.probeState();")
        (logs / (label + ".json")).write_text(json.dumps(value, ensure_ascii=False, indent=2))
        print("FIREFOX_DOM_STATE:", label, json.dumps(value, ensure_ascii=False), flush=True)
        return value

    def click_payload(self):
        element = self.command("POST", "/element", {"using": "css selector", "value": "#payload"})
        element_id = element["element-6066-11e4-a52e-4f735466cecf"]
        self.command("POST", f"/element/{element_id}/click", {})

    def screenshot(self, label):
        (logs / (label + ".png")).write_bytes(base64.b64decode(self.command("GET", "/screenshot")))

    def keyboard_copy(self):
        control = "\ue009"
        self.command("POST", "/actions", {"actions": [{
            "type": "key", "id": "copy-keyboard", "actions": [
                {"type": "keyDown", "value": control},
                {"type": "keyDown", "value": "c"},
                {"type": "keyUp", "value": "c"},
                {"type": "keyUp", "value": control},
            ]
        }]})
        self.command("DELETE", "/actions")

    def close(self):
        try:
            if self.session:
                self.command("DELETE", "")
        except Exception as error:
            print("WebDriver cleanup:", error, flush=True)
        finally:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.log.close()

def copy_event(state):
    return any(e["type"] == "copy" and e["trusted"] and e["selection"] == original
               for e in state["events"])

def wait_copy(driver, label):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = driver.script("return window.probeState();")
        if copy_event(state):
            return driver.state(label)
        time.sleep(.1)
    return driver.state(label)

def prepare_selection(driver):
    node = wait_window("Clipboard 22887")
    assert node.get("shell") in (None, "xdg_shell") and "firefox" in node["app_id"].lower(), node
    sway_command("[con_id=" + str(node["id"]) + "] focus")
    current = find_node(tree(), "Clipboard 22887")
    assert current and current.get("focused"), current
    (logs / "browser-window.json").write_text(json.dumps(current, indent=2))
    driver.state("before-click")
    driver.screenshot("before-click")
    rect = current["rect"]
    x = rect["x"] + rect["width"] // 2
    y = rect["y"] + rect["height"] // 2
    active = [o for o in json.loads(run("swaymsg", "-t", "get_outputs")) if o.get("active")]
    assert len(active) == 1, active
    output_rect = active[0]["rect"]
    assert output_rect["x"] == output_rect["y"] == 0, output_rect
    input_command(f"click {x} {y} {output_rect['width']} {output_rect['height']}", "ACK click")
    driver.state("after-native-click")
    # WebDriver controls focus and selection only; it never writes clipboard data.
    driver.click_payload()
    assert driver.script("return window.selectPayload();") == original
    state = driver.state("selected")
    assert state["focused"] and state["selection"] == original, state

def copy_from_browser(driver):
    prepare_selection(driver)
    input_command("copy", "ACK copy")
    state = wait_copy(driver, "after-native-copy")
    if copy_event(state):
        return "native-keyboard"
    # Explicitly label a fallback using WebDriver's trusted keyboard actions.
    assert driver.script("return window.selectPayload();") == original
    driver.keyboard_copy()
    state = wait_copy(driver, "after-webdriver-copy")
    assert copy_event(state), "Neither native nor WebDriver keyboard input produced a trusted copy event"
    return "webdriver-keyboard"

def verify(driver):
    driver.open()
    copy_method = copy_from_browser(driver)
    print("FIREFOX_COPY_METHOD:", copy_method, flush=True)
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

    # Do not spend build minutes until the browser has provided usable data.
    print("FIREFOX_CAPTURE_PASS: browser selection and source payload verified", flush=True)
    subprocess.run(["bash", str(harness / "build-probes.sh")], check=True, timeout=1200)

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
        "copy_method": copy_method,
        "before_mime": before_mime,
        "after_mime": after_mime,
        "before_reproduced": expected_before != original,
        "before_matches_reported_escape": expected_before == "".join("\\%02X" % b for b in original.encode()),
        "after_correct": True,
    }
    (logs / "comparison.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print("FIREFOX_COMPARISON:", json.dumps(result, ensure_ascii=False), flush=True)

def main():
    driver = Driver()
    try:
        verify(driver)
    except Exception:
        (logs / "failure-tree.json").write_text(json.dumps(tree(), ensure_ascii=False, indent=2))
        if driver.session:
            try:
                driver.state("failure-dom")
                driver.screenshot("failure-webpage")
            except Exception as error:
                print("Could not capture browser state:", error, flush=True)
        subprocess.run(["grim", str(logs / "failure-desktop.png")], timeout=10, check=False)
        raise
    finally:
        driver.close()

if __name__ == "__main__":
    main()
