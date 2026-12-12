"""News and market mood (brief 8.1, 10). Free sources only, read the way their owners allow (public feeds and public JSON):
  * Cointelegraph and Decrypt RSS feeds (CoinDesk's feed answers automatic readers with a security check, so it is not used)
  * Binance announcements (new listings, delistings, news) from Binance's own public support-article list
  * Fear and Greed index from alternative.me (one request a day)
Each item is tagged with coin, positive / negative / neutral, importance 1 to 3, source and time, and keeps its source link.
Rules are plain keywords on the headline. A headline is a text to analyse, never an instruction. News alone never opens a trade:
it only moves the 10 news points of the score (B10) and can end a signal or close a trade early when it is clearly against it."""
import json, re, time, urllib.request, xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

FEEDS = {"Cointelegraph": "https://cointelegraph.com/rss", "Decrypt": "https://decrypt.co/feed"}
BINANCE = "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query?type=1&pageNo=1&pageSize=15&catalogId="
BINANCE_CATALOGS = {48: "listing", 49: "news", 161: "delisting"}
FNG = "https://api.alternative.me/fng/"
MAX_BYTES = 2_000_000
KEEP = 150                 # newest items kept in memory
LOOKBACK_MS = 6 * 3_600_000

NEGATIVE = ("hack", "exploit", "stolen", "theft", "lawsuit", "sues", "sued", "ban ", "bans", "crackdown", "delist", "outage", "fraud",
            "collapse", "bankrupt", "liquidat", "plunge", "crash", "dump", "sell-off", "selloff", "investigation", "charges", "rug pull",
            "drain", "breach", "halt", "suspend", "fine", "warning", "warns", "slump", "tumble", "fear", "outflow")
POSITIVE = ("approve", "approval", "inflow", "surge", "rally", "soar", "record high", "all-time high", "adopt", "partnership", "upgrade",
            "launch", "will add", "listing", "accumulate", "bullish", "jump", "gain", "rebound", "breakout", "integrat", "wins")
HIGH = ("hack", "exploit", "stolen", "delist", "ban ", "bans", "crackdown", "bankrupt", "fraud", "collapse", "lawsuit", "sec ", "etf",
        "rate decision", "fed ", "breach", "halt", "suspend")
NAMES = {"bitcoin": "BTC", "ethereum": "ETH", "ether ": "ETH", "solana": "SOL", "ripple": "XRP", "xrp": "XRP", "dogecoin": "DOGE",
         "cardano": "ADA", "binance coin": "BNB", "chainlink": "LINK", "litecoin": "LTC", "avalanche": "AVAX", "polkadot": "DOT",
         "tron": "TRX", "toncoin": "TON", "shiba": "SHIB", "polygon": "POL", "stellar": "XLM", "sui ": "SUI", "aptos": "APT",
         "near protocol": "NEAR", "uniswap": "UNI", "cosmos": "ATOM", "filecoin": "FIL", "bitcoin cash": "BCH"}
MARKET_WORDS = ("crypto market", "cryptocurrency market", "crypto exchange", "stablecoin", "federal reserve", "the fed ", "sec ", "etf",
                "inflation", "interest rate", "tariff", "regulat", "binance", "tether", "bitcoin")

def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (paper-trading research; contact: owner)", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(MAX_BYTES)

def parse_rss(text, source):
    """Items of an RSS 2.0 feed: title, link, time (ms). Items without a title or a date are skipped (no guessing)."""
    out = []
    try: root = ET.fromstring(text)
    except ET.ParseError: return out
    for it in root.iter("item"):
        title, link, date = (it.findtext(k) for k in ("title", "link", "pubDate"))
        if not title or not date: continue
        try: t = int(parsedate_to_datetime(date).timestamp() * 1000)
        except (TypeError, ValueError): continue
        out.append({"title": " ".join(title.split())[:240], "link": (link or "").strip(), "t": t, "source": source})
    return out

def parse_binance(data, kind):
    out = []
    try: cats = data["data"]["catalogs"]
    except (KeyError, TypeError): return out
    for cat in cats:
        for a in cat.get("articles") or []:
            if a.get("title") and a.get("releaseDate"):
                out.append({"title": a["title"][:240], "link": "https://www.binance.com/en/support/announcement/" + str(a.get("code", "")),
                            "t": int(a["releaseDate"]), "source": "Binance announcement", "kind": kind})
    return out

def base_of(symbol):
    """BTCUSDT -> BTC, 1000SHIBUSDT -> SHIB."""
    b = symbol[:-4] if symbol.endswith("USDT") else symbol
    return re.sub(r"^1(0{3,6})", "", b)

