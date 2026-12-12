# Decisions
- Step 1 uses only Python plus `websockets`; FastAPI arrives in step 2.
- WebSocket routes /market and /public, per Binance's WebSocket Change Notice (legacy URLs retired 2026-04-23).
- Server not confirmed yet; check.py prints system details (including systemd) to judge it.
- Step 2A: TradFi contracts excluded except gold (XAU) and silver (XAG). Coin list refreshes every 24h and on restart.
- Spread filter uses best bid/ask at refresh; live per-coin bid/ask comes with the paper engine (step 3).
- Candles kept 30 days; gaps up to 7 days are refilled after reconnect. Service memory capped at 350 MB.
- Step 2B: password is created on first visit, so it never passes through a chat. HTTPS name is 172-198-131-42.sslip.io; override with DOMAIN=...
- Owner approved: no new trade when 24h move is above 40% either way.
- All fills are taker market orders with 0.02% slippage estimate. Coin cooldown after 3 straight losses lasts until the next Pakistan day.
