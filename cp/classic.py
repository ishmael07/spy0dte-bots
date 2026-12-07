"""Experiment 7: the classic day-trading signals, traded with real 0DTE SPY options and managed exits.

Everything below was fixed before any result was seen.

Signals (first occurrence per day, entries 9:35-14:30, 5-minute bars unless noted, fill at the next minute's option price):
  orb5 / orb15 / orb30   first 1-min close outside the opening 5/15/30-minute range -> follow
  ema_cross              first EMA9/EMA21 cross after 10:00 -> follow
  vwap_ema_trend         first bar after 10:00 with close > VWAP, EMA9 > EMA21 and close > open -> call (mirror -> put)
  vwap_reclaim           close crosses VWAP after 6+ bars on the other side -> follow the cross
  vwap_fade              1-min close 0.4%+ away from VWAP after 10:00 -> fade
  rsi_revert             RSI14 crosses back above 30 -> call, back below 70 -> put
  rsi_momo               RSI14 > 60 and above VWAP -> call, < 40 and below VWAP -> put
  open_ride5             9:35, follow the first 5 minutes (move > 0.05%)
  open_ride30            10:00, follow the first 30 minutes (move > 0.10%)
  gap_go / gap_fade      9:35, gap > 0.3% -> follow / fade it
  pd_break               first 1-min close above yesterday's high -> call, below yesterday's low -> put
Each signal is also run in the opposite direction ("anti"): if the signal has no edge the two look alike.

Structures: atm (strike = round(SPY)), itm (3 strikes in the money), spread (buy ATM, sell 5 strikes further out).
Exits:      hold (sell 15:50) | t50 (+50% / -50%) | t100 (+100% / -40%) | hour (60 minutes, -50% stop) | vwap (5-min close back through VWAP, -50% stop)
Costs:      2c and 5c per leg per side. One contract.
Periods:    design < 2025-07-01 <= test < 2026-10-09 <= live.  A combo is picked on design only (n >= 40, average at 5c > 0, t > 1.5)
            and judged on test.

  python3 cp/classic.py        -> data/cp_classic.json
"""
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab5")); sys.path.insert(0, os.path.join(ROOT, "cp"))
import hist  # noqa: E402
import lib  # noqa: E402

LAST_ENTRY, SELL = 300, 380
per = lambda d: "design" if d < "2025-07-01" else "test" if d < "2026-10-09" else "live"


def ema(x, n):
    out, a = np.empty_like(x), 2 / (n + 1)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = out[i - 1] + a * (x[i] - out[i - 1])
    return out


def rsi14(x):
    d = np.diff(x, prepend=x[0])
    up, dn, a = np.maximum(d, 0), np.maximum(-d, 0), 1 / 14
    ru, rd = np.zeros_like(x), np.zeros_like(x)
    for i in range(1, len(x)):
        ru[i] = ru[i - 1] + a * (up[i] - ru[i - 1])
        rd[i] = rd[i - 1] + a * (dn[i] - rd[i - 1])
    return 100 * ru / np.maximum(ru + rd, 1e-12)


def signals(c, h, l, v, x):
    """{name: (minute index of the decision, +1/-1)}"""
    out = {}
    vw = np.cumsum((h + l + c) / 3 * v) / np.maximum(np.cumsum(v), 1)
    c5, vw5 = c[4::5], vw[4::5]                      # 5-min closes; bar b closes at minute 5b+4
    e9, e21, rs = ema(c5, 9), ema(c5, 21), rsi14(c5)
    m = lambda b: 5 * b + 4
    for n in (5, 15, 30):
        hi, lo = h[:n].max(), l[:n].min()
        for i in range(n, LAST_ENTRY):
            if c[i] > hi or c[i] < lo:
                out[f"orb{n}"] = (i, 1 if c[i] > hi else -1)
                break
    side = np.sign(c5 - vw5)
    run = 1
    for b in range(1, len(c5)):
        if m(b) > LAST_ENTRY:
            break
        late = m(b) >= 30
        if late and "ema_cross" not in out and (e9[b] - e21[b]) * (e9[b - 1] - e21[b - 1]) < 0:
            out["ema_cross"] = (m(b), 1 if e9[b] > e21[b] else -1)
        if late and "vwap_ema_trend" not in out:
            if c5[b] > vw5[b] and e9[b] > e21[b] and c5[b] > c[0]:
                out["vwap_ema_trend"] = (m(b), 1)
            elif c5[b] < vw5[b] and e9[b] < e21[b] and c5[b] < c[0]:
                out["vwap_ema_trend"] = (m(b), -1)
        if "vwap_reclaim" not in out and side[b] != 0 and side[b] == -side[b - 1] and run >= 6:
            out["vwap_reclaim"] = (m(b), int(side[b]))
        run = run + 1 if side[b] == side[b - 1] else 1          # bars in a row on the same side of VWAP, ending at b
        if b >= 14:
            if "rsi_revert" not in out:
                if rs[b - 1] < 30 <= rs[b]:
                    out["rsi_revert"] = (m(b), 1)
                elif rs[b - 1] > 70 >= rs[b]:
                    out["rsi_revert"] = (m(b), -1)
            if "rsi_momo" not in out:
                if rs[b] > 60 and c5[b] > vw5[b]:
                    out["rsi_momo"] = (m(b), 1)
                elif rs[b] < 40 and c5[b] < vw5[b]:
                    out["rsi_momo"] = (m(b), -1)
    for i in range(30, LAST_ENTRY):
        if abs(c[i] / vw[i] - 1) >= 0.004:
            out["vwap_fade"] = (i, -1 if c[i] > vw[i] else 1)
            break
    if abs(c[4] / x["o"] - 1) > 0.0005:
        out["open_ride5"] = (4, 1 if c[4] > x["o"] else -1)
    if abs(c[29] / x["o"] - 1) > 0.001:
        out["open_ride30"] = (29, 1 if c[29] > x["o"] else -1)
    if abs(x["gap"]) > 0.003:
        out["gap_go"] = (4, 1 if x["gap"] > 0 else -1)
        out["gap_fade"] = (4, -1 if x["gap"] > 0 else 1)
    for i in range(1, LAST_ENTRY):
        if c[i] > x["ph"] or c[i] < x["pl"]:
            out["pd_break"] = (i, 1 if c[i] > x["ph"] else -1)
            break
    return out, vw


