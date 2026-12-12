# Progress
- Step 1: DONE (server confirmed Binance access).
- Step 2A: DONE (95 coins, prices match Binance).
- Step 2B: Home page, password, HTTPS (Caddy, sslip.io). PENDING server run and phone check. A/B bar arrives in step 3, signals in step 6.
- Reset password: delete data/auth.json and open the site again.
## Known problems
- Not tested against real Binance from the build chat.
- Server has 0.9 GB RAM and another app on port 7860 (HTTP). Do not touch it.
- Binance risk notices are not in this API data: add such coins to data/lists.json {"block": [], "allow": []}.
## Run
Install/update: `bash update.sh` | Check: `bash check.sh` | Logs: `journalctl -u trading -n 50`
