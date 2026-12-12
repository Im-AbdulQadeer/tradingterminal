# Progress
- Step 1: DONE (server confirmed Binance access).
- Step 2A: DONE (95 coins, prices match Binance).
- Step 2B: DONE (Home page live over HTTPS).
- Step 3A: DONE (13 tests on server).
- Step 3B: DONE (A/B accounts, live bid/ask for open trades, funding, balance and P/L on Home; server check Live data OK, Engine OK, HTTPS OK).
- Step 4: DONE (coin page and live chart; owner confirmed).
- Step 5 (detectors) is split in five parts, one at a time:
  - 5A indicators + swing points + market structure (app/indicators.py, app/structure.py): DONE. Server check printed `RESULT: Detectors OK`, HTTPS OK, BTC / ETH / XAU on 15m, 1h and 4h all PASS (owner confirmed).
  - 5B candlestick patterns (9.1, B5) (app/candles.py, tests/test_candles.py): DONE. Server check printed `RESULT: Detectors OK`, `Chart OK`, HTTPS OK, every PASS line ends with candle patterns (BTC 15m: 621) (owner confirmed).
  - 5C chart patterns (9.2, B6) (app/chartpatterns.py, tests/test_chartpatterns.py): BUILT, PENDING server run. `bash update.sh` runs the unit tests, then `bash check.sh` must print `RESULT: Detectors OK` and each PASS line must now end with "N chart patterns (...)" after the candle patterns. Nothing new appears on the website yet (patterns are shown on the chart in 5E).
  - 5D price action (9.3) + ICT (9.4, B4). 5E show everything on the chart (Indicators button, 13.3).
- 5B covers 39 patterns: Doji (4 kinds), Marubozu (2), Hammer, Hanging Man, Inverted Hammer, Shooting Star, Pin Bar (2), Spinning Top, Engulfing (2), Harami (2), Harami Cross (2), Piercing Line, Dark Cloud, Tweezer Top/Bottom, Inside Bar, Outside Bar, Kicking (2), Morning/Evening Star, Three White Soldiers, Three Black Crows, Three Inside Up/Down, Three Outside Up/Down, Abandoned Baby (2), Rising/Falling Three Methods.
- 5C covers 18 patterns, 10 written once for the bearish side and 10 mirrored for the bullish side: Double Top / Bottom, Triple Top / Bottom, Head and Shoulders (and inverse), Rising / Falling Wedge, Bear / Bull Flag, Bear / Bull Pennant, Descending / Ascending Triangle, Symmetrical Triangle, Rectangle, Inverse Cup and Handle / Cup and Handle.
- 5C reports each pattern once, on the first closed candle that closes beyond its line, with entry, stop, target (B6), reward/risk, breakout volume ratio, the swing points and the lines to draw. It does not yet: match patterns with support/resistance (step 5D), measure success rates per coin and timeframe (step 7), score them or turn them into trades (step 6).
- 5B does not yet: match a pattern with support/resistance (location, step 5D), measure its success rate per coin and timeframe or ignore weak ones (step 7), score it (step 6).
- Market condition (B3: trend / range / wild) comes in step 6 with the strategies (it needs 30 days of ATR history).
- Live P/L on coin cards comes with signals (step 6). Coin page signal, score, countdown, trade plan, checklists, analysis and news also come with steps 5 to 6 (nothing is shown as a placeholder).
- Chart live candle is built from stored 1m candles; if a minute is missing it uses a Binance snapshot (volume up to 2 s old). check output says which.
- Chart history requests stop when Binance request weight passes 60% (the engine keeps the rest).
- Known: after an outage, stop/target fill at the first price after reconnect.
- Pending risk rule: limit same-direction trades on linked coins.
- Reset password: delete data/auth.json and open the site again.
## Known problems
- Step 5A: indicators were compared with TA-Lib on a made-up test series (the build chat cannot reach Binance). Real-data proof = detectcheck.py output on the server (passed).
- Step 5C: this time the build chat could run Python. All 24 chart pattern tests pass, together with the earlier candle, indicator, structure and detectcheck tests (71 tests, with a stand-in for the websockets package that only exists in the build chat). The detectors were also run once on real Binance SPOT candles (data-api.binance.vision, BTC, ETH, gold token): 20 to 56 patterns per 1000 candles, no repaint, 0.02 s. Futures candles from fapi.binance.com are blocked from the build chat, so real Futures proof = detectcheck.py output on the server.
- Step 5C: patterns are found on real charts in realistic numbers, but whether they make money is NOT known. That is measured in step 7. Many found patterns have reward/risk under 1 (the raw B6 target with the raw B6 stop); step 6 will decide what to do with them.
- Not tested against real Binance from the build chat. Step 4 was tested in a real browser (Chromium, phone and PC sizes) against a synthetic exchange; real proof = check.sh output on the server.
- Server has 0.9 GB RAM and another app on port 7860 (HTTP). Do not touch it.
- Binance risk notices are not in this API data: add such coins to data/lists.json {"block": [], "allow": []}.
## Run
Install/update: `bash update.sh` | Check: `bash check.sh` | Logs: `journalctl -u trading -n 50`
Code is also on GitHub: https://github.com/Im-AbdulQadeer/tradingterminal (folder trading/).
