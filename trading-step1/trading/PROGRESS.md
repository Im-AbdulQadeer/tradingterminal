# Progress
## Step 1: install and connection test
Done: install.sh, update.sh, check.sh, check.py, unit tests (local test servers).
Pending: run on the real server. Step 1 is complete only when check.sh prints "Binance access CONFIRMED".
Known problems: not tested against real Binance (the build chat cannot reach it). install.sh needs internet, and apt + sudo if python3-venv is missing.
## How to run
First time: `bash install.sh` | Again: `bash check.sh` | After new files: `bash update.sh`
## Next (needs owner approval)
Step 2: live data, coin filter, Home page. Suggested, not yet approved: add password and HTTPS in step 2.
