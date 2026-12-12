"""Daily backup of everything the platform remembers (brief 11.2 step 8 and section 16).

Copies the databases and the owner's settings into data/backup/YYYY-MM-DD/ (Pakistan date) and keeps the last 7 days.
SQLite files are copied with SQLite's own online backup, so a copy is consistent even while the service is writing.
The candle store of the market stream is not copied: it is public data that Binance gives again."""
import os, shutil, sqlite3, time
from . import tradelog as tl

FILES = ("trades.db", "signals.db", "learning.db", "reports.db", "push.db")  # databases (push.db = notifications and the devices that get them)
PLAIN = ("settings.json", "lists.json", "notify.json", "vapid.pem")        # owner's settings and the push key (a lost key = every device must subscribe again)
KEEP_DAYS = 7

def run(data="data", now_ms=None, keep=KEEP_DAYS):
    """Make today's backup (replacing a half-written one) and remove old ones. Returns the folder and the list of files copied."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    root = os.path.join(data, "backup")
    folder = os.path.join(root, tl.day_text(tl.pkt_day(now_ms)))
    tmp = folder + ".part"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    copied = []
    for name in FILES:
        src = os.path.join(data, name)
        if not os.path.exists(src): continue
        a, b = sqlite3.connect(src, timeout=30), sqlite3.connect(os.path.join(tmp, name))
        try: a.backup(b)
        finally: a.close(); b.close()
        copied.append(name)
    for name in PLAIN:
        src = os.path.join(data, name)
        if os.path.exists(src): shutil.copy2(src, os.path.join(tmp, name)); copied.append(name)
    shutil.rmtree(folder, ignore_errors=True)
    os.replace(tmp, folder)
    days = sorted(d for d in os.listdir(root) if len(d) == 10 and d[4] == "-" and d[7] == "-")
    for old in days[:-keep] if keep > 0 else days: shutil.rmtree(os.path.join(root, old), ignore_errors=True)
    return folder, copied

def done_today(data="data", now_ms=None):
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    return os.path.isdir(os.path.join(data, "backup", tl.day_text(tl.pkt_day(now_ms))))
