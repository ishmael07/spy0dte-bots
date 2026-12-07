"""Live check for the Flow account: Alpaca's free option bars arrive ~15 minutes late, so at 13:00 the engine only sees
flow through ~12:45, and only for strikes near the money. Does the 13:00 result survive on that view?
  imb_lag = (call - put premium traded) / total, minutes 0..194, strikes within +-10 of the 12:45 price."""
import os, sys, pickle
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab5")); sys.path.insert(0, os.path.join(ROOT, "research"))
import hist
from structures import px
W = 3
rows = []
for d in hist.days():
    D = hist.Day(d)
    if D.end < 389:
        continue
    c = D.spy.c.to_numpy(float)
    k0 = round(c[194])
    prem = {}
    for side in "CP":
        tot = 0.0
        for k in D.strikes(side):
            if abs(k - k0) > 10:
                continue
            q = D.opt(side, k)
            if q is not None:
                tot += float((np.nan_to_num(q.v.to_numpy(float))[:195] * np.nan_to_num(q.c.to_numpy(float))[:195]).sum())
        prem[side] = tot
    imb = (prem["C"] - prem["P"]) / max(prem["C"] + prem["P"], 1)
    k, ST = round(c[209]), c[389]
    for side in "CP":
        kl = k + W if side == "C" else k - W
        a, b = px(D, side, k, 210), px(D, side, kl, 210)
        if a is None or b is None:
            continue
        pay = max(0, ST - k) - max(0, ST - kl) if side == "C" else max(0, k - ST) - max(0, kl - ST)
        rows.append(dict(day=d, side=side, imb=imb, credit=a - b, g=100 * (a - b - pay)))
R = pd.DataFrame(rows)
pickle.dump(R, open(os.path.join(ROOT, "data", "cp_flow_lag.pkl"), "wb"))
R["per"] = R.day.map(lambda d: "design" if d < "2025-07-01" else "test" if d < "2026-10-09" else "live")
med = R[R.per == "design"].drop_duplicates("day").imb.median()
print("design median of lagged imbalance:", round(med, 4))
for name, thr in (("vs design median", med), ("vs zero (calls > puts)", 0.0)):
    heavy = np.where(R.imb > thr, "C", "P")
    for lab, m in (("heavier", R.side == heavy), ("lighter", R.side != heavy)):
        line = f"{name:24} sell {lab}"
        for p in ("design", "test", "live"):
            y = R[m & (R.per == p)]; n2 = y.g - 4
            mo = n2.groupby(y.day.str[:7]).sum()
            line += f" | {p} n {len(y):3} win {100 * (n2 > 0).mean():3.0f}% @2c {n2.mean():+6.1f} @5c {(y.g - 10).mean():+6.1f} t {n2.mean() / (n2.std(ddof=1) / np.sqrt(len(y))):+4.1f} mo+ {100 * (mo > 0).mean():3.0f}%"
        print(line)
