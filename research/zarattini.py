"""Experiment: "Beat the Market" (Zarattini, Aziz, Barbon 2024) replicated as published, then with 0DTE options.

Paper rule (their Curr.Band + VWAP variant, VM = 1, 14-day lookback):
  sigma[m] = mean over the 14 prior sessions of |price(m) / open - 1|
  UB = max(open, prev close) * (1 + sigma[m]);  LB = min(open, prev close) * (1 - sigma[m])
  checks at 10:00, 10:30 ... 15:30: flat and price > UB -> long; price < LB -> short;
  long exits when price < max(UB, VWAP); short exits when price > min(LB, VWAP); flat at the close.
Two books from the SAME signals:
  shares  - the paper's own instrument (unlevered, 100% of capital, $0.0045/share cost) = the baseline
  options - buy 1 ATM 0DTE call (long) / put (short) at the signal, sell at the paper's exit, last exit 15:44
Assumptions the paper leaves open: price(m) = close of the bar before m; share fills at the next bar's open.
Option prices are real last trades on the minute grid, +-SLIP per side. Nothing here was tuned on our data.

  python3 research/zarattini.py     -> data/research_zarattini.json
"""
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab5"))
import hist  # noqa: E402

CHECKS = list(range(30, 361, 30))      # 10:00 .. 15:30
SLIPS = (0.02, 0.05)
SHARE_COST = 0.0045
OPT_LAST = 374                         # 15:44, before the broker's 0DTE cut-off


def run():
    s = hist.spy_all()
    alld = sorted(s.day.unique())
    have = set(hist.days())
    px = {}                             # day -> (open, closes[390], vwap[390], end)
    for d in alld:
        try:
            D = hist.Day(d) if d in have else None
        except Exception:
            D = None
        g = s[s.day == d].set_index("hm").reindex(hist.GRID)
        if g.c.notna().sum() < 300 and not (D and D.end < 300):
            continue
        c = g.c.ffill().bfill().to_numpy(float)
        o = g.o.fillna(g.c).ffill().bfill().to_numpy(float)
        h, l = g.h.fillna(g.c).ffill().bfill().to_numpy(float), g.l.fillna(g.c).ffill().bfill().to_numpy(float)
        v = g.v.fillna(0).to_numpy(float)
        vw = np.cumsum((h + l + c) / 3 * v) / np.maximum(np.cumsum(v), 1)
        end = int(np.nonzero(v > 0)[0][-1])
        px[d] = (o[0], c, vw, end, o, D)
    ds = sorted(px)
    out = []
    for n, d in enumerate(ds):
        if n < 14 or d not in have:
            continue
        O, c, vw, end, o, D = px[d]
        prev = px[ds[n - 1]][1][px[ds[n - 1]][3]]
        sig = np.mean([np.abs(px[x][1] / px[x][0] - 1) for x in ds[n - 14:n]], axis=0)
        pos, tr, cur = 0, [], None

        def close(i, why):
            nonlocal pos, cur
            cur.update(j=i, s_out=float(o[min(i, 389)] if i <= end else c[end]), why=why)
            q = D.opt("C" if pos > 0 else "P", cur["k"])
            jo = min(i, OPT_LAST, end)
            cur["o_out"] = float(q.c[jo]) if q is not None and not np.isnan(q.c[jo]) else None
            tr.append(cur)
            pos, cur = 0, None

        for i in CHECKS:
            if i > end:
                break
            p = c[i - 1]
            ub, lb = max(O, prev) * (1 + sig[i - 1]), min(O, prev) * (1 - sig[i - 1])
            if pos > 0 and p < max(ub, vw[i - 1]):
                close(i, "stop")
            elif pos < 0 and p > min(lb, vw[i - 1]):
                close(i, "stop")
            if pos == 0 and (p > ub or p < lb):
                pos = 1 if p > ub else -1
                k = int(round(p))
                q = D.opt("C" if pos > 0 else "P", k)
                oi = float(q.c[i]) if q is not None and not np.isnan(q.c[i]) else None
                cur = dict(i=i, dir=pos, k=k, s_in=float(o[i]), o_in=oi)
        if pos:
            close(end + 1, "close")
        for t in tr:
            t["sh"] = round(t["dir"] * (t["s_out"] - t["s_in"]) - 2 * SHARE_COST, 4)          # $ per share
            t["sh_ret"] = t["sh"] / t["s_in"]
            ok = t["o_in"] is not None and t["o_out"] is not None and t["o_in"] > 0.05
            for sl in SLIPS:
                t[f"op{sl}"] = round(100 * (max(t["o_out"] - sl, 0) - (t["o_in"] + sl)), 2) if ok else None
        out.append(dict(day=d, trades=tr))
    return out


