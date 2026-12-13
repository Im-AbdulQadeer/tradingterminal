"""Step 15 check, run on the server against the running service: the owner's AI chat.
No orders, no keys, no Binance request, nothing written: the service answers eight fixed questions from its live data (the same rules as
the other check data: this server only, never over the internet) and this script holds every number of those answers against the numbers
the other pages of the service give.

  1. All eight questions are answered (balance, open trades, last trades, all time results, signals, health, daily report, learning).
  2. The balance of each account in the answer equals /api/accounts. The number of open trades equals /api/accounts.
  3. The all time trade count and net result of each account equal the History page numbers (/api/history).
  4. The number of coins in the health answer equals /api/coins.
  5. The answers carry a time stamp of the server and no answer is empty.
(The login rules of the chat, no chat for visitors and viewers, are checked in check.sh with the web address.)
Prints RESULT: Chat OK when everything passes."""
import json, os, re, sys, time, urllib.request

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")
TOPICS = ("balance", "open", "history", "performance", "signals", "health", "reports", "learning")

def ours(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as r: return json.loads(r.read())

def rows(answer, label):
    """The values of every key / value line with this label, in the order they were written."""
    return [r[1] for b in answer["blocks"] if b["t"] == "kv" for r in b["rows"] if r[0] == label]

def per_account(answer, label):
    """{'A': value, 'B': value}: the line with this label that follows the paragraph 'Account A ...' / 'Account B ...'."""
    out, who = {}, None
    for b in answer["blocks"]:
        if b["t"] == "p" and re.match(r"Account [AB]\b", b["x"]): who = b["x"][8]
        elif b["t"] == "kv" and who:
            for r in b["rows"]:
                if r[0] == label and who not in out: out[who] = r[1]
    return out

def number(text):
    m = re.search(r"[-+]?[\d,]*\.?\d+", text)
    return float(m.group().replace(",", "")) if m else None

def run(problems, log):
    for attempt in range(3):                       # a trade that closes between the two requests is not a fault: look again
        mine = []
        got = ours("/api/chat/selftest")
        answers = got["answers"]
        if [a and a["topic"] for a in answers] != list(TOPICS):
            problems.append(f"the eight questions were understood as {[a and a['topic'] for a in answers]}")
            return
        for a in answers:
            if not a["text"].strip() or not a.get("stamp"): mine.append(f"answer '{a['title']}' is empty or has no time stamp")
        acc = ours("/api/accounts")
        balance, opened = answers[0], answers[1]
        for x in ("A", "B"):
            said = number(per_account(balance, "Balance")[x])
            if abs(said - acc[x]["balance"]) > 0.01: mine.append(f"account {x}: the chat says balance {said}, the service says {acc[x]['balance']:.2f}")
            line = next((r[1] for b in opened["blocks"] if b["t"] == "kv" for r in b["rows"] if r[0] == f"Account {x}"), None)
            count = int(line.split()[0]) if line else 0
            if count != acc[x]["open"]: mine.append(f"account {x}: the chat counts {count} open trades, the service says {acc[x]['open']}")
        perf, hist, total = answers[3], answers[2], 0
        for x in ("A", "B"):
            h = ours(f"/api/history?account={x}&limit=1")
            total += h["total"]
            if h["total"] == 0: continue
            n = int(per_account(perf, "Trades")[x].split()[0])
            net = number(per_account(perf, "Net result")[x])
            if n != h["total"]: mine.append(f"account {x}: the chat counts {n} finished trades, History says {h['total']}")
            if abs(net - h["summary"]["net"]) > 0.01: mine.append(f"account {x}: the chat says net {net}, History says {h['summary']['net']:.2f}")
        said = re.search(r"^(\d+) matching trade", hist["blocks"][0]["x"]) if hist["blocks"][0]["t"] == "p" else None
        if total and (not said or int(said.group(1)) != total): mine.append(f"the chat finds {said.group(1) if said else 'no'} finished trades, History has {total}")
        health = answers[5]
        coins = len(ours("/api/coins")["coins"])
        if int(rows(health, "Coins loaded")[0]) != coins: mine.append(f"the chat sees {rows(health, 'Coins loaded')[0]} coins, the service has {coins}")
        if not mine: break
        time.sleep(2)
    problems += mine
    if not mine:
        log(f"chat: 8 questions answered from live data; balance A {number(per_account(balance, 'Balance')['A']):.2f} and B {number(per_account(balance, 'Balance')['B']):.2f} USDT, "
            f"open trades A {acc['A']['open']} and B {acc['B']['open']}, {total} finished trades, {coins} coins, all equal to the numbers of the other pages")

def main():
    problems = []
    try: run(problems, lambda s: print("PASS " + s))
    except Exception as err: problems.append(f"{err!r}")
    for p in problems: print("FAIL " + p)
    print("RESULT: Chat OK" if not problems else "RESULT: Chat FAILED")
    return 0 if not problems else 1

if __name__ == "__main__":
    sys.exit(main())
