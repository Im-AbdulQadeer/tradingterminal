#!/usr/bin/env bash
cd "$(dirname "$0")"
{ echo "service: $(systemctl is-active trading)"; .venv/bin/python status.py; rc=$?
  free -m | head -2; ss -ltn | grep -E ':(8000|7860) '; exit $rc; } 2>&1 | tee check_result.txt
exit ${PIPESTATUS[0]}
