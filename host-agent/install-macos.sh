#!/usr/bin/env bash
set -euo pipefail
AGENT_DIR="$(cd "$(dirname "$0")" && pwd)"
RUNTIME_DIR="${1:-$(cd "$AGENT_DIR/../deploy/runtime" && pwd)}"
PLIST="/Library/LaunchDaemons/com.omnipbx.hostagent.plist"
cat <<PLIST_EOF | sudo tee "$PLIST" > /dev/null
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.omnipbx.hostagent</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/python3</string>
    <string>${AGENT_DIR}/omnipbx_host_agent.py</string>
    <string>--runtime-dir</string>
    <string>${RUNTIME_DIR}</string>
    <string>--interval</string>
    <string>5</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
</dict>
</plist>
PLIST_EOF
sudo launchctl load -w "$PLIST"
echo "OmniPBX Host Agent loaded on macOS."
