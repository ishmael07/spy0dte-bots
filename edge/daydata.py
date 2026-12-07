"""One session -> one raw row, and raw rows -> the features the research desk tests.

The same code builds the lab history (research/days.py, from the stored 687 sessions) and each new day
(edge/daily.py, from Alpaca after the close), so old and new rows are computed identically.

A session is passed in as plain arrays on the 390-minute grid (9:30..15:59 ET):
  c, o, h, l, v   SPY minute bars, closes forward-filled
  end             last minute index with a print
  opt(side, k)    -> (close[390] forward-filled with nan before the first print, traded[390] bool) or None
  opt.prem(k0, n) -> (call, put) premium traded in minutes 0..n-1 at strikes within FLOW_NEAR of k0 (optional; flow fields need it)
"""
import math

import numpy as np

CHECKS = list(range(30, 361, 30))        # Zarattini decision times 10:00 .. 15:30
OPT_LAST = 374
FLOW_BAR, FLOW_SEEN, FLOW_W, FLOW_NEAR = 210, 195, 3, 10      # trade at 13:00 on the flow visible through 12:45 (cp/flow_lag.py)


def _px(opt, side, k, i, fresh=True):
    q = opt(side, k)
    if q is None:
        return None
    c, tr = q
    if np.isnan(c[i]) or (fresh and not tr[max(0, i - 5):i + 1].any()):
        return None
    return float(c[i])


def raw_row(d, c, o, h, l, v, end, opt, prev_close, sigma):
    """sigma: mean |close(m)/open - 1| over the 14 prior sessions (390 values) or None"""
    f = lambda x, n=5: None if x is None or x != x else round(float(x), n)
    r = dict(day=d, full=bool(end >= 389), open=f(o[0]), close=f(c[end]), hi=f(h[:end + 1].max()), lo=f(l[:end + 1].min()))
    k3 = int(round(c[3]))
    a, b = _px(opt, "C", k3, 3, False), _px(opt, "P", k3, 3, False)
    r["imp933"] = f(100 * (a + b) / c[3], 3) if a is not None and b is not None else None
    if r["full"]:
        S, ST, k = c[270], c[389], int(round(c[270]))
        cc, pp = _px(opt, "C", k, 270), _px(opt, "P", k, 270)
        r.update(S=f(S), rem=f(abs(ST - S) / S, 6), rv_am=f(math.sqrt(float(np.sum(np.diff(np.log(c[:271])) ** 2))), 6),
                 am_range=f((h[:271].max() - l[:271].min()) / c[0], 6), dist_open=f(abs(S / o[0] - 1), 6), am_ret=f(S / o[0] - 1, 6),
                 imp=f((cc + pp - abs(S - k)) / S, 6) if cc is not None and pp is not None else None)
        lo_, mid, hi_ = _px(opt, "C", k - 2, 270), cc, _px(opt, "C", k + 2, 270)
        if None not in (lo_, mid, hi_) and lo_ - 2 * mid + hi_ > 0:
            r["fly"], r["pay"] = f(lo_ - 2 * mid + hi_, 4), f(max(2 - abs(ST - k), 0), 4)
        prem = getattr(opt, "prem", None)
        if prem is not None:                         # 13:00 credit spread on the heavier-flow side, settled on the last price
            pc_, pp_ = prem(int(round(c[FLOW_SEEN - 1])), FLOW_SEEN)
            if pc_ + pp_ > 0:
                imb = (pc_ - pp_) / (pc_ + pp_)
                side, k = ("C" if imb > 0 else "P"), int(round(c[FLOW_BAR - 1]))
                kl = k + FLOW_W if side == "C" else k - FLOW_W
                a, b = _px(opt, side, k, FLOW_BAR), _px(opt, side, kl, FLOW_BAR)
                r.update(flow_imb=f(imb, 4), flow_side=side)
                if a is not None and b is not None:
                    pay = max(0, ST - k) - max(0, ST - kl) if side == "C" else max(0, k - ST) - max(0, kl - ST)
                    r["flow_gross"] = f(100 * (a - b - pay), 2)
    # first breakout of the day, bought as an ATM option (paper rule: research/zarattini.py)
    if sigma is not None and prev_close:
        vw = np.cumsum((h + l + c) / 3 * v) / np.maximum(np.cumsum(v), 1)
        pos, k, i0 = 0, None, None
        for i in CHECKS:
            if i > end:
                break
            p = c[i - 1]
            ub, lb = max(o[0], prev_close) * (1 + sigma[i - 1]), min(o[0], prev_close) * (1 - sigma[i - 1])
            if pos and ((pos > 0 and p < max(ub, vw[i - 1])) or (pos < 0 and p > min(lb, vw[i - 1]))):
                break
            if not pos and (p > ub or p < lb):
                pos, k, i0 = (1 if p > ub else -1), int(round(p)), i
        else:
            i = end + 1
        if pos:
            side = "C" if pos > 0 else "P"
            oi, oo = _px(opt, side, k, i0, False), _px(opt, side, k, min(i, OPT_LAST, end), False)
            r.update(brk_i=i0, brk_j=int(i), brk_side=side, brk_k=k, brk_in=f(oi, 4), brk_out=f(oo, 4))
    return r


