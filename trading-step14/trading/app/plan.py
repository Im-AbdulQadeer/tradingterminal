"""Trade plan facts for the screens (step 14): leverage, liquidation price (estimate) and reward to risk of a plan.

Only reads numbers; it never opens, changes or closes anything. The liquidation formula is the one of engine.liquidation with the
position size left out: with margin m, leverage L and size q = m * L / entry it reduces to entry * (1 - s / L) / (1 - s * MMR)
(s = +1 long, -1 short), so no exchange rounding rule is needed for an estimate."""
from . import engine as e, strategies

def liquidation(side, entry, leverage):
    """Estimated liquidation price of an isolated position opened at `entry` with this leverage."""
    s = e.sign(side)
    return float(entry * (1 - s / leverage) / (1 - s * float(e.MMR)))

def decorate(item, accounts=("A", "B")):
    """Adds `leverage`, `liquidation` (both per account, only the accounts given) and `rr_net` (when missing) to a signal or a forming setup.
    Works on the dict it gets and returns it. Items without a usable entry are left as they are."""
    if not item or item.get("entry") is None or item.get("side") not in ("long", "short"): return item
    item["leverage"] = {a: e.ACCOUNTS[a]["leverage"] for a in accounts}
    item["liquidation"] = {a: liquidation(item["side"], item["entry"], e.ACCOUNTS[a]["leverage"]) for a in accounts}
    if item.get("rr_net") is None and item.get("stop") is not None and item.get("target") is not None:
        item["rr_net"] = strategies.net_rr(e.sign(item["side"]), item["entry"], item["stop"], item["target"])
    return item
