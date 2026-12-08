import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

phase, probe, logs_arg = sys.argv[1:]
logs = Path(logs_arg)
build = logs / "build"
original = "日本時間"
escaped = "\\E6\\97\\A5\\E6\\9C\\AC\\E6\\99\\82\\E9\\96\\93"
plain, utf8 = "text/plain", "text/plain;charset=utf-8"
custom = "application/x-avalonia-example"
known = (plain, utf8, custom)
env = dict(os.environ, WAYLAND_DEBUG="client")


def run(*args):
    return subprocess.check_output(args, timeout=10)


def tree():
    return json.loads(run("swaymsg", "-t", "get_tree"))


def node_for(node, title):
    if node.get("name") == title and node.get("app_id"):
        return node
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        found = node_for(child, title)
        if found:
            return found
    return None


def wait_for(predicate, label, seconds=12, processes=()):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        for process in processes:
            if process.poll() is not None:
                raise RuntimeError(f"{label}: child exited with {process.returncode}")
        time.sleep(.05)
    raise TimeoutError(label)


def read(path):
    return path.read_text(errors="replace")


def stop(process):
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class Input:
    def __init__(self):
        self.log = logs / "input.log"
        self.stream = self.log.open("wb")
        self.errors = (logs / "input-wayland.log").open("wb")
        self.process = subprocess.Popen([str(build / "input")], env=env,
            stdin=subprocess.PIPE, stdout=self.stream, stderr=self.errors, text=True)

    def ready(self):
        wait_for(lambda: "READY seat0" in read(self.log).splitlines(), "Input not ready",
                 processes=(self.process,))

    def command(self, cmd):
        ack = "ACK " + cmd.split()[0]
        previous = read(self.log).splitlines().count(ack)
        self.process.stdin.write(cmd + "\n")
        self.process.stdin.flush()
        wait_for(lambda: read(self.log).splitlines().count(ack) == previous + 1,
                 "Input command failed: " + cmd, seconds=5, processes=(self.process,))

    def move(self, x, y, width, height):
        self.command(f"move {x} {y} {width} {height}")

    def close(self):
        stop(self.process)
        self.stream.close()
        self.errors.close()


def center(node):
    rect = node["rect"]
    return rect["x"] + rect["width"] // 2, rect["y"] + rect["height"] // 2


def check_wayland(source_body, target_body, expected_offers, selected):
    source_offers = re.findall(r'wl_data_source[#@]\d+\.offer\("([^"]+)"', source_body)
    assert [mime for mime in source_offers if mime in known] == expected_offers, source_offers
    assert re.search(r"wl_data_device[#@]\d+\.start_drag\(", source_body), "Missing Wayland drag source"
    assert re.search(r"wl_data_device[#@]\d+\.enter\(", target_body), "Missing Wayland drag enter"
    assert re.search(r"wl_data_device[#@]\d+\.drop\(", target_body), "Missing Wayland drop"
    target_offers = re.findall(r'wl_data_offer[#@]\d+\.offer\("([^"]+)"', target_body)
    assert [mime for mime in target_offers if mime in known] == expected_offers, target_offers
    receives = re.findall(r'wl_data_offer[#@]\d+\.receive\("([^"]+)"', target_body)
    assert receives == [selected, custom], receives
    assert re.search(r"wl_data_offer[#@]\d+\.finish\(", target_body), "Missing Wayland drop finish"
    assert re.search(r"wl_data_source[#@]\d+\.dnd_finished\(", source_body), "Source did not receive dnd_finished"


