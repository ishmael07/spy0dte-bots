"""Round 4: signals from the options market itself (not price), on the real 0DTE history.
Per day and decision time T (10:30, 13:00) from minutes before T only:
  imb    (call premium traded - put premium traded) / total, all strikes, since the open
  imb30  same over the last 30 minutes
  mv     SPY move from the open
  ivr    ATM straddle at T / ATM straddle at 9:35 (is the implied move holding up or collapsing)
Trade: buy the ATM call or put at T, sell 15:40. Rules fixed before the run (see RULES). Pick on design (< 2025-07-01)
with t >= 1.5 on option P&L at 2c; then look at test (< 2026-10-09) and live."""
import os, sys, pickle
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab5")); sys.path.insert(0, os.path.join(ROOT, "research"))
import hist
from structures import px

CACHE = os.path.join(ROOT, "data", "cp_flow.pkl")


def build():
    rows = []
    for d in hist.days():
        D = hist.Day(d)
        if D.end < 389:
            continue
        c = D.spy.c.to_numpy(float)
        o0 = float(D.spy.o.iloc[0])
        prem = {}
        for side in "CP":
            tot = np.zeros(390)
            for k in D.strikes(side):
                q = D.opt(side, k)
                if q is None:
                    continue
                v, p = np.nan_to_num(q.v.to_numpy(float))[:390], np.nan_to_num(q.c.to_numpy(float))[:390]
                tot[:len(v)] += v * p
            prem[side] = tot
        k5 = round(c[5])
        s0 = [px(D, s, k5, 5) for s in "CP"]
        for T in (60, 210):
            k = round(c[T - 1])
            a = {s: px(D, s, k, T) for s in "CP"}
            b = {s: px(D, s, k, 370) for s in "CP"}
            if None in a.values():
                continue
            cs, ps = prem["C"][:T].sum(), prem["P"][:T].sum()
            c3, p3 = prem["C"][T - 30:T].sum(), prem["P"][T - 30:T].sum()
            rows.append(dict(day=d, tm=T, mv=c[T - 1] / o0 - 1, imb=(cs - ps) / max(cs + ps, 1), imb30=(c3 - p3) / max(c3 + p3, 1),
                             ivr=(a["C"] + a["P"]) / (s0[0] + s0[1]) if None not in s0 else np.nan,
                             gC=100 * ((b["C"] or 0) - a["C"]), gP=100 * ((b["P"] or 0) - a["P"]), fwd=c[370] / c[T - 1] - 1))
    R = pd.DataFrame(rows)
    pickle.dump(R, open(CACHE, "wb"))
    return R


R = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else build()
if "T" in R.columns:
    R = R.rename(columns={"T": "tm"})
R["per"] = R.day.map(lambda d: "design" if d < "2025-07-01" else "test" if d < "2026-10-09" else "live")
des = R[R.per == "design"]
med = {T: dict(imb=des[des.tm == T].imb.median(), imb30=des[des.tm == T].imb30.median(), ivr=des[des.tm == T].ivr.median()) for T in (60, 210)}
sg = np.sign
RULES = {  # name -> function(row, medians) -> +1 call / -1 put / 0 none
    "flow since open: buy the heavier side": lambda r, m: sg(r.imb - m["imb"]),
    "flow since open: buy the lighter side": lambda r, m: -sg(r.imb - m["imb"]),
    "flow last 30 min: buy the heavier side": lambda r, m: sg(r.imb30 - m["imb30"]),
    "flow last 30 min: buy the lighter side": lambda r, m: -sg(r.imb30 - m["imb30"]),
    "flow agrees with price move: follow": lambda r, m: sg(r.mv) if abs(r.mv) > 0.001 and sg(r.imb - m["imb"]) == sg(r.mv) else 0,
    "flow disagrees with price move: follow flow": lambda r, m: sg(r.imb - m["imb"]) if abs(r.mv) > 0.001 and sg(r.imb - m["imb"]) != sg(r.mv) else 0,
    "flow disagrees with price move: follow price": lambda r, m: sg(r.mv) if abs(r.mv) > 0.001 and sg(r.imb - m["imb"]) != sg(r.mv) else 0,
    "implied move holding up: follow price": lambda r, m: sg(r.mv) if abs(r.mv) > 0.001 and r.ivr > m["ivr"] else 0,
    "implied move holding up: fade price": lambda r, m: -sg(r.mv) if abs(r.mv) > 0.001 and r.ivr > m["ivr"] else 0,
    "implied move collapsing: follow price": lambda r, m: sg(r.mv) if abs(r.mv) > 0.001 and r.ivr <= m["ivr"] else 0,
    "implied move collapsing: fade price": lambda r, m: -sg(r.mv) if abs(r.mv) > 0.001 and r.ivr <= m["ivr"] else 0,
}
print(len(R), "rows,", R.day.nunique(), "days,", 2 * len(RULES), "rules")
for T in (60, 210):
    for name, f in RULES.items():
        x = R[R.tm == T].copy()
        x["d"] = [f(r, med[T]) for r in x.itertuples()]
        x = x[x.d != 0]
        x["g"] = np.where(x.d > 0, x.gC, x.gP) - 4
        x["ok"] = x.d * x.fwd > 0
        line = f"{'10:30' if T == 60 else '13:00'} {name:44}"
        for p in ("design", "test", "live"):
            y = x[x.per == p]
            if len(y) < 12:
                line += f" | {p} n {len(y):3}" + " " * 33
                continue
            t = y.g.mean() / (y.g.std(ddof=1) / np.sqrt(len(y)))
            line += f" | {p} n {len(y):3} dir {100 * y.ok.mean():3.0f}% win {100 * (y.g > 0).mean():3.0f}% {y.g.mean():+6.1f} t {t:+4.1f}"
        print(line)
