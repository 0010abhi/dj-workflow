#!/usr/bin/env bash
# Install the nightly audit job for the current user.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
bin="$(cd "$here/.." && pwd)/.venv/bin/djpipe"
[[ -x "$bin" ]] || bin="$(command -v djpipe)" || { echo "djpipe not installed"; exit 1; }
dest="$HOME/Library/LaunchAgents/com.djpipe.audit.plist"
sed -e "s|__DJPIPE_BIN__|$bin|" -e "s|__HOME__|$HOME|g" "$here/launchd/com.djpipe.audit.plist" > "$dest"
launchctl bootout "gui/$(id -u)/com.djpipe.audit" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$dest"
echo "Installed: nightly 03:00 audit of 00_Legacy_Inbox + 01_Raw_Downloads -> $dest"
