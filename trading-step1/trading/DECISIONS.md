# Decisions
- Step 1 uses only Python plus `websockets`; FastAPI arrives in step 2.
- WebSocket routes /market and /public, per Binance's WebSocket Change Notice (legacy URLs retired 2026-04-23).
- Server not confirmed yet; check.py prints system details (including systemd) to judge it.
