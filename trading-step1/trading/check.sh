#!/usr/bin/env bash
cd "$(dirname "$0")"
.venv/bin/python check.py 2>&1 | tee check_result.txt
exit ${PIPESTATUS[0]}
