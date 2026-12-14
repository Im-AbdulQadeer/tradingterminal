"""Coin safety filter (brief section 3). Pure logic."""
FOREVER = 4_000_000_000_000  # normal perpetuals have a far-future deliveryDate
METALS = {"XAU", "XAG"}

def reason(s, volume, spread, block, allow, now_ms):
    """Return why a contract is removed, or None if it passes."""
    tags = {t.lower() for t in s.get("underlyingSubType", [])}
    if s["symbol"] in block: return "manual block list"
    if s.get("status") != "TRADING": return "not trading"
    crypto = s["contractType"] == "PERPETUAL" and s.get("underlyingType") == "COIN"
    if not crypto and s.get("baseAsset") not in METALS: return "stock, ETF, index, pre-market or other type"
    if "pre-market" in tags: return "pre-market"
    if "meme" in tags and s["symbol"] not in allow: return "meme coin"
    if s.get("deliveryDate", 0) < FOREVER: return "delisting scheduled"
    if "onboardDate" not in s or now_ms - s["onboardDate"] < 180 * 86_400_000: return "listed under 180 days"   # step 21: Six Terminals minimum history
    if volume is None or volume < 15_000_000: return "24h volume under 15M USDT"                                 # step 21: Six Terminals volume floor
    if spread is None or spread > 0.001: return "spread over 0.1% or unavailable"
    return None

def apply(symbols, tickers, books, lists, now_ms):
    volume = {t["symbol"]: float(t["quoteVolume"]) for t in tickers}
    spread = {}
    for b in books:
        bid, ask = float(b["bidPrice"]), float(b["askPrice"])
        if 0 < bid <= ask: spread[b["symbol"]] = (ask - bid) / ((ask + bid) / 2)
    ok, removed = [], {}
    for s in symbols:
        if s.get("quoteAsset") != "USDT" or not s.get("contractType", "").endswith("PERPETUAL"): continue
        name = s["symbol"]
        why = reason(s, volume.get(name), spread.get(name), set(lists.get("block", [])), set(lists.get("allow", [])), now_ms)
        if why: removed[name] = why
        else: ok.append(name)
    return sorted(ok), removed