def case(controller, name, order, p, u, offers):
    selected = utf8 if phase == "after" and utf8 in offers else next(m for m in offers if m in (plain, utf8))
    expected = u if selected == utf8 else p
    source_log = logs / (name + ".source.log")
    target_log = logs / (name + ".target.log")
    source = target = None
    with source_log.open("wb") as so, target_log.open("wb") as to:
        try:
            source = subprocess.Popen([str(build / "source"), order, p, u],
                env=env, stdout=so, stderr=subprocess.STDOUT)
            wait_for(lambda: "SOURCE_READY" in read(source_log).splitlines(), "GTK startup", processes=(source,))
            wait_for(lambda: node_for(tree(), "Avalonia 22887 GTK Drag Source"), "GTK window", processes=(source,))
            target = subprocess.Popen(["dotnet", probe, expected],
                env=env, stdout=to, stderr=subprocess.STDOUT)
            wait_for(lambda: "TARGET_READY" in read(target_log).splitlines(), "Avalonia startup", processes=(source, target))
            target_node = wait_for(lambda: node_for(tree(), "Avalonia 22887 Drop Target"),
                "Avalonia window", processes=(source, target))
            source_node = node_for(tree(), "Avalonia 22887 GTK Drag Source")
            assert source_node and source_node.get("pid") != target_node.get("pid"), (source_node, target_node)
            (logs / (name + ".tree.json")).write_text(json.dumps(tree(), indent=2))
            active = [o for o in json.loads(run("swaymsg", "-t", "get_outputs")) if o.get("active")]
            assert len(active) == 1, active
            rect = active[0]["rect"]
            assert rect["x"] == rect["y"] == 0, rect
            width, height = rect["width"], rect["height"]
            sx, sy = center(source_node)
            tx, ty = center(target_node)
            assert abs(tx - sx) > 80 or abs(ty - sy) > 80, "Windows overlap"
            controller.move(sx, sy, width, height)
            time.sleep(.25)
            controller.command("press")
            time.sleep(.15)
            # Cross GTK's drag threshold without leaving the source window.
            nx = sx + (25 if tx >= sx else -25)
            controller.move(nx, sy, width, height)
            wait_for(lambda: "DRAG_BEGIN" in read(source_log).splitlines(), "GTK drag did not start",
                processes=(source, target))
            for step in range(1, 13):
                controller.move(round(nx + (tx - nx) * step / 12),
                                round(sy + (ty - sy) * step / 12), width, height)
                time.sleep(.04)
            wait_for(lambda: "DRAG_ENTER Copy" in read(target_log).splitlines(), "Avalonia did not accept Copy",
                processes=(source, target))
            time.sleep(.3)
            controller.command("release")
            assert target.wait(timeout=20) == 0, read(target_log)[-6000:]
            wait_for(lambda: "DRAG_END" in read(source_log).splitlines(), "GTK drag did not finish",
                processes=(source,))
            tb, sb = read(target_log), read(source_log)
            assert "DROP_PASS" in tb.splitlines(), tb[-6000:]
            assert "DROP_TEXT_BASE64 " + base64.b64encode(expected.encode()).decode() in tb.splitlines()
            assert "DROP_CUSTOM_HEX 000180FF" in tb.splitlines()
            assert [line for line in sb.splitlines() if line.startswith("SENT ")] == ["SENT " + selected, "SENT " + custom]
            assert not any(line.startswith("DRAG_FAILED") for line in sb.splitlines()), sb[-6000:]
            check_wayland(sb, tb, offers, selected)
            print("DND_CASE_PASS:", json.dumps({"phase": phase, "case": name,
                "offers": offers, "selected": selected, "text": expected, "binary": "000180FF"},
                ensure_ascii=False), flush=True)
        except BaseException:
            print(read(source_log)[-9000:], flush=True)
            print(read(target_log)[-9000:], flush=True)
            raise
        finally:
            stop(target)
            stop(source)


def main():
    assert phase in ("before", "after"), phase
    controller = Input()
    try:
        controller.ready()
        for args in (
            ("plain-first", "plain-first", escaped, original, [plain, custom, utf8]),
            ("utf8-first", "utf8-first", escaped, original, [utf8, custom, plain]),
            ("plain-only", "plain-only", original, original, [plain, custom]),
            ("utf8-only", "utf8-only", escaped, original, [utf8, custom]),
            ("literal", "utf8-only", original, escaped, [utf8, custom]),
        ):
            case(controller, *args)
        print("DND_MATRIX_PASS:", phase, "5/5", flush=True)
    finally:
        controller.close()


if __name__ == "__main__":
    main()
