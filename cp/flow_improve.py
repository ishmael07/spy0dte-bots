"""Improvement round 1 for "Sell the crowd". Questions fixed before the run; answers read on design (< 2025-07-01) first,
then checked on test (< 2026-10-09). A change is adopted only if it beats the current rule in BOTH.
  A  entry time: 11:00, 12:00, 13:00 (current), 14:00 — flow seen through T-15 min, strikes within 10 of the money
  B  strength: does a lopsided reading (|imbalance| in the top half / top third of design days) pay more than an even one?
  C  width 3 held to settlement throughout (unchanged)."""
import os, sys, pickle
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab5")); sys.path.insert(0, os.path.join(ROOT, "research"))
import hist
from structures import px
CACHE = os.path.join(ROOT, "data", "cp_flow_times.pkl")
TIMES, W = (90, 150, 210, 270), 3


def build():
    rows = []
    for d in hist.days():
        D = hist.Day(d)
        if D.end < 389:
            continue
        c = D.spy.c.to_numpy(float)
        ST = c[389]
        cum = {}
        for T in TIMES:
            k0 = round(c[T - 16])
            pr = {}
            for side in "CP":
                tot = 0.0
                for k in D.strikes(side):
                    if abs(k - k0) <= 10:
                        q = D.opt(side, k)
                        if q is not None:
                            tot += float((np.nan_to_num(q.v.to_numpy(float))[:T - 15] * np.nan_to_num(q.c.to_numpy(float))[:T - 15]).sum())
                pr[side] = tot
            imb = (pr["C"] - pr["P"]) / max(pr["C"] + pr["P"], 1)
            k = round(c[T - 1])
            for side in "CP":
                kl = k + W if side == "C" else k - W
                a, b = px(D, side, k, T), px(D, side, kl, T)
                if a is None or b is None:
                    continue
                pay = max(0, ST - k) - max(0, ST - kl) if side == "C" else max(0, k - ST) - max(0, kl - ST)
                rows.append(dict(day=d, tm=T, side=side, imb=imb, credit=a - b, g=100 * (a - b - pay), mv=c[T - 1] / c[0] - 1))
    R = pd.DataFrame(rows)
    pickle.dump(R, open(CACHE, "wb"))
    return R


R = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else build()
R["per"] = R.day.map(lambda d: "design" if d < "2025-07-01" else "test" if d < "2026-10-09" else "live")
R = R[R.side == np.where(R.imb > 0, "C", "P")].copy()
R["n2"] = R.g - 4


def line(name, x):
    s = f"{name:34}"
    for p in ("design", "test", "live"):
        y = x[x.per == p]
        if len(y) < 10:
            s += f" | {p} n {len(y):3}" + " " * 40
            continue
        mo = y.n2.groupby(y.day.str[:7]).sum()
        s += f" | {p} n {len(y):3} win {100 * (y.n2 > 0).mean():3.0f}% @2c {y.n2.mean():+6.1f} @5c {(y.g - 10).mean():+6.1f} t {y.n2.mean() / (y.n2.std(ddof=1) / np.sqrt(len(y))):+4.1f} mo+ {100 * (mo > 0).mean():3.0f}%"
    print(s)


print("A  entry time")
for T in TIMES:
    line(f"  {9 + (T + 30) // 60}:{(T + 30) % 60:02d}", R[R.tm == T])
print("B  strength of the reading at 13:00 (cut-offs from design days)")
x = R[R.tm == 210]
a = x[x.per == "design"].imb.abs()
q50, q67 = a.quantile(0.5), a.quantile(2 / 3)
print(f"   |imbalance| median {q50:.3f}, top-third cut {q67:.3f}")
line("  even (below median)", x[x.imb.abs() < q50])
line("  lopsided (above median)", x[x.imb.abs() >= q50])
line("  very lopsided (top third)", x[x.imb.abs() >= q67])
print("D  does the reading agree with the price move so far? (13:00)")
ag = np.sign(x.imb) == np.sign(x.mv)
line("  crowd is chasing the move", x[ag])
line("  crowd is betting on a reversal", x[~ag])
