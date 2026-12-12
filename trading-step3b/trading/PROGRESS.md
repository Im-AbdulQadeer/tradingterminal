# Progress
- Step 1: DONE (server confirmed Binance access).
- Step 2A: DONE (95 coins, prices match Binance).
- Step 2B: DONE (Home page live over HTTPS).
- Step 3A: DONE (13 tests on server).
- Step 3B: A/B accounts (app/broker.py), live bid/ask for open trades, funding, balance and P/L on Home. PENDING server run.
- Step 4 (needs approval): coin page and live chart.
- Live P/L on coin cards comes with signals (step 6).
- Known: after an outage, stop/target fill at the first price after reconnect.
- Pending risk rule: limit same-direction trades on linked coins.
- Reset password: delete data/auth.json and open the site again.
## Known problems
- Not tested against real Binance from the build chat.
- Server has 0.9 GB RAM and another app on port 7860 (HTTP). Do not touch it.
- Binance risk notices are not in this API data: add such coins to data/lists.json {"block": [], "allow": []}.
## Run
Install/update: `bash update.sh` | Check: `bash check.sh` | Logs: `journalctl -u trading -n 50`