def series(D, side, k):
    q = D.opt(side, k)
    return None if q is None else (q.c.to_numpy(float), q.traded.to_numpy(bool))


def path(D, struct, d, S, i):
    """mid-price path of the position from minute i (entry) to SELL, and its number of legs; None if it cannot be priced"""
    side, k = ("C" if d > 0 else "P"), int(round(S))
    if struct == "itm":
        k -= 3 * d
    a = series(D, side, k)
    if a is None or np.isnan(a[0][i]) or not a[1][max(0, i - 5):i + 1].any():
        return None
    p, legs = a[0][i:SELL + 1].copy(), 1
    if struct == "spread":
        b = series(D, side, k + 5 * d)
        if b is None or np.isnan(b[0][i]) or not b[1][max(0, i - 15):i + 1].any():
            return None
        p, legs = p - b[0][i:SELL + 1], 2
        if p[0] < 0.05:
            return None
    if p[0] < 0.05 or np.isnan(p).any():
        return None
    return p, legs


def exits(p, i, d, c, vw):
    """{exit name: index into p where the position is sold}"""
    r, n = p / p[0] - 1, len(p) - 1
    first = lambda cond, lim=n: next((j for j in range(1, lim + 1) if cond(j)), lim)
    back = lambda j: (i + j) % 5 == 4 and (c[i + j] - vw[i + j]) * d < 0
    return dict(hold=n, t50=first(lambda j: r[j] >= .5 or r[j] <= -.5), t100=first(lambda j: r[j] >= 1 or r[j] <= -.4),
                hour=first(lambda j: r[j] <= -.5, min(60, n)), vwap=first(lambda j: r[j] <= -.5 or back(j)))


def main():
    ctx = {x["day"]: x for x in lib.context() if x}
    rows = []
    for d in hist.days():
        x = ctx.get(d)
        if x is None:
            continue
        try:
            D = hist.Day(d)
        except Exception:
            continue
        if D.end < 389:
            continue
        s = D.spy
        c, h, l, v = (s[k].to_numpy(float) for k in "chlv")
        x = dict(x, o=float(s.o.iloc[0]))
        sig, vw = signals(c, h, l, v, x)
        for name, (i, dr) in sig.items():
            i += 1                                           # act on the next minute
            for anti in (0, 1):
                dd = -dr if anti else dr
                for st in ("atm", "itm", "spread"):
                    pp = path(D, st, dd, c[i], i)
                    if pp is None:
                        continue
                    p, legs = pp
                    for ex, j in exits(p, i, dd, c, vw).items():
                        rows.append((d, name, anti, st, ex, i, round(p[0], 2), round(100 * (p[j] - p[0]), 1), legs))
    import pandas as pd
    R = pd.DataFrame(rows, columns=["day", "sig", "anti", "st", "ex", "i", "cost", "g", "legs"])
    R["per"] = R.day.map(per)
    R.to_pickle(os.path.join(ROOT, "data", "cp_classic.pkl"))
    out = []
    for (sg, an, st, ex), G in R.groupby(["sig", "anti", "st", "ex"]):
        row = dict(sig=sg, anti=int(an), st=st, ex=ex)
        for p_, y in G.groupby("per"):
            n2, n5 = y.g - 4 * y.legs, y.g - 10 * y.legs
            row[p_] = dict(n=len(y), win=round(100 * (n2 > 0).mean()), a2=round(n2.mean(), 1), a5=round(n5.mean(), 1),
                           t5=round(n5.mean() / (n5.std() / np.sqrt(len(y)) + 1e-9), 2), cost=round(100 * y.cost.mean()))
        out.append(row)
    json.dump(out, open(os.path.join(ROOT, "data", "cp_classic.json"), "w"), separators=(",", ":"))
    print(len(R), "position-exits;", R.day.nunique(), "days;", len(out), "combos")


if __name__ == "__main__":
    main()
