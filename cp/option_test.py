"""The one hint from rounds 1-3, on real 0DTE option prices: on high-volatility days, follow the morning move.
Fixed before the run: regime = 20-day average daily range in the top third (cut-off from 2016-2021 only);
at 10:30 or 13:00, if SPY is more than 0.1% from its open, buy the ATM call (up) or put (down); sell at 15:40.
Costs 2c and 5c per side. Also the same trade on all days and in the other regimes, for comparison. No other variants."""
import os, sys
import numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab5")); sys.path.insert(0, os.path.join(ROOT, "research")); sys.path.insert(0, os.path.join(ROOT, "cp"))
import hist, lib
from structures import px

ctx = {x["day"]: x for x in lib.context() if x}
rv = np.array([x["rng20"] for x in ctx.values() if x["day"] < "2022-01-01"])
q1, q2 = np.quantile(rv, [1 / 3, 2 / 3])
per = lambda d: "design" if d < "2025-07-01" else "test" if d < "2026-10-09" else "live"
rows = []
for d in hist.days():
    x = ctx.get(d)
    if x is None:
        continue
    try:
        D = hist.Day(d)
    except Exception:
        continue
    c = D.c if hasattr(D, "c") else None
    n = lib.DAYS.index(d)
    c, o = lib.C[n], lib.O[n]
    if lib.END[n] < 389:
        continue
    reg = "calm" if x["rng20"] < q1 else "mid" if x["rng20"] < q2 else "wild"
    for t0 in (60, 210):
        r = c[t0 - 1] / o[0] - 1
        if abs(r) < 0.001:
            continue
        side = "C" if r > 0 else "P"
        k = round(c[t0 - 1])
        a, b = px(D, side, k, t0), px(D, side, k, 370)
        if a is None or b is None:
            b = b if b is not None else (0.0 if a is not None else None)
            if a is None or b is None:
                continue
        rows.append(dict(day=d, t=t0, reg=reg, per=per(d), buy=a, g=100 * (b - a)))
import pandas as pd
R = pd.DataFrame(rows)
print(len(R), "trades;", R.day.nunique(), "days; regime cut-offs", round(q1 * 100, 2), round(q2 * 100, 2), "% daily range")
for t0 in (60, 210):
    for reg in ("wild", "mid", "calm", "all"):
        x = R[(R.t == t0) & ((R.reg == reg) | (reg == "all"))]
        line = f"{'10:30' if t0 == 60 else '13:00'} {reg:5}"
        for p in ("design", "test", "live"):
            y = x[x.per == p]
            if len(y) < 15:
                line += f" | {p} n {len(y):3}" + " " * 44
                continue
            n2 = y.g - 4
            line += f" | {p} n {len(y):3} win {100 * (n2 > 0).mean():3.0f}% avg@2c {n2.mean():+6.1f} @5c {(y.g - 10).mean():+6.1f} cost ${100 * y.buy.mean():4.0f}"
        print(line)
