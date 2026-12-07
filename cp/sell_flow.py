"""Follow-up to round 4. The only consistent result there was a LOSER: buying the ATM option on the side with the heavier
premium flow (design t -3.1 at 13:00, -2.0 at 10:30; same sign in test). The mirror trade is to SELL that side with a
bought wing: an ATM credit spread, 3 wide, held to the close (cash-settled XSP stand-in: settle on SPY's last price).
Shown for the heavier-flow side, the lighter side, and for comparison a random side. Costs 2c / 5c per leg at entry."""
import os, sys, pickle
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab5")); sys.path.insert(0, os.path.join(ROOT, "research"))
import hist
from structures import px

F = pickle.load(open(os.path.join(ROOT, "data", "cp_flow.pkl"), "rb"))
if "T" in F.columns:
    F = F.rename(columns={"T": "tm"})
F["per"] = F.day.map(lambda d: "design" if d < "2025-07-01" else "test" if d < "2026-10-09" else "live")
W = int(os.environ.get("W", 3))
rows = []
for d, g in F.groupby("day"):
    D = hist.Day(d)
    c = D.spy.c.to_numpy(float)
    ST = c[389]
    for r in g.itertuples():
        k = round(c[r.tm - 1])
        for side in "CP":
            kl = k + W if side == "C" else k - W
            a, b = px(D, side, k, r.tm), px(D, side, kl, r.tm)
            if a is None or b is None:
                continue
            credit = a - b
            pay = max(0, ST - k) - max(0, ST - kl) if side == "C" else max(0, k - ST) - max(0, kl - ST)
            rows.append(dict(day=d, tm=r.tm, side=side, per=r.per, imb=r.imb, credit=credit, g=100 * (credit - pay)))
R = pd.DataFrame(rows)
med = R[R.per == "design"].groupby("tm").imb.median()
R["heavy"] = np.where(R.imb > R.tm.map(med), "C", "P")
for tm in (60, 210):
    for name, m in (("sell the heavier-flow side", R.side == R.heavy), ("sell the lighter-flow side", R.side != R.heavy), ("sell both (average)", R.side != "")):
        x = R[(R.tm == tm) & m]
        line = f"{'10:30' if tm == 60 else '13:00'} {name:27}"
        for p in ("design", "test", "live"):
            y = x[x.per == p]
            n2, n5 = y.g - 4, y.g - 10
            t = n2.mean() / (n2.std(ddof=1) / np.sqrt(len(y)))
            mo = n2.groupby(y.day.str[:7]).sum()
            line += f" | {p} n {len(y):3} win {100 * (n2 > 0).mean():3.0f}% @2c {n2.mean():+6.1f} @5c {n5.mean():+6.1f} t {t:+4.1f} mo+ {100 * (mo > 0).mean():3.0f}%"
        print(line)
x = R[(R.tm == 210) & (R.side == R.heavy)]; n2 = x.g - 4
print("13:00 heavier side: avg credit $%.0f, max loss $%.0f, avg win %+.0f, avg loss %+.0f, worst %+.0f" % (100 * x.credit.mean(), 100 * (W - x.credit.mean()), n2[n2 > 0].mean(), n2[n2 <= 0].mean(), n2.min()))
