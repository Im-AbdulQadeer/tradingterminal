"""What changed in the learning system, and a file the owner can keep (brief 11.2: "show what changed, why, and whether results improved").

  changes(versions)   for every rule version: which rule groups were added or dropped compared with the version that was active before it,
                      why the version was accepted or rejected (the note written at the time), and its numbers on the final test period.
  rules_csv(version)  every rule group of one back test with its numbers on the training, validation and final test periods.

Pure functions on what learndb.Store already holds; nothing is measured again here."""
import csv, io

def _stat(s, key):
    return "" if not s or s.get(key) is None else round(s[key], 4) if isinstance(s[key], float) else s[key]

def changes(versions):
    """versions: learndb.Store.versions(with_report=True) (any order). Returns newest first.
    A version is compared with the closest earlier version that was ever active, so a rejected version shows what it would have changed."""
    out, last = [], set()
    for v in sorted(versions, key=lambda v: v["id"]):
        cur = set(v["rules"]["approved"])
        rep = v.get("report") or {}
        out.append({"id": v["id"], "created": v["created"], "status": v["status"], "note": v.get("note"), "activated": v.get("activated"),
                    "n_approved": len(cur), "added": sorted(cur - last), "removed": sorted(last - cur), "kept": len(cur & last),
                    "test": (rep.get("sets") or {}).get("test"), "n_trades": rep.get("n_trades"), "start": rep.get("start"), "end": rep.get("end"),
                    "has_model": bool(v.get("model"))})
        if v.get("activated") is not None: last = cur
    return list(reversed(out))

HEAD = ["rule_group", "strategy", "chart", "market_condition", "coin_group", "status", "why",
        "train_trades", "train_profit_factor", "train_avg_r", "train_net_usdt",
        "validation_trades", "validation_profit_factor", "validation_avg_r", "validation_net_usdt",
        "final_test_trades", "final_test_profit_factor", "final_test_avg_r", "final_test_net_usdt"]

def rules_csv(version):
    """All rule groups of one version as CSV text. Empty body when the version has no report."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(HEAD)
    for g in ((version or {}).get("report") or {}).get("groups", []):
        row = [g["key"], g["strategy"], g["tf"], g["cond"], g["group"], g["status"], g["why"]]
        for part in ("train", "valid", "test"):
            s = g.get(part)
            row += [_stat(s, "n"), _stat(s, "pf"), _stat(s, "avg_r"), _stat(s, "net")]
        w.writerow(row)
    return out.getvalue()
