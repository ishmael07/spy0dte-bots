"""Experiment 2: the defined-risk structures the 0DTE literature points to, on our real SPY 0DTE trade prints.

  H1  call-side credit spread (Almeida et al.: after 2022 the premium sits in upside variance) vs the put side vs the condor.
      Short strike ~0.4% from spot, 2 wide, entered 12:00 / 13:00 / 14:00.
  H3  narrow long ATM butterfly (the iron-fly payoff, but the most it can lose is a small debit), 1 and 2 wide.
All held to the close and settled on SPY's last price (a stand-in for cash-settled XSP; SPY itself must be closed ~15:40).
Entry prices are last trades, each leg required to have traded within 5 minutes; we do not have quotes, so the spread
is an assumption: every result is shown at 1c, 2c and 5c paid per leg. Nothing is tuned: strikes, widths and times
were fixed before the run.

  python3 research/structures.py   -> data/research_structures.json
"""
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab5"))
import hist  # noqa: E402

TIMES = {"12:00": 150, "13:00": 210, "14:00": 270}
LEGS = (0.01, 0.02, 0.05)
OTM, W = 0.004, 2


def px(D, side, k, i):
    q = D.opt(side, k)
    if q is None or np.isnan(q.c[i]) or not q.traded[max(0, i - 5):i + 1].any():
        return None
    return float(q.c[i])


def day_rows(d):
    D = hist.Day(d)
    if D.end < 389:
        return []
    c = D.spy.c.to_numpy(float)
    ST, rows = c[389], []
    for tname, i in TIMES.items():
        S = c[i]
        kc, kp, k0 = int(np.ceil(S * (1 + OTM))), int(np.floor(S * (1 - OTM))), int(round(S))
        def add(name, mid, nlegs, payoff, maxwin, credit):
            if mid is None:
                return
            r = dict(day=d, t=tname, s=name, S=round(S, 2), ST=round(ST, 2), mid=round(mid, 2))
            for leg in LEGS:
                if credit:
                    cr = mid - nlegs * leg
                    r[f"pnl{leg}"], r[f"risk{leg}"] = round(100 * (cr - payoff), 2), round(100 * (maxwin - cr), 2)
                else:
                    db = mid + nlegs * leg
                    r[f"pnl{leg}"], r[f"risk{leg}"] = round(100 * (payoff - db), 2), round(100 * db, 2)
            rows.append(r)
        a, b = px(D, "C", kc, i), px(D, "C", kc + W, i)
        e, f = px(D, "P", kp, i), px(D, "P", kp - W, i)
        cs = a - b if a is not None and b is not None else None
        ps = e - f if e is not None and f is not None else None
        lc, lp = min(max(ST - kc, 0), W), min(max(kp - ST, 0), W)
        add("call credit spread", cs, 2, lc, W, True)
        add("put credit spread", ps, 2, lp, W, True)
        add("iron condor", cs + ps if cs is not None and ps is not None else None, 4, lc + lp, W, True)
        for w in (1, 2):
            lo, mid_, hi = px(D, "C", k0 - w, i), px(D, "C", k0, i), px(D, "C", k0 + w, i)
            fly = lo - 2 * mid_ + hi if None not in (lo, mid_, hi) else None
            if fly is not None and fly <= 0:
                fly = None                                  # stale prints produced an impossible price
            add(f"long butterfly {w}-wide", fly, 4, max(w - abs(ST - k0), 0), w, False)
    return rows


def stats(x, risk):
    x, risk = np.asarray(x, float), np.asarray(risk, float)
    rng = np.random.default_rng(7)
    bs = [x[rng.integers(0, len(x), len(x))].mean() for _ in range(3000)]
    return dict(n=len(x), mean=round(float(x.mean()), 2), lo=round(float(np.percentile(bs, 2.5)), 2), hi=round(float(np.percentile(bs, 97.5)), 2),
                win=round(float((x > 0).mean()), 3), risk=round(float(risk.mean()), 1), worst=round(float(x.min()), 1), total=round(float(x.sum())))


def period(d):
    return "design" if d < "2025-07-01" else "test" if d < "2026-10-09" else "live"


if __name__ == "__main__":
    rows = [r for d in hist.days() for r in day_rows(d)]
    res = {}
    for s in sorted({r["s"] for r in rows}):
        for t in TIMES:
            for p in ("all", "design", "test", "live"):
                x = [r for r in rows if r["s"] == s and r["t"] == t and (p == "all" or period(r["day"]) == p)]
                if len(x) < 5:
                    continue
                res[f"{s}|{t}|{p}"] = {str(leg): stats([r[f"pnl{leg}"] for r in x], [r[f"risk{leg}"] for r in x]) for leg in LEGS}
            a = res.get(f"{s}|{t}|all")
            if a:
                print(f"{s:24} {t}  n {a['0.02']['n']:3}  risk ${a['0.02']['risk']:5.0f}  win {a['0.02']['win']:.0%}  " +
                      "  ".join(f"@{leg}: {a[str(leg)]['mean']:+6.1f} [{a[str(leg)]['lo']:+.1f},{a[str(leg)]['hi']:+.1f}]" for leg in LEGS) +
                      "  | 2c by period: " + " ".join(f"{p[0]}{res[f'{s}|{t}|{p}']['0.02']['mean']:+.1f}" for p in ("design", "test", "live") if f"{s}|{t}|{p}" in res))
    json.dump(dict(summary=res, rows=rows), open(os.path.join(ROOT, "data", "research_structures.json"), "w"), separators=(",", ":"))
