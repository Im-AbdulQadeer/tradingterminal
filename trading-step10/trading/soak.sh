#!/usr/bin/env bash
# Step 10: the report of the long run. Run it any time (it only reads); paste the whole output back to the chat.
cd "$(dirname "$0")"
{ echo "service: $(systemctl is-active trading)   watchdog timer: $(systemctl is-active trading-watch.timer)"
  echo "service started: $(systemctl show trading -p ActiveEnterTimestamp --value)"
  .venv/bin/python soakcheck.py "$@"; rc=$?
  echo "--- last watchdog lines (data/watch.log)"; tail -n 8 data/watch.log 2>/dev/null || echo "(none: the watchdog never had to act)"
  echo "--- last 15 service log lines that are not routine"; journalctl -u trading -n 400 --no-pager 2>/dev/null | grep -E "ERROR|Traceback|crashed|Exception" | tail -n 15 || true
  exit $rc; } 2>&1 | tee soak_result.txt
exit ${PIPESTATUS[0]}
