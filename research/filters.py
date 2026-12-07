"""Experiment 3: can a filter known before the trade improve the two plays?  (thresholds use only earlier days)

Base trade A: long 2-wide ATM butterfly at 14:00, held to the close (the same bet as Edge's range trade).
  rich     only when the 14:00 straddle is expensive vs a forecast of the remaining move (papers: Almeida / HAR)
           forecast = (60-day mean of |move 14:00->close| / morning realized vol) x today's morning realized vol
  vrp1     only when yesterday's 14:00 straddle overpaid (implied > realized)          (papers: VRP persistence)
  vrp5     only when the last 5 days overpaid on average
  calm_am  only when SPY's morning range is below its 60-day median                     (our own tweak)
  near     only when SPY sits within 0.15% of its 9:30 open at 14:00                    (our own tweak)
  exit1530 take the base trade but close at 15:30 when the day's move is in the top 10% (papers: Baltussen / Gao)
Base trade B: the Zarattini breakout bought as an ATM option (experiment 1's trades).
  cheap    only when the 9:33 straddle implies < 0.45%   (Edge's current filter)
  nr7      only after the narrowest daily range in 7 days
  first    only the first breakout of the day
  early    only breakouts at or before 11:00
"""
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab5"))
import hist  # noqa: E402
from structures import px  # noqa: E402

LEGS = (0.02, 0.05)


def period(d):
    return "design" if d < "2025-07-01" else "test" if d < "2026-10-09" else "live"


