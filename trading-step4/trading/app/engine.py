"""Paper trading money rules (brief sections 4, 6, 12). Pure logic, Decimal money, no orders sent."""
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR

TAKER = D("0.0005")      # Binance Regular User taker fee; maker 0.02% unused (all fills are market)
SLIPPAGE = D("0.0002")   # estimate, 0.02% against us
MMR = D("0.02")          # cautious maintenance margin rate
MAX_LEVERAGE, MIN_BUFFER, MAX_LOSS = 10, D("1.1"), D("0.30")
VOLATILE = 40            # no new trade if 24h move is above this percent
HOLD_MS = 48 * 3_600_000
ACCOUNTS = {"A": dict(start=D(1000), margin=D(10), leverage=3, max_open=20, daily_loss=D(50)),
            "B": dict(start=D(10), margin=D(1), leverage=6, max_open=4, daily_loss=D(2))}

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
    if state["today_pnl"] <= -a["daily_loss"]: return "daily loss limit"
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
    if now_ms - trade["opened"] >= HOLD_MS: return "time limit"
    return None

def close_trade(trade, reason, bid, ask, tick):
    if reason == "liquidation":  # whole isolated margin and the entry fee are lost
        net, price = -trade["margin"] - trade["notional"] * TAKER, None
    else:
        price = fill(trade["side"], bid, ask, tick, opening=False)
        net = net_pnl(trade["side"], trade["entry"], price, trade["qty"], trade["funding"])
    return dict(exit=price, reason=reason, net=net, roe=net / trade["margin"] * 100)
