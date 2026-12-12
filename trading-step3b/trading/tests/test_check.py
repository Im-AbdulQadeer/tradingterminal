"""Tests use local servers with test values; they do not contact Binance."""
import json, threading, unittest, urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from websockets.sync.server import serve
import check

class Handler(BaseHTTPRequestHandler):
    body, status = {}, 200
    def do_GET(self):
        self.send_response(Handler.status); self.end_headers()
        self.wfile.write(json.dumps(Handler.body).encode())
    def log_message(self, *a): pass

class CheckTests(unittest.TestCase):
    def setUp(self):
        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        check.REST = f"http://127.0.0.1:{self.http.server_port}"
        Handler.status = 200
    def tearDown(self):
        self.http.shutdown(); self.http.server_close()

    def test_counts_only_trading_usdt_perpetuals(self):
        good = {"contractType": "PERPETUAL", "quoteAsset": "USDT", "status": "TRADING"}
        Handler.body = {"symbols": [good, {**good, "status": "BREAK"}, {**good, "quoteAsset": "USDC"}]}
        self.assertTrue(check.contracts().startswith("1 "))

    def test_crossed_price_fails(self):
        Handler.body = {"bidPrice": "2", "askPrice": "1"}
        with self.assertRaises(ValueError): check.best_price()

    def test_blocked_country_is_explained(self):
        Handler.status = 451
        with self.assertRaises(urllib.error.HTTPError) as c: check.get_json("/x")
        self.assertIn("country", check.explain(c.exception))

    def test_stream_receives_and_times_out(self):
        def handler(ws):
            ws.send(json.dumps({"stream": "a"}))
            try: ws.recv()
            except Exception: pass
        with serve(handler, "127.0.0.1", 0) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            check.WS = f"ws://127.0.0.1:{server.socket.getsockname()[1]}"
            self.assertIn("1 stream", check.stream("market", ["a"], 3))
            with self.assertRaises(TimeoutError): check.stream("market", ["a", "b"], 1)
            server.shutdown()