def feats():
    rows = []
    for d in hist.days():
        D = hist.Day(d)
        c = D.spy.c.to_numpy(float); h = D.spy.h.to_numpy(float); l = D.spy.l.to_numpy(float)
        r = dict(day=d, full=D.end >= 389, open=float(D.spy.o[0]), close=float(c[D.end]), hi=float(h[:D.end + 1].max()), lo=float(l[:D.end + 1].min()))
        if r["full"]:
            S, ST, k = c[270], c[389], int(round(c[270]))
            cc, pp = px(D, "C", k, 270), px(D, "P", k, 270)
            if cc is not None and pp is not None:
                r["imp"] = (cc + pp - abs(S - k)) / S                    # time value of the straddle = priced remaining move
            r.update(S=S, rem=abs(ST - S) / S, rv_am=float(np.sqrt(np.sum(np.diff(np.log(c[:271])) ** 2))),
                     am_range=float((h[:271].max() - l[:271].min()) / c[0]), dist_open=abs(S / r["open"] - 1), s1530=float(c[360]))
            lo_, mid, hi_ = px(D, "C", k - 2, 270), px(D, "C", k, 270), px(D, "C", k + 2, 270)
            if None not in (lo_, mid, hi_) and lo_ - 2 * mid + hi_ > 0:
                r["fly"], r["pay"] = lo_ - 2 * mid + hi_, max(2 - abs(ST - k), 0)
                a, b, e = px(D, "C", k - 2, 360), px(D, "C", k, 360), px(D, "C", k + 2, 360)
                r["fly1530"] = max(a - 2 * b + e, 0) if None not in (a, b, e) else None
        rows.append(r)
    F = pd.DataFrame(rows).set_index("day")
    F["prev_close"] = F.close.shift(1)
    sh = lambda s, n, f: getattr(s.shift(1).rolling(n, min_periods=max(5, n // 3)), f)()      # earlier days only
    F["fc"] = sh(F.rem / F.rv_am, 60, "mean") * F.rv_am
    F["rich"] = F.imp / F.fc
    F["rich_thr"] = F.rich.shift(1).expanding(40).quantile(2 / 3)
    over = F.imp - F.rem
    F["vrp1"], F["vrp5"] = over.shift(1), sh(over, 5, "mean")
    F["am_med"] = sh(F.am_range, 60, "median")
    F["mv1530"] = (F.s1530 / F.prev_close - 1).abs()
    F["mv_thr"] = F.mv1530.shift(1).expanding(40).quantile(0.9)
    rng = (F.hi - F.lo) / F.open
    F["nr7"] = rng.shift(1) <= rng.shift(1).rolling(7).min()
    return F


def stats(x):
    x = np.asarray([v for v in x if v is not None and not np.isnan(v)], float)
    if len(x) < 5:
        return dict(n=len(x))
    rng = np.random.default_rng(7)
    bs = [x[rng.integers(0, len(x), len(x))].mean() for _ in range(3000)]
    return dict(n=len(x), mean=round(float(x.mean()), 2), lo=round(float(np.percentile(bs, 2.5)), 2), hi=round(float(np.percentile(bs, 97.5)), 2),
                win=round(float((x > 0).mean()), 3), total=round(float(x.sum())))


def table(name, df, col, gates, res):
    for g, mask in gates.items():
        for leg in LEGS:
            for p in ("all", "design", "test", "live"):
                x = df[mask & ((df.per == p) | (p == "all"))]
                res[f"{name}|{g}|{leg}|{p}"] = stats(x[f"{col}{leg}"])
        a = {p: res[f"{name}|{g}|0.02|{p}"] for p in ("all", "design", "test", "live")}
        b = res[f"{name}|{g}|0.05|all"]
        if a["all"]["n"] >= 5:
            print(f"{name} {g:9} n {a['all']['n']:3}  2c {a['all']['mean']:+7.1f} [{a['all']['lo']:+.1f},{a['all']['hi']:+.1f}]  5c {b['mean']:+7.1f} [{b['lo']:+.1f},{b['hi']:+.1f}]  2c d/t/l: " +
                  " / ".join(f"{a[p]['mean']:+.1f} (n{a[p]['n']})" if a[p]["n"] >= 5 else f"n{a[p]['n']}" for p in ("design", "test", "live")))


if __name__ == "__main__":
    F = feats()
    res = {}
    A = F[F.fly.notna()].copy()
    A["per"] = [period(d) for d in A.index]
    for leg in LEGS:
        A[f"pnl{leg}"] = 100 * (A.pay - A.fly - 4 * leg)
        ex = A.mv1530 > A.mv_thr
        early = 100 * (A.fly1530.astype(float) - 4 * leg - A.fly - 4 * leg)
        A[f"x{leg}"] = np.where(ex & A.fly1530.notna(), early, A[f"pnl{leg}"])
    T = pd.Series(True, index=A.index)
    table("fly", A, "pnl", {"all": T, "rich": A.rich > A.rich_thr, "not_rich": A.rich <= A.rich_thr, "vrp1": A.vrp1 > 0, "vrp5": A.vrp5 > 0,
                            "calm_am": A.am_range < A.am_med, "near": A.dist_open < 0.0015, "rich+vrp5": (A.rich > A.rich_thr) & (A.vrp5 > 0)}, res)
    table("fly", A, "x", {"exit1530": T}, res)
    print("exit1530 fired on", int((A.mv1530 > A.mv_thr).sum()), "days")
    Z = json.load(open(os.path.join(ROOT, "data", "research_zarattini.json")))["days"]
    imp933 = (pd.read_pickle(os.path.join(ROOT, "lab5", "atlas.pkl")).drop_duplicates("day").set_index("day").imp933 * 100).to_dict()
    B = pd.DataFrame([dict(day=x["day"], n=n, i=t["i"], **{f"pnl{leg}": t[f"op{leg}"] for leg in LEGS}) for x in Z for n, t in enumerate(x["trades"])])
    B["per"] = B.day.map(period)
    B["imp"] = B.day.map(imp933)
    B["nr7"] = B.day.map(F.nr7.to_dict()).fillna(False).astype(bool)
    T = pd.Series(True, index=B.index)
    table("brk", B, "pnl", {"all": T, "cheap": B.imp < 0.45, "not_cheap": ~(B.imp < 0.45), "nr7": B.nr7, "first": B.n == 0, "early": B.i <= 90,
                            "cheap+first": (B.imp < 0.45) & (B.n == 0)}, res)
    json.dump(res, open(os.path.join(ROOT, "data", "research_filters.json"), "w"), separators=(",", ":"))
