"""Paper trading money rules (brief sections 4, 6, 12). Pure logic, Decimal money, no orders sent."""
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR

TAKER = D("0.0005")      # Binance Regular User taker fee; maker 0.02% unused (all fills are market)
SLIPPAGE = D("0.0002")   # estimate, 0.02% against us
MMR = D("0.02")          # cautious maintenance margin rate
MAX_LEVERAGE, MIN_BUFFER, MAX_LOSS = 10, D("1.1"), D("0.30")
VOLATILE = 40            # no new trade if 24h move is above this percent
HOLD_MS = 48 * 3_600_000
ACCOUNTS = {"A": dict(start=D(1000), margin=D(10), leverage=3, max_open=30, daily_loss_pct=D("0.03")),
            "B": dict(start=D(10), margin=D(1), leverage=6, max_open=5, daily_loss_pct=D("0.03"), daily_loss_flat=D("0.5"))}  # step 32+: owner set B daily loss limit flat 0.5 USDT
# step 21 (Six Terminals settings): at most 30 open trades on A and 5 on B (the futures-10 lesson: a small account
# must not spread itself thin), and new trades stop for the rest of the Pakistan day once the day's realised loss
# reaches 3% of the balance (was a fixed 50 USDT on A and 2 USDT on B).

class Skip(Exception):
    """Trade refused; the message is the reason shown to the owner."""

def dec(x): return D(str(x))
def sign(side): return {"long": 1, "short": -1}[side]
def to_step(x, step, up=False): return (x / step).to_integral_value(ROUND_CEILING if up else ROUND_FLOOR) * step

def rules(info):
    f = {x["filterType"]: x for x in info["filters"]}
    lot = f.get("MARKET_LOT_SIZE", f["LOT_SIZE"])
    return dict(tick=dec(f["PRICE_FILTER"]["tickSize"]), step=dec(lot["stepSize"]), min_qty=dec(lot["minQty"]),
                max_qty=dec(lot["maxQty"]), min_notional=dec(f["MIN_NOTIONAL"]["notional"]))

def fill(side, bid, ask, tick, opening=True):
    """Market fill: buys pay ask plus slippage, sells get bid minus slippage."""
    buy = (side == "long") == opening
    price = dec(ask) * (1 + SLIPPAGE) if buy else dec(bid) * (1 - SLIPPAGE)
    return to_step(price, tick, up=buy)

def planned_margin(account, score):
    return D(2) if account == "B" and score >= 85 else ACCOUNTS[account]["margin"]

def big_fish_margin(account, score):
    """Step 29 final: margin by signal strength, like the Six Terminals futures-10 big-fish sizing.
    Account B: 2 / 3 / 4 / 5 USDT for score under 70 / 70s / 80s / 90+. Account A: 10 base, 12 from
    score 75, 15 from score 85. The daily loss limit and max-open rules still apply on top."""
    score = score or 0
    if account == "B":
        return D(5) if score >= 90 else D(4) if score >= 80 else D(3) if score >= 70 else D(2)
    return D(15) if score >= 85 else D(12) if score >= 75 else D(10)

def daily_loss_limit(account, balance):
    """The most an account may lose in one Pakistan day before new trades stop.
    Account A: 3% of the balance (step 21). Account B: flat 0.5 USDT (step 32+, owner decision;
    3% of 10 was only 0.30 and stopped B too early, 1.0 would be 10% of the account in a day)."""
    flat = ACCOUNTS[account].get("daily_loss_flat")
    return flat if flat is not None else dec(balance) * ACCOUNTS[account]["daily_loss_pct"]

def size(margin, leverage, price, r):
    for lev in range(leverage, MAX_LEVERAGE + 1):
        qty = min(to_step(margin * lev / price, r["step"]), r["max_qty"])
        if qty >= r["min_qty"] and qty * price >= r["min_notional"] * MIN_BUFFER:
            return qty, lev
    raise Skip("below minimum order size")

def liquidation(side, entry, qty, margin):
    s = sign(side)
    return (entry * qty - s * margin) / (qty * (1 - s * MMR))

def net_pnl(side, entry, exit_price, qty, funding=D(0)):
    return sign(side) * (exit_price - entry) * qty - (entry + exit_price) * qty * TAKER - funding

def block_reason(account, state, symbol, margin, change, delayed, spread):
    """state: balance, used_margin, open (symbols), today_pnl (PKT day), losses_in_row (this coin, today)."""
    a = ACCOUNTS[account]
    if delayed: return "data delayed"
    if change is None: return "24h change unavailable"
    if abs(change) > VOLATILE: return "24h move over 40%"
    if spread > 0.001: return "spread too wide"
    if symbol in state["open"]: return "position already open"
    if len(state["open"]) >= a["max_open"]: return "maximum open positions"
    if state["today_pnl"] <= -daily_loss_limit(account, state["balance"]): return "daily loss limit"
    if state["losses_in_row"] >= 3: return "coin cooldown after 3 losses"
    if state["balance"] - state["used_margin"] < margin * D("1.01"): return "balance too small"
    return None

def open_trade(side, bid, ask, stop, target, margin, leverage, r, now_ms):
    if stop is None or target is None: raise Skip("no stop loss or take profit")
    entry = fill(side, bid, ask, r["tick"])
    stop, target = to_step(dec(stop), r["tick"]), to_step(dec(target), r["tick"])
    s = sign(side)
    if not (s * (entry - stop) > 0 and s * (target - entry) > 0): raise Skip("stop or target on wrong side")
    qty, lev = size(margin, leverage, entry, r)
    used = qty * entry / lev
    liq = liquidation(side, entry, qty, used)
    if s * (stop - liq) <= 0: raise Skip("stop is beyond liquidation")
    worst = stop * (1 - s * SLIPPAGE)
    if -net_pnl(side, entry, worst, qty) > used * MAX_LOSS: raise Skip("loss at stop over 30% of margin")
    return dict(side=side, entry=entry, stop=stop, target=target, qty=qty, leverage=lev, margin=used,
                notional=qty * entry, liquidation=liq, opened=now_ms, funding=D(0))

def funding_paid(trade, events, until_ms):
    """events: rows of /fapi/v1/fundingRate, so each contract's real times and interval are used."""
    return sum((sign(trade["side"]) * trade["qty"] * dec(e["markPrice"]) * dec(e["fundingRate"])
                for e in events if trade["opened"] < e["fundingTime"] <= until_ms), D(0))

def exit_reason(trade, bid, ask, mark, now_ms):
    s = sign(trade["side"])
    price = dec(bid if s == 1 else ask)
    liq = liquidation(trade["side"], trade["entry"], trade["qty"], trade["margin"] - trade["funding"])
    if s * (dec(mark) - liq) <= 0: return "liquidation"
    if s * (price - trade["stop"]) <= 0: return "stop"
    if s * (price - trade["target"]) >= 0: return "target"
    if now_ms - trade["opened"] >= (trade.get("max_hold_ms") or HOLD_MS): return "time limit"   # step 21: a trade may carry its own longest hold (S10: 24 hours)
    return None

def close_trade(trade, reason, bid, ask, tick):
    if reason == "liquidation":  # whole isolated margin and the entry fee are lost
        net, price = -trade["margin"] - trade["notional"] * TAKER, None
    else:
        price = fill(trade["side"], bid, ask, tick, opening=False)
        net = net_pnl(trade["side"], trade["entry"], price, trade["qty"], trade["funding"])
    return dict(exit=price, reason=reason, net=net, roe=net / trade["margin"] * 100)
