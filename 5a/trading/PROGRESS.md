# Progress
- Step 1: DONE (server confirmed Binance access).
- Step 2A: DONE (95 coins, prices match Binance).
- Step 2B: DONE (Home page live over HTTPS).
- Step 3A: DONE (13 tests on server).
- Step 3B: DONE (A/B accounts, live bid/ask for open trades, funding, balance and P/L on Home; server check Live data OK, Engine OK, HTTPS OK).
- Step 4: DONE (coin page and live chart; owner confirmed).
- Step 5 (detectors) is split in five parts, one at a time:
  - 5A indicators + swing points + market structure (app/indicators.py, app/structure.py): BUILT, PENDING server run (check.sh must print `RESULT: Detectors OK`).
  - 5B candlestick patterns (9.1, B5). 5C chart patterns (9.2, B6). 5D price action (9.3) + ICT (9.4, B4). 5E show everything on the chart (Indicators button, 13.3).
- Market condition (B3: trend / range / wild) comes in step 6 with the strategies (it needs 30 days of ATR history).
- Live P/L on coin cards comes with signals (step 6). Coin page signal, score, countdown, trade plan, checklists, analysis and news also come with steps 5 to 6 (nothing is shown as a placeholder).
- Chart live candle is built from stored 1m candles; if a minute is missing it uses a Binance snapshot (volume up to 2 s old). check output says which.
- Chart history requests stop when Binance request weight passes 60% (the engine keeps the rest).
- Known: after an outage, stop/target fill at the first price after reconnect.
- Pending risk rule: limit same-direction trades on linked coins.
- Reset password: delete data/auth.json and open the site again.
## Known problems
- Step 5A: indicators were compared with TA-Lib on a made-up test series (the build chat cannot reach Binance). Real-data proof = detectcheck.py output on the server.
- Not tested against real Binance from the build chat. Step 4 was tested in a real browser (Chromium, phone and PC sizes) against a synthetic exchange; real proof = check.sh output on the server.
- Server has 0.9 GB RAM and another app on port 7860 (HTTP). Do not touch it.
- Binance risk notices are not in this API data: add such coins to data/lists.json {"block": [], "allow": []}.
## Run
Install/update: `bash update.sh` | Check: `bash check.sh` | Logs: `journalctl -u trading -n 50`
