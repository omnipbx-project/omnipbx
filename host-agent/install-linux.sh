#!/usr/bin/env bash
set -euo pipefail
AGENT_DIR="$(cd "$(dirname "$0")" && pwd)"
RUNTIME_DIR="${1:-$(cd "$AGENT_DIR/../deploy/runtime" && pwd)}"
cat <<UNIT > /etc/systemd/system/omnipbx-host-agent.service
[Unit]
Description=OmniPBX Cross-Platform Host Network Agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 ${AGENT_DIR}/omnipbx_host_agent.py --runtime-dir ${RUNTIME_DIR} --interval 5
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now omnipbx-host-agent.service
systemctl status omnipbx-host-agent.service --no-pager
