#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
if [ ! -x .venv/bin/pip ]; then
  rm -rf .venv
  python3 -m venv .venv || { $SUDO apt-get update && $SUDO apt-get install -y python3 python3-venv && python3 -m venv .venv; }
fi
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python -m unittest -q tests.test_check
bash check.sh
