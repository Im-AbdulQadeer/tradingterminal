#!/usr/bin/env bash
cd "$(dirname "$0")"
{ echo "service: $(systemctl is-active trading)"; .venv/bin/python status.py; rc=$?; .venv/bin/python selftest.py || rc=1
  .venv/bin/python chartcheck.py || rc=1
  .venv/bin/python detectcheck.py || rc=1
  .venv/bin/python signalcheck.py || rc=1
  .venv/bin/python learncheck.py || rc=1
  .venv/bin/python historycheck.py || rc=1
  .venv/bin/python pushcheck.py || rc=1
  echo "watchdog timer: $(systemctl is-active trading-watch.timer)"
  .venv/bin/python soakcheck.py --hours 24 || rc=1
  D=$(awk 'NR==1{print $1}' /etc/caddy/Caddyfile)
  for i in $(seq 12); do
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 --resolve "$D:443:127.0.0.1" "https://$D/login")
    [ "$code" = 200 ] && break; sleep 5
  done
  if [ "$code" = 200 ]; then echo "HTTPS OK: https://$D"; else echo "HTTPS FAIL ($code): journalctl -u caddy -n 20"; rc=1; fi
  if [ "$code" = 200 ]; then
    R="--resolve $D:443:127.0.0.1"
    man=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 $R "https://$D/manifest.webmanifest")
    sw=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 $R "https://$D/sw.js")
    api=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 $R "https://$D/api/signals")
    pg=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 $R "https://$D/")
    hsts=$(curl -sI --max-time 10 $R "https://$D/login" | grep -ci '^strict-transport-security')
    if [ "$man" = 200 ] && [ "$sw" = 200 ] && [ "$api" = 401 ] && [ "$pg" = 303 ] && [ "$hsts" -ge 1 ]; then
      echo "HTTPS web app OK: manifest $man, service worker $sw, data without password $api, home page without password $pg (login), HSTS on"
    else
      echo "HTTPS web app FAIL: manifest $man (want 200), service worker $sw (200), data without password $api (401), home without password $pg (303), HSTS lines $hsts (1)"; rc=1
    fi
  fi
  free -m | head -2; ss -ltn | grep -E ':(80|443|8000|7860) '; exit $rc; } 2>&1 | tee check_result.txt
exit ${PIPESTATUS[0]}
