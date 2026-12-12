#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
if git remote 2>/dev/null | grep -q .; then git pull --ff-only; fi
bash install.sh
