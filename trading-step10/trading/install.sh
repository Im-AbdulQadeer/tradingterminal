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
MemoryMax=700M
TimeoutStopSec=30
[Install]
WantedBy=multi-user.target
UNIT
# Watchdog (step 10): once a minute watch.py asks the service if it is alive and restarts it when it is frozen (see watch.py)
$SUDO tee /etc/systemd/system/trading-watch.service >/dev/null <<UNIT
[Unit]
Description=Check that the paper trading service is alive
[Service]
Type=oneshot
WorkingDirectory=$(pwd)
ExecStart="$(pwd)/.venv/bin/python" watch.py
TimeoutStartSec=90
UNIT
$SUDO tee /etc/systemd/system/trading-watch.timer >/dev/null <<UNIT
[Unit]
Description=Run the paper trading watchdog every minute
[Timer]
OnBootSec=3min
OnUnitActiveSec=1min
AccuracySec=10s
[Install]
WantedBy=timers.target
UNIT
# The system log must not fill the disk during a long run: at most 300 MB and 14 days
$SUDO mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=300M\nMaxRetentionSec=14day\n' | $SUDO tee /etc/systemd/journald.conf.d/trading.conf >/dev/null
$SUDO systemctl restart systemd-journald || true
$SUDO systemctl daemon-reload
$SUDO systemctl enable -q trading
$SUDO systemctl restart trading
$SUDO systemctl enable -q --now trading-watch.timer
DOMAIN=${DOMAIN:-172-198-131-42.sslip.io}
command -v caddy >/dev/null || { $SUDO apt-get update && $SUDO apt-get install -y caddy; }
if ! grep -q "$DOMAIN" /etc/caddy/Caddyfile 2>/dev/null; then
  $SUDO cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak 2>/dev/null || true
  printf '%s {\n    reverse_proxy 127.0.0.1:8000\n}\n' "$DOMAIN" | $SUDO tee /etc/caddy/Caddyfile >/dev/null
fi
if $SUDO ufw status 2>/dev/null | grep -q "Status: active"; then $SUDO ufw allow 80,443/tcp; fi
$SUDO systemctl enable -q caddy
$SUDO systemctl restart caddy
bash check.sh
