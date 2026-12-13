"""Live news to read (step 16): coin news beside the analysis on the coin page, and a market-wide breaking feed on the Research page.

Free RSS feeds only: no key, no account, no paid service. Every feed is read the way its owner allows (a public RSS address, one request
every two minutes, a "not changed" answer is honoured, a feed that fails is only marked as failed and never stops the others).
CoinDesk is not used: its feed answers automatic readers with a rate-limit page.

THIS MODULE IS FOR READING ONLY. The signal engine, the score, the broker, the learning and the reports never import it and never look at
it (tests/test_livenews.py proves that by reading their source). A headline shown here can not open, change or close a trade and can not
move a score point. The older news of step 6 (app/news.py, which the score reads) is separate and unchanged.

A headline is a text to show, never an instruction: tags are stripped, links must be http(s), and the page writes it as plain text.
A headline counts as "about a coin" only when its TITLE names the coin: the ticker in capital letters (SOL, $SOL) or the coin's full name
(Solana). Words that are also everyday words (AI, ALL, ONE, TRUMP ...) count only as a $cashtag or by the full name."""
import asyncio, html, logging, re, time, urllib.error, urllib.request, xml.etree.ElementTree as ET, zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from . import news as newsmod

log = logging.getLogger("uvicorn.error")

FEEDS = {
    "Cointelegraph": "https://cointelegraph.com/rss",
    "Decrypt": "https://decrypt.co/feed",
    "The Block": "https://www.theblock.co/rss.xml",
    "Bitcoin Magazine": "https://bitcoinmagazine.com/.rss/full/",
    "CryptoSlate": "https://cryptoslate.com/feed/",
    "CryptoPotato": "https://cryptopotato.com/feed/",
    "U.Today": "https://u.today/rss",
    "The Daily Hodl": "https://dailyhodl.com/feed/",
    "Bitcoinist": "https://bitcoinist.com/feed/",
    "NewsBTC": "https://www.newsbtc.com/feed/",
    "Crypto Briefing": "https://cryptobriefing.com/feed/",
    "BeInCrypto": "https://beincrypto.com/feed/",
    "AMBCrypto": "https://ambcrypto.com/feed/",
}
EVERY = 120                      # seconds between two reads of all feeds
MAX_BYTES = 2_500_000            # one feed, as received
MAX_UNZIPPED = 6_000_000         # one feed, after unpacking
KEEP = 400                       # newest items kept in memory
RETAIN_MS = 72 * 3_600_000       # older items are dropped
FRESH_MS = 30 * 60_000           # "just in" mark on the breaking feed
FUTURE_MS = 10 * 60_000          # a date further ahead than this is a wrong date: skipped
COIN_HOURS = 72
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
PKT = timezone(timedelta(hours=5))          # Pakistan time has no summer time change

# ---------------------------------------------------------------- time

def pkt(ms):
    """'14 Dec 2026, 21:05:09 PKT' (Pakistan time) for a time in milliseconds."""
    d = datetime.fromtimestamp(ms / 1000, PKT)
    return f"{d.day:02d} {MONTHS[d.month - 1]} {d.year}, {d:%H:%M:%S} PKT"

def ago(ms, now_ms):
    s = max(0, (now_ms - ms) // 1000)
    if s < 60: return "just now"
    if s < 3600: return f"{s // 60} min ago"
    if s < 86400: return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"

# ---------------------------------------------------------------- which coin a headline is about

NAMES = {"bitcoin cash": "BCH", "bitcoin": "BTC", "ethereum classic": "ETC", "ethereum": "ETH", "ether": "ETH", "solana": "SOL",
         "ripple": "XRP", "dogecoin": "DOGE", "cardano": "ADA", "binance coin": "BNB", "bnb chain": "BNB", "chainlink": "LINK",
         "litecoin": "LTC", "avalanche": "AVAX", "polkadot": "DOT", "toncoin": "TON", "the open network": "TON", "shiba inu": "SHIB",
         "polygon": "POL", "stellar": "XLM", "aptos": "APT", "near protocol": "NEAR", "uniswap": "UNI", "cosmos": "ATOM",
         "filecoin": "FIL", "hedera": "HBAR", "internet computer": "ICP", "arbitrum": "ARB", "pepe": "PEPE", "bonk": "BONK",
         "floki": "FLOKI", "injective": "INJ", "celestia": "TIA", "aave": "AAVE", "monero": "XMR", "zcash": "ZEC", "algorand": "ALGO",
         "tezos": "XTZ", "vechain": "VET", "pendle": "PENDLE", "ethena": "ENA", "worldcoin": "WLD", "hyperliquid": "HYPE",
         "pi network": "PI", "dogwifhat": "WIF", "starknet": "STRK", "pancakeswap": "CAKE", "lido dao": "LDO", "curve dao": "CRV",
         "decentraland": "MANA", "the sandbox": "SAND", "axie infinity": "AXS", "apecoin": "APE", "fetch.ai": "FET", "bittensor": "TAO",
         "ondo finance": "ONDO", "kaspa": "KAS", "trump coin": "TRUMP", "official trump": "TRUMP", "trump meme": "TRUMP", "tron": "TRX"}
NAME_RE = re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(n) for n in sorted(NAMES, key=len, reverse=True)) + r")(?![a-z0-9])", re.I)
TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])(\$?)([A-Z0-9]{2,10})(?![A-Za-z0-9])")
NOT_COINS = frozenset("USD USDT USDC ETF ETFS SEC FED CEO CFO CTO NFT NFTS DAO CPI GDP IPO ATH DEX CEX API US UK EU UAE CFTC DOJ IRS FBI FOMC NYSE ICO KYC AML "
                      "FUD DCA RWA TVL DEFI WEB3 FAQ AMA NEW OK TOP LIVE BREAKING UPDATE WATCH VIDEO PRICE NEWS TLDR".split())