def stats(x):
    x = np.asarray(x, float)
    if not len(x):
        return dict(n=0)
    rng = np.random.default_rng(7)
    bs = [x[rng.integers(0, len(x), len(x))].mean() for _ in range(4000)]
    return dict(n=len(x), mean=round(float(x.mean()), 3), sum=round(float(x.sum()), 1), win=round(float((x > 0).mean()), 3),
                lo=round(float(np.percentile(bs, 2.5)), 3), hi=round(float(np.percentile(bs, 97.5)), 3),
                t=round(float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))), 2) if len(x) > 2 and x.std() > 0 else None)


def period(d):
    return "design" if d < "2025-07-01" else "test" if d < "2026-10-09" else "live"


if __name__ == "__main__":
    days = run()
    res = {}
    for name, f in (("all", lambda d: True), ("design", lambda d: period(d) == "design"), ("test", lambda d: period(d) == "test"), ("live", lambda d: period(d) == "live")):
        sel = [x for x in days if f(x["day"])]
        sh = [sum(t["sh_ret"] for t in x["trades"]) for x in sel]                       # daily return, unlevered shares
        row = dict(days=len(sel), shares_daily=stats(np.array(sh) * 1e4))               # in basis points per day
        row["shares_total_pct"] = round(100 * (np.prod(1 + np.array(sh)) - 1), 1)
        row["shares_sharpe"] = round(float(np.mean(sh) / np.std(sh, ddof=1) * np.sqrt(252)), 2)
        for sl in SLIPS:
            dd = [sum(t[f"op{sl}"] for t in x["trades"] if t[f"op{sl}"] is not None) for x in sel if x["trades"]]
            row[f"opt_daily_{sl}"] = stats(dd)
            row[f"opt_trade_{sl}"] = stats([t[f"op{sl}"] for x in sel for t in x["trades"] if t[f"op{sl}"] is not None])
        row["premium"] = stats([100 * t["o_in"] for x in sel for t in x["trades"] if t["op0.02"] is not None])
        row["no_quote"] = sum(1 for x in sel for t in x["trades"] if t["op0.02"] is None)
        res[name] = row
        print(f"{name:6} days {row['days']:3}  shares {row['shares_total_pct']:+6.1f}% sharpe {row['shares_sharpe']:+.2f} "
              f"({row['shares_daily']['mean']:+.1f}bp/day, CI {row['shares_daily']['lo']:+.1f}..{row['shares_daily']['hi']:+.1f})  |  "
              + "  ".join(f"opt@{sl}: {row[f'opt_trade_{sl}']['n']} trades ${row[f'opt_trade_{sl}']['mean']:+.1f}/trade CI {row[f'opt_trade_{sl}']['lo']:+.1f}..{row[f'opt_trade_{sl}']['hi']:+.1f} win {row[f'opt_trade_{sl}']['win']:.0%} total ${row[f'opt_daily_{sl}']['sum']:+,.0f}" for sl in SLIPS)
              + f"  avg premium ${row['premium']['mean']:.0f}  no-quote {row['no_quote']}")
    by = {}
    for x in days:
        y = by.setdefault(x["day"][:4], [])
        y.append(sum(t["sh_ret"] for t in x["trades"]))
    print("shares by year:", {y: f"{100 * (np.prod(1 + np.array(v)) - 1):+.1f}%" for y, v in by.items()})
    json.dump(dict(summary=res, days=days), open(os.path.join(ROOT, "data", "research_zarattini.json"), "w"), separators=(",", ":"))
