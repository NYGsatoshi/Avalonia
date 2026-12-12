# Issue #22887 — verification and handoff

Status as of 2026-12-12: the unchanged two-commit product patch has passed the scoped regression and interoperability qualification below. The current upstream snapshot requires a final repeat of the established upstream control workflow. No upstream PR, issue comment, merge, or change to either main branch is authorized by this record.

## Exact candidate

- Issue: https://github.com/AvaloniaUI/Avalonia/issues/22887
- Fork baseline: `91cc8647ccac973ddb68b3880c183a184328495e`
- Failing-test control: `80df995c7849d70d716a0c76d109323ddd0f5815`
- Fixed control: `edf2946ebe509ddf1a3aa629f97854237e017882`
- Source branch: [fix/22887-wayland-clipboard-mime-preference](https://github.com/NYGsatoshi/Avalonia/tree/fix/22887-wayland-clipboard-mime-preference)
- [Candidate diff](https://github.com/NYGsatoshi/Avalonia/compare/91cc8647ccac973ddb68b3880c183a184328495e...edf2946ebe509ddf1a3aa629f97854237e017882)

The product branch contains exactly two changed paths (+111/-5): the internal WaylandDataTransfer mapping implementation and a new 13-case regression test file. Verification harnesses and workflows are kept on the separate verification branch.

## Root cause and scope

The original mapping chooses the first MIME type that maps to DataFormat.Text. The two recognized aliases, text/plain and text/plain;charset=utf-8, need not carry equivalent payloads. Firefox 161.0.1 supplies the original UTF-8 in the latter and literal Unicode escapes in the former on the tested systems. Mutter 50.1 constructs its selection MIME list with g_list_prepend and sends offers in that list's order, which can reverse the source order. Sway 1.11 preserved the relevant source order in the observed Firefox test.

- [Mutter 50.1 list conversion](https://github.com/GNOME/mutter/blob/50.1/src/wayland/meta-selection-source-wayland.c#L144-L165)
- [Mutter 50.1 clipboard offers](https://github.com/GNOME/mutter/blob/50.1/src/wayland/meta-wayland-data-device.c#L1308-L1321)

The candidate makes explicit UTF-8 win regardless of offer order when both recognized aliases exist. It preserves the first logical format position, other formats and existing handling of either alias alone. It does not unescape content, change outbound MIME advertising, add a new public API, or reinterpret UTF8_STRING. Incoming clipboard and cross-process drag/drop share the mapping, so both were tested. If only bare text/plain is offered, this change cannot recover unavailable original UTF-8 bytes. Malformed or empty explicit UTF-8 data and arbitrary alternative MIME spellings are not addressed by this narrowly scoped patch.

## Completed evidence

| Qualification | Before | After | Run |
| --- | --- | --- | --- |
| Wayland unit tests (13 new cases included) | 60/63, exactly 3 expected failures | 63/63, no skipped results | [47454665140](https://github.com/NYGsatoshi/Avalonia/actions/runs/47454665140) |
| Independent native Wayland clipboard / TextBox, Sway 1.11 | 5/5 expected control outcomes | 5/5 expected fixed outcomes | [47523468175](https://github.com/NYGsatoshi/Avalonia/actions/runs/47523468175) |
| Real Firefox, Sway 1.11 | Correct; UTF-8 offered first | Correct | [47640310726](https://github.com/NYGsatoshi/Avalonia/actions/runs/47640310726) |
| Real Firefox, GNOME Shell / Mutter 50.1 | Literal \u65e5\u672c\u6642\u9593 | 日本時間 | [48097213183](https://github.com/NYGsatoshi/Avalonia/actions/runs/48097213183) |
| Native GTK -> Avalonia drag/drop on Sway | 5/5 expected outcomes | 5/5 expected outcomes | [48277725057](https://github.com/NYGsatoshi/Avalonia/actions/runs/48277725057) |
| Upstream 908e786b, exact test/fix patches | 60/63 (3 expected failures), clipboard 5/5, DnD 5/5 | 63/63, clipboard 5/5, DnD 5/5 | [48277725207](https://github.com/NYGsatoshi/Avalonia/actions/runs/48277725207) |

The first test control also produced exactly the expected failures in runs [47071780333](https://github.com/NYGsatoshi/Avalonia/actions/runs/47071780333) and [47125012261](https://github.com/NYGsatoshi/Avalonia/actions/runs/47125012261). A green before-control job means that the expected failure was observed, not that the bug was absent.

The GNOME run used Ubuntu 26.04.1, headless GNOME Shell / Mutter 50.1, Mozilla Firefox and compositor-native Ctrl+C. The same Firefox source supplied both probes. The receiver's complete MIME list, including duplicates, matched exactly. The old receiver selected bare text/plain; the new receiver selected text/plain;charset=utf-8. The independent Mutter read, Clipboard API and TextBox results matched. The observed real-browser escape representation is Unicode code-point escaping, not the exact UTF-8 byte escape representation in the issue. The exact reported byte-escape form was reproduced by the controlled native clipboard and GTK DnD sources.

Both native matrices cover plain-first, UTF-8-first, plain-only, UTF-8-only and deliberately literal escape text. DnD also checks the four-byte custom payload 00 01 80 FF and matching Wayland finish notifications. Harness unit tests cover D-Bus MIME decoding (5 cases) and DnD trace analysis (8 cases).

## Evidence artifacts

Artifact availability is subject to GitHub retention. The recorded digests are as returned by GitHub, not independently recomputed.

| Run | Artifact | GitHub digest |
| --- | --- | --- |
| [47523468175](https://github.com/NYGsatoshi/Avalonia/actions/runs/47523468175) | [native-wayland-after](https://github.com/NYGsatoshi/Avalonia/actions/runs/47523468175/artifacts/15934610231) | `sha256:ce90e3482ac814cb135bcd8a886fac93b63d51e8677182d611f47b01afd89a81` |
| [47523468175](https://github.com/NYGsatoshi/Avalonia/actions/runs/47523468175) | [native-wayland-before](https://github.com/NYGsatoshi/Avalonia/actions/runs/47523468175/artifacts/15934425425) | `sha256:873d9f1548b879080e800f70608fd08d3365192bede2eab4f5271a64873c21ed` |
| [47640310726](https://github.com/NYGsatoshi/Avalonia/actions/runs/47640310726) | [firefox-native-wayland-evidence](https://github.com/NYGsatoshi/Avalonia/actions/runs/47640310726/artifacts/15983653557) | `sha256:9fc1faa3641e85e21856f29744071abd7717528ed8c0b45870505d444c1265a4` |
| [48097213183](https://github.com/NYGsatoshi/Avalonia/actions/runs/48097213183) | [firefox-mutter-evidence](https://github.com/NYGsatoshi/Avalonia/actions/runs/48097213183/artifacts/16185205344) | `sha256:2d4e184edb33fab7c90b92f13a530a5954a2b3f9fc781aee0cbf70c5771fe6d1` |
| [48277725057](https://github.com/NYGsatoshi/Avalonia/actions/runs/48277725057) | [native-wayland-dnd-after](https://github.com/NYGsatoshi/Avalonia/actions/runs/48277725057/artifacts/16270696662) | `sha256:ad8960a28991530896de4a2c2416b7a0604539f122becdc81e9ca184bc255270` |
| [48277725057](https://github.com/NYGsatoshi/Avalonia/actions/runs/48277725057) | [native-wayland-dnd-before](https://github.com/NYGsatoshi/Avalonia/actions/runs/48277725057/artifacts/16270362036) | `sha256:161a57febbda68501dd9d96d328deae81a23626d15045200a7a6abffba5d87ea` |
| [48277725207](https://github.com/NYGsatoshi/Avalonia/actions/runs/48277725207) | [upstream-before-evidence](https://github.com/NYGsatoshi/Avalonia/actions/runs/48277725207/artifacts/16271180386) | `sha256:7239f15c2aba47668bc177c0a8077f7b68faf88d70317175b2ba3530e427fce9` |
| [48277725207](https://github.com/NYGsatoshi/Avalonia/actions/runs/48277725207) | [upstream-after-evidence](https://github.com/NYGsatoshi/Avalonia/actions/runs/48277725207/artifacts/16270446810) | `sha256:df7ef430c8cb9c3a28fd2248497978d7d44b7870c40008ae3a18467b6bae571f` |

## Final code audit and upstream drift

The candidate changes no public API or outgoing MIME mapping. Selection is made once during format-map construction, then reused by synchronous and asynchronous reads. No decoding, file-list, bitmap or custom-data conversion behavior is changed. Tests verify mixed-format order, plain-only compatibility and preservation of literal escapes. No new issue requiring a product-code change was found in the audit.

The fully qualified upstream snapshot was `908e786b37969da08930db65561a9326b7f965e8`. The current snapshot inspected on 2026-12-12 is `69dc1c1e02e72ffa73f57f28c95cfdc39a976e12` (16 commits ahead). Blob equality against the original baseline was confirmed for WaylandDataTransfer.cs, WaylandMimeMapper.cs, WindowImplBase.DragDrop.cs, WaylandDataDevice.cs, WaylandDataOffer.cs, the Wayland test project, global.json and CONTRIBUTING.md. The intervening changes do include Wayland keyboard/window code, additional keyboard-repeat tests and dependency changes, so the existing pinned-upstream control workflow is repeated on this new snapshot rather than treating blob equality as a substitute for testing.

## Limitations and maintainer handoff

- The report qualifies the exact candidate and the tested upstream snapshot, not every future upstream revision or all Avalonia platforms.
- Real Firefox/Mutter verification used a headless session and a test-only focus controller. It is a reproduction of the failure mechanism, not an exact reproduction of the reporter's browser version, escape spelling, or all application options.
- Native clipboard and DnD matrices test the relevant incoming data path. The complete Avalonia test matrix and every possible third-party MIME producer have not been run.
- Follow [Avalonia's contribution guidelines](https://github.com/AvaloniaUI/Avalonia/blob/69dc1c1e02e72ffa73f57f28c95cfdc39a976e12/CONTRIBUTING.md): the human contributor must review and understand the changes, obtain vouching if needed, and own any PR and review responses. This evidence is for that review; the verification harness is not part of the proposed patch.
