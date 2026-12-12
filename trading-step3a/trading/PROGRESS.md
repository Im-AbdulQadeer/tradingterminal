# Progress
- Step 1: DONE (server confirmed Binance access).
- Step 2A: DONE (95 coins, prices match Binance).
- Step 2B: DONE (Home page live over HTTPS).
- Step 3A: money engine app/engine.py with tests, volatile rule. PENDING server test run. Not yet connected to live data.
- Step 3B (needs approval): A/B accounts in SQLite, live bid/ask and funding, exchange rules, balance and P/L (USDT, PKR) on Home.
- Pending risk rule: limit same-direction trades on linked coins.
- Reset password: delete data/auth.json and open the site again.
## Known problems
- Not tested against real Binance from the build chat.
- Server has 0.9 GB RAM and another app on port 7860 (HTTP). Do not touch it.
- Binance risk notices are not in this API data: add such coins to data/lists.json {"block": [], "allow": []}.
## Run
Install/update: `bash update.sh` | Check: `bash check.sh` | Logs: `journalctl -u trading -n 50`
