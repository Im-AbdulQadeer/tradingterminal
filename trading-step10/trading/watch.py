"""Watchdog, started once a minute by the systemd timer trading-watch.timer (made by install.sh). Step 10, brief 16 (health checks, restart).

It asks the service http://127.0.0.1:8000/api/ping and restarts the service (systemctl restart trading) when
  - it gives no answer 3 checks in a row (frozen or not running),
  - its event loop has been stuck for more than 60 seconds,
  - the live price feed has been dead (90% of the coins delayed) for 15 minutes.
It restarts at most 2 times an hour, so a Binance outage cannot cause a restart loop, and it never touches trades or data:
open trades are restored by the service itself after a start. Every decision is written to data/watch.log.
"""
import json, os, subprocess, sys, time, urllib.request

URL = "http://127.0.0.1:8000/api/ping"
STATE, LOG = "data/watch.json", "data/watch.log"
GRACE_S = 300                    # a service that started less than 5 minutes ago is given time
BAD_CHECKS = 3                   # no answer this many times in a row
STUCK_S = 60
FEED_DEAD_S = 15 * 60
MAX_RESTARTS_HOUR = 2

def judge(ping):
    """(reason, feed_dead) for one answer; reason None = healthy."""
    if ping is None: return "no answer", False
    if ping.get("uptime", 0) < GRACE_S: return None, False
    if ping.get("loop_age_s", 0) > STUCK_S: return f"event loop stuck for {ping['loop_age_s']:.0f} seconds", False
    if ping.get("coins") and (ping.get("delayed") or 0) >= 0.9: return "price feed dead", True
    return None, False

def decide(state, ping, now):
    """(new_state, action, note). action is 'restart' or None; note is a line for the log (or None when everything is fine)."""
    state = {"bad": 0, "dead_since": None, "restarts": [], **(state or {})}
    state["restarts"] = [t for t in state["restarts"] if now - t < 3600]
    reason, dead = judge(ping)
    if not dead: state["dead_since"] = None
    if reason is None:
        was = state["bad"]
        state["bad"] = 0
        return state, None, (f"OK again after {was} bad check(s)" if was else None)
    if dead:
        state["dead_since"] = state["dead_since"] or now
        if now - state["dead_since"] < FEED_DEAD_S: return state, None, f"{reason} for {now - state['dead_since']:.0f} s (waiting up to {FEED_DEAD_S // 60} min)"
        reason = f"price feed dead for {(now - state['dead_since']) / 60:.0f} minutes"
    else:
        state["bad"] += 1
        if state["bad"] < BAD_CHECKS: return state, None, f"bad check {state['bad']} of {BAD_CHECKS}: {reason}"
    if len(state["restarts"]) >= MAX_RESTARTS_HOUR:
        return state, None, f"{reason}; NOT restarting: already restarted {len(state['restarts'])} times in the last hour"
    state["restarts"].append(now)
    state["bad"], state["dead_since"] = 0, None
    return state, "restart", f"RESTART: {reason}"

def load(path=None):
    path = path or STATE                       # looked up at call time, so tests can point it elsewhere
    try:
        with open(path) as f: return json.load(f)
    except (OSError, ValueError):
        return {}

def save(state, path=None):
    path = path or STATE
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f: json.dump(state, f)
    os.replace(tmp, path)

def write_log(line, now, path=None, keep=400):
    path = path or LOG
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    try:
        with open(path) as f: lines = f.read().splitlines()
    except OSError:
        lines = []
    lines = (lines + [f"{stamp} {line}"])[-keep:]
    with open(path, "w") as f: f.write("\n".join(lines) + "\n")

def fetch(url=URL, timeout=10):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r: return json.load(r)
    except Exception:
        return None

def restart():
    cmd = ["systemctl", "restart", "trading"]
    if hasattr(os, "geteuid") and os.geteuid() != 0: cmd = ["sudo", "-n"] + cmd      # the systemd timer runs as root; by hand a normal user needs sudo
    return subprocess.run(cmd, timeout=60).returncode

def main(now=None, fetcher=fetch, do_restart=restart):
    now = time.time() if now is None else now
    state, action, note = decide(load(), fetcher(), now)
    if action == "restart":
        code = do_restart()
        note += f" (systemctl exit {code})"
    if note: write_log(note, now)
    save(state)
    return action

if __name__ == "__main__":
    main()
    sys.exit(0)
