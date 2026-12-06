#!/usr/bin/env bash
set -euo pipefail
cd "$GITHUB_WORKSPACE"
for phase in before after; do
    (
        cd "$phase"
        if [[ "$phase" == before ]]; then
            expected=80df995c7849d70d716a0c76d109323ddd0f5815
        else
            expected=edf2946ebe509ddf1a3aa629f97854237e017882
        fi
        test "$(git rev-parse HEAD)" = "$expected"
        dotnet build src/Avalonia.Build.Tasks/Avalonia.Build.Tasks.csproj --configuration Release
        mkdir -p samples/WaylandClipboardProbe
        cp ../harness/verification/wayland-22887/Probe.csproj samples/WaylandClipboardProbe/
        cp ../harness/verification/mutter-22887/Program.cs samples/WaylandClipboardProbe/
        dotnet build samples/WaylandClipboardProbe/Probe.csproj --configuration Release
        test -s samples/WaylandClipboardProbe/bin/Release/net10.0/Probe.dll
    )
done