def sigma_from(history):
    """history: the 14 prior sessions as (open, closes[390]) -> mean |close/open - 1| per minute"""
    return np.mean([np.abs(np.asarray(c, float) / o - 1) for o, c in history], axis=0) if len(history) >= 14 else None


def derive(raw, range_ok, rich_ok, ride_ok, flow_ok=lambda d: True):
    """raw rows (oldest first) -> feature rows. Every rolling value uses earlier days only."""
    import pandas as pd
    F = pd.DataFrame(raw).set_index("day").sort_index()
    for col in ("imp", "rem", "rv_am", "am_range", "dist_open", "am_ret", "fly", "pay", "brk_in", "brk_out", "imp933", "flow_imb", "flow_gross"):
        if col not in F:
            F[col] = np.nan
        F[col] = F[col].astype(float)
    prev_close = F.close.shift(1)
    sh = lambda s, n, fn: getattr(s.shift(1).rolling(n, min_periods=max(5, n // 3)), fn)()
    F["fc"] = sh(F.rem / F.rv_am, 60, "mean") * F.rv_am
    F["rich"] = F.imp / F.fc
    over = F.imp - F.rem
    F["vrp1"], F["vrp5"] = over.shift(1), sh(over, 5, "mean")
    F["gap"] = F.open / prev_close - 1
    F["prev_ret"] = F.close.shift(1) / F.close.shift(2) - 1
    rng = (F.hi - F.lo) / F.open
    F["prev_range"] = rng.shift(1)
    F["nr7"] = rng.shift(1) <= rng.shift(1).rolling(7).min()
    f = lambda x, n=5: None if x is None or x != x else round(float(x), n)
    out = []
    for d, r in F.iterrows():
        wd = pd.Timestamp(d).weekday()
        rg = 100 * (r.pay - r.fly) if r.fly == r.fly else None
        bg = 100 * (r.brk_out - r.brk_in) if r.brk_in == r.brk_in and r.brk_out == r.brk_out and r.brk_in > 0 else None
        out.append(dict(day=d, imp933=f(r.imp933, 3), gap=f(r.gap), abs_gap=f(abs(r.gap)), prev_ret=f(r.prev_ret), abs_prev_ret=f(abs(r.prev_ret)),
                        prev_range=f(r.prev_range), nr7=int(bool(r.nr7)), monday=int(wd == 0), friday=int(wd == 4), vrp1=f(r.vrp1, 6), vrp5=f(r.vrp5, 6),
                        rich=f(r.rich, 3), imp14=f(r.imp, 6), rv_am=f(r.rv_am, 6), am_range=f(r.am_range, 6), dist_open=f(r.dist_open, 6), am_ret=f(r.am_ret, 6),
                        range_gross=f(rg, 2), range_base=bool(rg is not None and range_ok(d, r.imp933) and rich_ok(r.rich)),
                        buy_gross=f(bg, 2), buy_base=bool(bg is not None and ride_ok(r.imp933)),
                        flow_imb=f(r.flow_imb, 4), abs_flow_imb=f(abs(r.flow_imb), 4), flow_side=r.get("flow_side") if r.flow_imb == r.flow_imb else None,
                        flow_gross=f(r.flow_gross, 2), flow_base=bool(r.flow_gross == r.flow_gross and flow_ok(d))))
    return out


def next_day_context(raw):
    """what tomorrow's engine needs from history to snapshot its features (everything known after today's close)"""
    from edge import rules
    rows = derive(raw + [dict(day="9999-12-31", open=raw[-1]["close"], close=raw[-1]["close"], hi=raw[-1]["close"], lo=raw[-1]["close"], full=False)],
                  rules.range_ok, rules.rich_ok, rules.ride_ok)
    x = rows[-1]
    return dict(after=raw[-1]["day"], prev_close=raw[-1]["close"], **{k: x[k] for k in ("prev_ret", "abs_prev_ret", "prev_range", "nr7", "vrp1", "vrp5")})
