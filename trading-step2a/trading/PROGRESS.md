# Progress
- Step 1: DONE (server confirmed Binance access).
- Step 2A: coin filter, live 1m candles and mark price, systemd service `trading` on 127.0.0.1:8000. Unit tests pass; PENDING real-server run (`check.sh` must print "Step 2A OK").
- Step 2B (needs approval): Home page, password, HTTPS.
## Known problems
- Not tested against real Binance from the build chat.
- Server has 0.9 GB RAM and another app on port 7860 (HTTP). Do not touch it.
- No public HTTPS yet. Binance risk notices are not in this API data: add such coins to data/lists.json {"block": [], "allow": []}.
## Run
Install/update: `bash update.sh` | Check: `bash check.sh` | Logs: `journalctl -u trading -n 50`
