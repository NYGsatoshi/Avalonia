"""Validate the actual source and destination objects of a GTK Wayland drag."""

import re

PLAIN = "text/plain"
UTF8 = "text/plain;charset=utf-8"
CUSTOM = "application/x-avalonia-example"


def check_wayland(source_body, target_body, expected_offers, selected):
    starts = list(re.finditer(
        r"wl_data_device[#@]\d+\.start_drag\(wl_data_source[#@](\d+),",
        source_body))
    assert len(starts) == 1, ("Expected one drag source", starts)
    start = starts[0]
    source = r"wl_data_source[#@]" + start.group(1) + r"\."
    offer_pattern = source + r'offer\("([^"]+)"'
    # GTK 3 advertises the same MIME types before and after start_drag,
    # adding the standard DELETE target afterwards. Do not count both
    # advertisement passes as separate receiver-side offers.
    initial = re.findall(offer_pattern, source_body[:start.start()])
    assert initial == expected_offers, ("Unexpected initial source order", initial)
    advertised = re.findall(offer_pattern, source_body)
    assert set(advertised) <= set(expected_offers) | {"DELETE"}, advertised
    unique_advertised = list(dict.fromkeys(advertised))

    enters = list(re.finditer(
        r"wl_data_device[#@](\d+)\.enter\([^\r\n]*,\s*wl_data_offer[#@](\d+)\)",
        target_body))
    assert len(enters) == 1, ("Expected one target enter", enters)
    enter = enters[0]
    device = r"wl_data_device[#@]" + enter.group(1) + r"\."
    offer = r"wl_data_offer[#@]" + enter.group(2) + r"\."
    drops = list(re.finditer(device + r"drop\(\)", target_body))
    assert len(drops) == 1 and drops[0].start() > enter.end(), "Missing or misplaced drop"

    # Do not deduplicate receiver-side offers: their precise order is the
    # independent input to Avalonia's MIME preference logic.
    actual_offers = re.findall(offer + r'offer\("([^"]+)"', target_body)
    assert actual_offers == unique_advertised, (actual_offers, unique_advertised)
    assert [mime for mime in actual_offers if mime != "DELETE"] == expected_offers, actual_offers

    reads = list(re.finditer(offer + r'receive\("([^"]+)"', target_body))
    assert [m.group(1) for m in reads] == [selected, CUSTOM], reads
    assert all(m.start() > drops[0].end() for m in reads), "Reads must follow drop"
    finishes = list(re.finditer(offer + r"finish\(\)", target_body))
    assert len(finishes) == 1 and finishes[0].start() > reads[-1].end(), "Missing or premature finish"

    sends = list(re.finditer(source + r'send\("([^"]+)"', source_body))
    assert [m.group(1) for m in sends] == [selected, CUSTOM], sends
    done = list(re.finditer(source + r"dnd_finished\(\)", source_body))
    assert len(done) == 1 and done[0].start() > sends[-1].end(), "Missing source completion"
    return {"source_id": start.group(1), "offer_id": enter.group(2),
            "source_offers": advertised, "target_offers": actual_offers,
            "received": [m.group(1) for m in reads]}