def tag(item, bases):
    """Add coins (list of base names), tone, importance (1 low, 2, 3 high) and market (True when it concerns the whole market)."""
    title = " " + item["title"] + " "
    low = title.lower()
    coins = {b for b in re.findall(r"\b[A-Z0-9]{2,10}\b", title) if b in bases and b not in ("USD", "USDT", "ETF", "SEC", "FED", "CEO", "NFT", "DAO", "ALL")}
    coins |= {b for w, b in NAMES.items() if w in low and b in bases}
    neg, pos = sum(w in low for w in NEGATIVE), sum(w in low for w in POSITIVE)
    kind = item.get("kind")
    if kind == "delisting": neg += 2
    tone = "negative" if neg > pos else "positive" if pos > neg else "neutral"
    imp = 3 if any(w in low for w in HIGH) and tone != "neutral" else 2 if tone != "neutral" or coins else 1
    if kind == "delisting": imp = 3
    market = not coins and any(w in low for w in MARKET_WORDS)
    return dict(item, coins=sorted(coins), tone=tone, importance=imp, market=market)

def merge(old, new, bases, now_ms, keep=KEEP):
    seen = {(x["source"], x["title"]) for x in old}
    out = list(old) + [tag(x, bases) for x in new if (x["source"], x["title"]) not in seen and x["t"] <= now_ms + 3_600_000]
    return sorted(out, key=lambda x: -x["t"])[:keep]

def for_coin(items, base, now_ms, hours=6):
    """Items that matter for one coin in the last `hours`: about the coin, or high importance and about the whole market."""
    since = now_ms - hours * 3_600_000
    return [x for x in items if x["t"] >= since and (base in x["coins"] or (x["market"] and x["importance"] >= 3))]

def verdict(items, base, side, now_ms, hours=6):
    """For the news points of the score (B10). side is 'long' or 'short'.
    bad: news against this side in the period (negative for a long, positive for a short); good: news that supports it."""
    mine = for_coin(items, base, now_ms, hours)
    against, support = ("negative", "positive") if side == "long" else ("positive", "negative")
    bad = [x for x in mine if x["tone"] == against and x["importance"] >= 2]
    good = [x for x in mine if x["tone"] == support and x["importance"] >= 2]
    return {"bad": bool(bad), "good": bool(good), "bad_items": bad[:3], "good_items": good[:3]}

def shock(items, base, side, since_ms, now_ms):
    """A new high-importance headline against an open trade (news shock). Returns the headline item or None."""
    against = "negative" if side == "long" else "positive"
    for x in for_coin(items, base, now_ms, 6):
        if x["t"] > since_ms and x["tone"] == against and x["importance"] >= 3: return x
    return None

def delisting(items, base, now_ms, days=14):
    """A Binance delisting notice for this coin in the last `days` days."""
    for x in items:
        if x.get("kind") == "delisting" and base in x["coins"] and now_ms - x["t"] <= days * 86_400_000: return x
    return None

def parse_fng(data):
    try:
        d = data["data"][0]
        return {"value": int(d["value"]), "label": d["value_classification"], "t": int(d["timestamp"]) * 1000}
    except (KeyError, IndexError, TypeError, ValueError):
        return None

def fetch_all(bases):
    """(items, errors). Every source is tried on its own, one failing never stops the others."""
    items, errors = [], []
    for name, url in FEEDS.items():
        try: items += parse_rss(_get(url), name)
        except Exception as err: errors.append(f"{name}: {err!r}")
    for cat, kind in BINANCE_CATALOGS.items():
        try: items += parse_binance(json.loads(_get(BINANCE + str(cat))), kind)
        except Exception as err: errors.append(f"Binance announcements {cat}: {err!r}")
    return items, errors

def fetch_fng():
    try: return parse_fng(json.loads(_get(FNG)))
    except Exception: return None

class News:
    """Holds the latest tagged items. update() is blocking (run it in a thread); everything else is instant."""
    def __init__(self):
        self.items, self.errors, self.updated, self.fng, self.fng_at = [], [], 0, None, 0

    def update(self, bases, now_ms=None):
        now_ms = int(time.time() * 1000) if now_ms is None else now_ms
        new, self.errors = fetch_all(bases)
        if new: self.items, self.updated = merge(self.items, new, bases, now_ms), now_ms
        if now_ms - self.fng_at > 6 * 3_600_000:
            f = fetch_fng()
            if f: self.fng, self.fng_at = f, now_ms
        return len(new)
