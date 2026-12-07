"""Experiment 4: four directional signals, each bought as one ATM 0DTE call/put on real prints (one trade a day).
Fixed before the run; nothing tuned.
  gao        15:30: follow the day's move since yesterday's close; out 15:44   (Gao et al. last-half-hour momentum)
  gao_big    same, only when that move is over 0.5%                           (Baltussen et al.: stronger on big-move days)
  orb15      first close outside the first 15 minutes' range, before 12:00; out when price is back through the range's middle
  vwap_ema   10:00-14:30, 5-min checks: price above VWAP and the open, 20-min EMA above 50-min EMA -> call (mirror for put);
             out when price crosses VWAP
  vwap_fade  after 11:00: price more than 2 standard deviations from VWAP -> bet on a return; out at VWAP or after 60 min
Each is also shown on cheap-option mornings only (9:33 straddle < 0.45%), Edge's filter.
"""
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab5"))
import hist  # noqa: E402
from filters import period, stats  # noqa: E402

LEGS = (0.02, 0.05)
LAST = 374


def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def signals(c, vw, prev):
    out = {}
    mv = c[359] / prev - 1
    out["gao"] = (360, 1 if mv > 0 else -1, LAST)
    if abs(mv) > 0.005:
        out["gao_big"] = out["gao"]
    hi, lo = c[:15].max(), c[:15].min()
    for i in range(15, 150):
        if c[i] > hi or c[i] < lo:
            d = 1 if c[i] > hi else -1
            j = next((j for j in range(i + 1, LAST) if d * (c[j] - (hi + lo) / 2) < 0), LAST)
            out["orb15"] = (i + 1, d, j + 1 if j < LAST else LAST)
            break
    e20, e50 = ema(c, 20), ema(c, 50)
    for i in range(29, 300, 5):
        d = 1 if (c[i] > vw[i] and c[i] > c[0] and e20[i] > e50[i]) else -1 if (c[i] < vw[i] and c[i] < c[0] and e20[i] < e50[i]) else 0
        if d:
            j = next((j for j in range(i + 5, LAST, 5) if d * (c[j] - vw[j]) < 0), LAST)
            out["vwap_ema"] = (i + 1, d, j + 1 if j < LAST else LAST)
            break
    dev = c - vw
    for i in range(90, 300):
        sd = dev[:i].std()
        if sd > 0 and abs(dev[i]) > 2 * sd:
            d = -1 if dev[i] > 0 else 1
            j = next((j for j in range(i + 1, min(i + 60, LAST)) if d * (c[j] - vw[j]) >= 0), min(i + 60, LAST))
            out["vwap_fade"] = (i + 1, d, min(j + 1, LAST))
            break
    return out


if __name__ == "__main__":
    imp = (pd.read_pickle(os.path.join(ROOT, "lab5", "atlas.pkl")).drop_duplicates("day").set_index("day").imp933 * 100).to_dict()
    rows, prev = [], None
    for d in hist.days():
        D = hist.Day(d)
        c = D.spy.c.to_numpy(float)
        if D.end >= 389 and prev:
            v = D.spy.v.to_numpy(float)
            vw = np.cumsum((D.spy.h + D.spy.l + D.spy.c).to_numpy(float) / 3 * v) / np.maximum(np.cumsum(v), 1)
            for name, (i, dr, j) in signals(c, vw, prev).items():
                k = int(round(c[i - 1]))
                q = D.opt("C" if dr > 0 else "P", k)
                if q is None or np.isnan(q.c[i]) or np.isnan(q.c[j]) or q.c[i] <= 0.05:
                    continue
                r = dict(day=d, s=name, i=i, j=j, dir=dr, k=k, o_in=float(q.c[i]), o_out=float(q.c[j]), sh=round(1e4 * dr * (c[j] / c[i] - 1), 1), cheap=bool(imp.get(d, 9) < 0.45))
                for leg in LEGS:
                    r[f"pnl{leg}"] = round(100 * (max(q.c[j] - leg, 0) - (q.c[i] + leg)), 2)
                rows.append(r)
        prev = float(c[D.end])
    T = pd.DataFrame(rows)
    T["per"] = T.day.map(period)
    res = {}
    for name in ("gao", "gao_big", "orb15", "vwap_ema", "vwap_fade"):
        for sub, m in (("all days", T.s == name), ("cheap mornings", (T.s == name) & T.cheap)):
            for p in ("all", "design", "test", "live"):
                x = T[m & ((T.per == p) | (p == "all"))]
                res[f"{name}|{sub}|{p}"] = {"0.02": stats(x["pnl0.02"]), "0.05": stats(x["pnl0.05"]), "sh": stats(x.sh), "prem": round(float(100 * x.o_in.mean()), 0) if len(x) else None}
            a = {p: res[f"{name}|{sub}|{p}"] for p in ("all", "design", "test", "live")}
            A = a["all"]
            print(f"{name:9} {sub:14} n {A['0.02']['n']:3} prem ${A['prem']:.0f} win {A['0.02']['win']:.0%} shares {A['sh']['mean']:+.1f}bp [{A['sh']['lo']:+.1f},{A['sh']['hi']:+.1f}]  opt 2c {A['0.02']['mean']:+6.1f} [{A['0.02']['lo']:+.1f},{A['0.02']['hi']:+.1f}]  5c {A['0.05']['mean']:+6.1f}  2c d/t/l " +
                  " / ".join(f"{a[p]['0.02']['mean']:+.1f}(n{a[p]['0.02']['n']})" if a[p]["0.02"]["n"] >= 5 else f"n{a[p]['0.02']['n']}" for p in ("design", "test", "live")))
    json.dump(res, open(os.path.join(ROOT, "data", "research_signals.json"), "w"), separators=(",", ":"))