WORDS = frozenset("AI ALL ONE OPEN TRUMP GAS SUN FUN ACT TIME BEAT SKY CAT BOB PEOPLE PUMP".split())     # also everyday words: cashtag or full name only
GOVERNMENT = re.compile(r"government|department|federal|\bagency\b|\bmusk\b|spending cuts|\bcuts\b", re.I)

def coins_in(title, bases):
    """The coins (base names, a subset of `bases`) that the TITLE of a headline is about."""
    found = set()
    letters = [c for c in title if c.isalpha()]
    shouting = bool(letters) and not any(c.islower() for c in letters)       # a headline in capitals only: tickers can not be told from words
    low = title.lower()
    for m in NAME_RE.finditer(title):
        found.add(NAMES[m.group(1).lower()])
    for cash, tok in TOKEN_RE.findall(title):
        if not any(c.isalpha() for c in tok) or tok in NOT_COINS: continue
        if cash or (not shouting and tok not in WORDS): found.add(tok)
    if "DOGE" in found and "dogecoin" not in low and GOVERNMENT.search(title): found.discard("DOGE")      # the US "DOGE" department
    return {b for b in found if b in bases}

def mentions(title, base):
    return base in coins_in(title, {base})

# ---------------------------------------------------------------- reading one feed

def clean(text):
    """A headline as plain text: tags removed, entities decoded, spaces folded."""
    text = html.unescape(html.unescape(text or ""))
    return " ".join(re.sub(r"<[^>]*>", " ", text).split())

