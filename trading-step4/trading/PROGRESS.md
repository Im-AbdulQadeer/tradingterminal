# Progress
- Step 1: DONE (server confirmed Binance access).
- Step 2A: DONE (95 coins, prices match Binance).
- Step 2B: DONE (Home page live over HTTPS).
- Step 3A: DONE (13 tests on server).
- Step 3B: A/B accounts (app/broker.py), live bid/ask for open trades, funding, balance and P/L on Home. PENDING server run.
- Step 4 (needs approval): coin page and live chart.
- Live P/L on coin cards comes with signals (step 6). Coin page signal, score, countdown, trade plan, checklists, analysis and news also come with steps 5 to 6 (nothing is shown as a placeholder).
- Chart live candle is built from stored 1m candles; if a minute is missing it uses a Binance snapshot (volume up to 2 s old). check output says which.
- Chart history requests stop when Binance request weight passes 60% (the engine keeps the rest).
- Known: after an outage, stop/target fill at the first price after reconnect.
- Pending risk rule: limit same-direction trades on linked coins.
- Reset password: delete data/auth.json and open the site again.
## Known problems
- Not tested against real Binance from the build chat. Step 4 was tested in a real browser (Chromium, phone and PC sizes) against a synthetic exchange; real proof = check.sh output on the server.
- Server has 0.9 GB RAM and another app on port 7860 (HTTP). Do not touch it.
- Binance risk notices are not in this API data: add such coins to data/lists.json {"block": [], "allow": []}.
## Run
Install/update: `bash update.sh` | Check: `bash check.sh` | Logs: `journalctl -u trading -n 50`
