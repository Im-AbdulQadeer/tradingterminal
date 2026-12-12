#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
if [ ! -x .venv/bin/pip ]; then
  rm -rf .venv
  python3 -m venv .venv || { $SUDO apt-get update && $SUDO apt-get install -y python3-venv && python3 -m venv .venv; }
fi
.venv/bin/pip install -q --no-cache-dir -r requirements.txt
.venv/bin/python -m unittest discover -s tests -t .
$SUDO tee /etc/systemd/system/trading.service >/dev/null <<UNIT
[Unit]
Description=Paper trading data service
After=network-online.target
Wants=network-online.target
[Service]
User=$(id -un)
WorkingDirectory=$(pwd)
ExecStart="$(pwd)/.venv/bin/uvicorn" app.main:app --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5
MemoryMax=350M
[Install]
WantedBy=multi-user.target
UNIT
$SUDO systemctl daemon-reload
$SUDO systemctl enable -q trading
$SUDO systemctl restart trading
bash check.sh