def parse_time(date):
    if not date: return None
    try: return int(parsedate_to_datetime(date).timestamp() * 1000)
    except (TypeError, ValueError, IndexError): pass
    try: return int(datetime.fromisoformat(date.strip().replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError: return None

def parse_feed(body, source):
    """Items of an RSS 2.0 feed: title, link, time (ms). No title, no usable date or a link that is not http(s) = skipped (nothing is guessed).
    A document that declares entities or a document type is refused (it is not a news feed, and such files can be used to hurt a reader)."""
    head = body[:4096].decode("utf-8", "ignore") if isinstance(body, bytes) else body[:4096]
    if re.search(r"<!(DOCTYPE|ENTITY)", head, re.I): return []
    try: root = ET.fromstring(body)
    except ET.ParseError: return []
    out = []
    for it in root.iter("item"):
        node = it.find("title")
        title = clean("".join(node.itertext()) if node is not None else "")
        link = (it.findtext("link") or "").strip()
        t = parse_time(it.findtext("pubDate")) or parse_time(it.findtext("{http://purl.org/dc/elements/1.1/}date"))
        if not title or t is None: continue
        out.append({"title": title[:240], "link": link if re.match(r"https?://", link) else "", "t": t, "source": source})
    return out

def fetch_feed(url, etag=None, modified=None, timeout=15):
    """(status, body, etag, last-modified). status 304 = not changed (body None). Raises on any other problem."""
    head = {"User-Agent": "Mozilla/5.0 (paper-trading research; contact: owner)", "Accept": "application/rss+xml, application/xml, text/xml, */*",
            "Accept-Encoding": "gzip"}
    if etag: head["If-None-Match"] = etag
    if modified: head["If-Modified-Since"] = modified
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=timeout) as r:
            body = r.read(MAX_BYTES)
            if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                body = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(body, MAX_UNZIPPED)
            return r.status, body, r.headers.get("ETag"), r.headers.get("Last-Modified")
    except urllib.error.HTTPError as err:
        if err.code == 304: return 304, None, etag, modified
        raise

# ---------------------------------------------------------------- the store

def norm(title):
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()

def tone(title):
    """A rough keyword mark (positive / negative / neutral) shown beside a headline. It is a label for the reader only."""
    low = " " + title.lower() + " "
    neg, pos = sum(w in low for w in newsmod.NEGATIVE), sum(w in low for w in newsmod.POSITIVE)
    return "negative" if neg > pos else "positive" if pos > neg else "neutral"

class Store:
    """The newest headlines of all feeds. refresh() is blocking (run it in a thread); everything else is instant."""
    def __init__(self, feeds=None, fetcher=None):
        self.feeds = dict(FEEDS if feeds is None else feeds)
        self.fetcher = fetcher or fetch_feed
        self.items, self.updated = [], 0
        self.state = {name: {"ok": None, "items": 0, "error": None, "at": 0, "last_ok": 0} for name in self.feeds}
        self.cache = {}                                  # name -> (etag, last-modified)

    def _read(self, name):
        etag, modified = self.cache.get(name, (None, None))
        try:
            status, body, etag, modified = self.fetcher(self.feeds[name], etag, modified)
            if status == 304: return name, None, None
            items = parse_feed(body, name)
            if not items: return name, None, "no readable items"
            self.cache[name] = (etag, modified)
            return name, items, None
        except Exception as err:
            return name, None, f"{type(err).__name__}: {err}"[:160]

    def refresh(self, bases, now_ms=None):
        """Read every feed once. Returns the number of new headlines. One failing feed never stops the others."""
        now_ms = int(time.time() * 1000) if now_ms is None else now_ms
        with ThreadPoolExecutor(max_workers=5) as pool: got = list(pool.map(self._read, list(self.feeds)))
        old = [x for x in self.items if x["t"] >= now_ms - RETAIN_MS]
        seen = {norm(x["title"]) for x in old} | {x["link"] for x in old if x["link"]}
        fresh, any_ok = [], False
        for name, items, err in got:
            st = self.state[name]
            st.update(at=now_ms, error=err, ok=err is None)
            if err is None:
                any_ok = True
                st["last_ok"] = now_ms
                if items is not None: st["items"] = len(items)
            for x in items or []:
                key = norm(x["title"])
                if x["t"] > now_ms + FUTURE_MS or x["t"] < now_ms - RETAIN_MS or key in seen or (x["link"] and x["link"] in seen): continue
                seen.add(key)
                if x["link"]: seen.add(x["link"])
                fresh.append(dict(x, coins=sorted(coins_in(x["title"], bases)), tone=tone(x["title"])))
        self.items = sorted(old + fresh, key=lambda x: (-x["t"], x["source"], x["title"]))[:KEEP]
        if any_ok: self.updated = now_ms
        return len(fresh)

    def shown(self, x, now_ms):
        return {"title": x["title"], "link": x["link"], "source": x["source"], "t": x["t"], "pkt": pkt(x["t"]), "ago": ago(x["t"], now_ms),
                "tone": x["tone"], "coins": x["coins"], "fresh": now_ms - x["t"] <= FRESH_MS}

    def coin(self, base, now_ms, hours=COIN_HOURS, limit=12):
        """Only the headlines whose title is about this coin, newest first."""
        since = now_ms - hours * 3_600_000
        mine = [x for x in self.items if x["t"] >= since and mentions(x["title"], base)]
        mine.sort(key=lambda x: (-x["t"], x["source"], x["title"]))
        return [self.shown(x, now_ms) for x in mine[:limit]]

    def breaking(self, now_ms, limit=40):
        """The newest headlines of the whole market, newest first."""
        rows = sorted(self.items, key=lambda x: (-x["t"], x["source"], x["title"]))
        return [self.shown(x, now_ms) for x in rows[:limit]]

    def sources(self):
        return [{"name": n, "ok": s["ok"], "items": s["items"], "error": s["error"], "last_ok": s["last_ok"] and pkt(s["last_ok"])}
                for n, s in self.state.items()]

async def loop(store, bases, every=EVERY):
    """Read the feeds every `every` seconds. `bases` is a function that gives the coin names the platform follows."""
    while True:
        try:
            n = await asyncio.to_thread(store.refresh, bases())
            if n: log.info("live news: %d new headlines", n)
        except asyncio.CancelledError: raise
        except Exception: log.exception("live news")
        await asyncio.sleep(every)
