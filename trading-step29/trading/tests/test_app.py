import os, tempfile, unittest
from app.filter import FOREVER, apply
from app.market import Market

NOW = 2_000_000_000_000
def contract(name, **kw):
    return {"symbol": name, "baseAsset": name[:-4], "quoteAsset": "USDT", "contractType": "PERPETUAL",
            "underlyingType": "COIN", "status": "TRADING", "deliveryDate": FOREVER + 1, "onboardDate": 0, **kw}

class AppTests(unittest.TestCase):
    def test_filter(self):
        symbols = [contract("AAAUSDT"), contract("MEMEUSDT", underlyingSubType=["Meme"]),
                   contract("NEWUSDT", onboardDate=NOW), contract("ENDUSDT", deliveryDate=NOW),
                   contract("STKUSDT", contractType="TRADIFI_PERPETUAL", underlyingType="EQUITY"),
                   contract("XAUUSDT", contractType="TRADIFI_PERPETUAL", underlyingType="COMMODITY"),
                   contract("WIDEUSDT"), contract("LOWUSDT")]
        tickers = [{"symbol": s["symbol"], "quoteVolume": "1" if s["symbol"] == "LOWUSDT" else "2e7"} for s in symbols]
        books = [{"symbol": s["symbol"], "bidPrice": "100", "askPrice": "101" if s["symbol"] == "WIDEUSDT" else "100.01"} for s in symbols]
        ok, removed = apply(symbols, tickers, books, {}, NOW)
        self.assertEqual(ok, ["AAAUSDT"])          # step 29: XAU (gold) is a slow non-crypto token, not eligible any more
        self.assertEqual(len(removed), 7)
        self.assertIn("slow non-crypto", removed["XAUUSDT"])

    def test_candle_saved_only_when_closed_and_stale_is_delayed(self):
        with tempfile.TemporaryDirectory() as d:
            m = Market(os.path.join(d, "t.db"))
            m.coins, m.group = {"AAAUSDT": {"price": None}}, {"AAAUSDT": 0}
            k = {"t": 1, "o": "1", "h": "2", "l": "1", "c": "2", "v": "3", "x": False}
            count = lambda: m.db.execute("SELECT COUNT(*) FROM candles").fetchone()[0]
            m.on_message({"s": "AAAUSDT", "k": k}, 0)
            self.assertEqual(count(), 0)
            m.on_message({"s": "AAAUSDT", "k": {**k, "x": True}}, 0)
            self.assertEqual(count(), 1)
            self.assertTrue(m.status()["coins"]["AAAUSDT"]["delayed"])  # no mark price yet
            m.on_message([{"s": "AAAUSDT", "p": "2", "r": "0"}])
            self.assertFalse(m.status()["coins"]["AAAUSDT"]["delayed"])
            m.on_message([{"s": "AAAUSDT", "c": "110", "o": "100", "q": "5"}])
            self.assertAlmostEqual(m.coins["AAAUSDT"]["change"], 10)
            m.db.close()
