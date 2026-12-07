"""Calls & puts signal search: data, rule library, scoring.

Anti-overfitting design (fixed before any result was seen):
  DESIGN    2016-01-04 .. 2021-12-31   pick rules here only
  VALIDATE  2022-01-03 .. 2024-02-09   a rule must hold here, untouched by selection
  OPTIONS   2024-02-12 ..              one run of the survivors on real 0DTE option prices (different instrument, later years)
Every rule is one trade a day at most, uses only bars up to the decision minute and earlier days, and has its
parameters written here before the run. The whole library is scored once; the count of rules tried is reported.
"""
import numpy as np

D = np.load("/Users/IT/spy0dte-backtest/data/hist/spy_long.npz", allow_pickle=False)
DAYS = [str(x) for x in D["days"]]
C, O, H, L, V, END = D["c"], D["o"], D["h"], D["l"], D["v"], D["end"].copy()
N = len(DAYS)
COST_BP = 1.0          # round-trip cost on the underlying, basis points (shares; the option test has its own costs)


def period(d):
    return "design" if d < "2022-01-01" else "validate" if d < "2024-02-12" else "options"


def context():
    """per-day values known before the open"""
    close = np.array([C[n, END[n]] for n in range(N)])
    hi = np.array([H[n, :END[n] + 1].max() for n in range(N)])
    lo = np.array([L[n, :END[n] + 1].min() for n in range(N)])
    ctx = []
    absmove = np.abs(C / O[:, :1] - 1)
    vwap = np.cumsum((H + L + C) / 3 * V, axis=1) / np.maximum(np.cumsum(V, axis=1), 1)
    for n in range(N):
        if n < 21:
            ctx.append(None)
            continue
        ctx.append(dict(n=n, day=DAYS[n], pc=close[n - 1], ph=hi[n - 1], pl=lo[n - 1], gap=O[n, 0] / close[n - 1] - 1,
                        prev_ret=close[n - 1] / close[n - 2] - 1, sma20=close[n - 20:n].mean(), sig=absmove[n - 14:n].mean(axis=0),
                        down3=bool(close[n - 1] < close[n - 2] < close[n - 3] < close[n - 4]), up3=bool(close[n - 1] > close[n - 2] > close[n - 3] > close[n - 4]),
                        wd=int(np.datetime64(DAYS[n]).astype("datetime64[D]").astype(int) + 3) % 7,      # 0 = Monday
                        first_of_month=DAYS[n][:7] != DAYS[n - 1][:7], last_of_month=n + 1 < N and DAYS[n][:7] != DAYS[n + 1][:7],
                        rng20=((hi[n - 20:n] - lo[n - 20:n]) / close[n - 20:n]).mean(), vw=vwap[n], end=int(END[n])))
    return ctx


def rsi(c, n=2):
    d = np.diff(c, prepend=c[0])
    up, dn = np.maximum(d, 0), np.maximum(-d, 0)
    a = 1 / n
    ru, rd = np.zeros_like(c), np.zeros_like(c)
    for i in range(1, len(c)):
        ru[i] = ru[i - 1] + a * (up[i] - ru[i - 1])
        rd[i] = rd[i - 1] + a * (dn[i] - rd[i - 1])
    return 100 * ru / np.maximum(ru + rd, 1e-12)


# ---------------------------------------------------------------- rules: each returns (i, dir, j) or None
# i = decision bar (fill at the next bar's open), j = exit decision bar (fill at next open, or the close)
def first_exit(c, i, j_max, cond):
    for j in range(i + 1, j_max):
        if cond(j):
            return j
    return j_max


RULES = {}


def rule(name):
    def deco(f):
        RULES[name] = f
        return f
    return deco


def _mk_time_follow(t0, t1, thr):
    def f(x, c, o, h, l):
        r = c[t0 - 1] / o[0] - 1
        return (t0 - 1, 1 if r > 0 else -1, t1) if abs(r) > thr else None
    return f


for t0, t1, thr in ((30, 388, 0.0), (30, 388, 0.003), (60, 388, 0.0), (60, 388, 0.003), (150, 388, 0.003), (210, 388, 0.005), (330, 388, 0.003), (360, 388, 0.003), (360, 388, 0.0)):
    RULES[f"follow open->{t0}m to {t1}m thr{thr}"] = _mk_time_follow(t0, t1, thr)


def _mk_gap_fade(lo_, hi_, t1):
    def f(x, c, o, h, l):
        g = x["gap"]
        if not (lo_ <= abs(g) < hi_):
            return None
        d = -1 if g > 0 else 1
        return (0, d, first_exit(c, 0, t1, lambda j: d * (c[j] - x["pc"]) >= 0))
    return f


for lo_, hi_ in ((0.001, 0.003), (0.003, 0.006), (0.006, 0.05)):
    for t1 in (90, 388):
        RULES[f"gap fade {lo_}-{hi_} until fill or {t1}m"] = _mk_gap_fade(lo_, hi_, t1)


def _mk_gap_go(lo_, t1):
    def f(x, c, o, h, l):
        g = x["gap"]
        return (0, 1 if g > 0 else -1, t1) if abs(g) >= lo_ else None
    return f


for lo_ in (0.003, 0.006):
    for t1 in (60, 388):
        RULES[f"gap go >{lo_} hold {t1}m"] = _mk_gap_go(lo_, t1)


def _mk_orb(k, mode):
    def f(x, c, o, h, l):
        hi, lo = h[:k].max(), l[:k].min()
        mid = (hi + lo) / 2
        for i in range(k, 180):
            if c[i] > hi or c[i] < lo:
                d = 1 if c[i] > hi else -1
                if mode == "follow":
                    return (i, d, first_exit(c, i, 388, lambda j: d * (c[j] - mid) < 0))
                # failed breakout: back inside within 15 min -> fade to the far side or 60 min
                for i2 in range(i + 1, min(i + 16, 300)):
                    if lo <= c[i2] <= hi:
                        far = lo if d > 0 else hi
                        return (i2, -d, first_exit(c, i2, min(i2 + 60, 388), lambda j: -d * (c[j] - far) >= 0 or d * (c[j] - (hi if d > 0 else lo)) > 0))
                return None
        return None
    return f


for k in (5, 15, 30):
    RULES[f"ORB{k} follow"] = _mk_orb(k, "follow")
    RULES[f"ORB{k} failed-break fade"] = _mk_orb(k, "fail")


def _mk_stretch_fade(t0, mult, hold):
    def f(x, c, o, h, l):
        r = c[t0 - 1] / o[0] - 1
        if abs(r) < mult * x["sig"][t0 - 1]:
            return None
        d = -1 if r > 0 else 1
        return (t0 - 1, d, first_exit(c, t0 - 1, min(t0 - 1 + hold, 388), lambda j: d * (c[j] - x["vw"][j]) >= 0))
    return f


for t0, mult, hold in ((30, 1.5, 90), (30, 2.0, 90), (60, 2.0, 120), (150, 2.0, 90), (210, 2.0, 120)):
    RULES[f"stretch fade at {t0}m >{mult}sig to VWAP/{hold}m"] = _mk_stretch_fade(t0, mult, hold)


def _mk_rsi(th, trend, hold):
    def f(x, c, o, h, l):
        c5 = c[4::5]
        r = rsi(c5, 2)
        for k in range(6, 66):                      # 10:00 .. 15:00 on 5-min closes
            i = k * 5 + 4
            up = c[i] > x["sma20"]
            if r[k] < th and (up or not trend):
                d = 1
            elif r[k] > 100 - th and (not up or not trend):
                d = -1
            else:
                continue
            j = next((kk * 5 + 4 for kk in range(k + 1, min(k + 1 + hold // 5, 77)) if (r[kk] > 50) == (d > 0)), min(i + hold, 388))
            return (i, d, j)
        return None
    return f


for th, trend, hold in ((10, True, 30), (10, False, 30), (5, True, 60), (5, False, 60)):
    RULES[f"RSI2(5m)<{th} {'with daily trend' if trend else 'any'} hold {hold}m"] = _mk_rsi(th, trend, hold)


def _mk_prior_level(hold):
    def f(x, c, o, h, l):
        for i in range(5, 330):
            if h[i] >= x["ph"] and c[i] < x["ph"] and o[0] < x["ph"]:
                return (i, -1, first_exit(c, i, min(i + hold, 388), lambda j: c[j] <= x["vw"][j] or c[j] > x["ph"] * 1.001))
            if l[i] <= x["pl"] and c[i] > x["pl"] and o[0] > x["pl"]:
                return (i, 1, first_exit(c, i, min(i + hold, 388), lambda j: c[j] >= x["vw"][j] or c[j] < x["pl"] * 0.999))
        return None
    return f


for hold in (30, 90):
    RULES[f"prior-day high/low rejection hold {hold}m"] = _mk_prior_level(hold)


def _mk_lunch_fade(thr):
    def f(x, c, o, h, l):
        r = c[149] / o[0] - 1
        return (149, -1 if r > 0 else 1, 240) if abs(r) > thr else None
    return f


for thr in (0.003, 0.006):
    RULES[f"fade the morning 12:00->13:30 if >{thr}"] = _mk_lunch_fade(thr)


def _mk_exhaust(mult):
    def f(x, c, o, h, l):
        c5 = c[4::5]
        for k in range(8, 70):
            a, b, e = c5[k] - c5[k - 1], c5[k - 1] - c5[k - 2], c5[k - 2] - c5[k - 3]
            if a * b > 0 and b * e > 0 and abs(c5[k] / c5[k - 3] - 1) > mult * x["sig"][30] / 2:
                return (k * 5 + 4, -1 if a > 0 else 1, min(k * 5 + 4 + 15, 388))
        return None
    return f


for mult in (1.0, 2.0):
    RULES[f"3-bar exhaustion fade x{mult} hold 15m"] = _mk_exhaust(mult)


def _mk_calendar(cond, t0, t1, d=1):
    def f(x, c, o, h, l):
        return (t0, d, t1) if cond(x) else None
    return f


RULES["long last 30 min every day"] = _mk_calendar(lambda x: True, 359, 388)
RULES["long last hour every day"] = _mk_calendar(lambda x: True, 329, 388)
RULES["long first 30 min every day"] = _mk_calendar(lambda x: True, 0, 30)
RULES["long open->close after a >1% down day"] = _mk_calendar(lambda x: x["prev_ret"] < -0.01, 0, 388)
RULES["long open->close after 3 down days"] = _mk_calendar(lambda x: x["down3"], 0, 388)
RULES["short open->close after 3 up days"] = _mk_calendar(lambda x: x["up3"], 0, 388, -1)
RULES["long open->close Tuesday after a down Monday"] = _mk_calendar(lambda x: x["wd"] == 1 and x["prev_ret"] < 0, 0, 388)
RULES["long open->close first day of month"] = _mk_calendar(lambda x: x["first_of_month"], 0, 388)
RULES["long open->close last day of month"] = _mk_calendar(lambda x: x["last_of_month"], 0, 388)
RULES["long open->close above 20d average"] = _mk_calendar(lambda x: x["pc"] > x["sma20"], 0, 388)
RULES["long open->10:30 after a down day"] = _mk_calendar(lambda x: x["prev_ret"] < -0.005, 0, 60)


def _trend_day(x, c, o, h, l):
    seg = c[30:270] - x["vw"][30:270]
    if (seg > 0).all():
        return (269, 1, 388)
    if (seg < 0).all():
        return (269, -1, 388)
    return None


RULES["trend day: one side of VWAP 10:00-14:00, follow to close"] = _trend_day


def run(names=None):
    """-> {rule: list of (day, i, dir, j, ret_bp)}"""
    ctx = context()
    out = {k: [] for k in (names or RULES)}
    for n in range(N):
        x = ctx[n]
        if x is None or END[n] < 389:
            continue
        c, o, h, l = C[n], O[n], H[n], L[n]
        for k in out:
            t = RULES[k](x, c, o, h, l)
            if t is None:
                continue
            i, d, j = t
            j = min(j, 388)
            if j <= i:
                continue
            ret = d * (o[j + 1] / o[i + 1] - 1) * 1e4 - COST_BP
            out[k].append((x["day"], int(i), int(d), int(j), float(ret)))
    return out


def score(tr, p):
    x = np.array([t[4] for t in tr if period(t[0]) == p])
    if len(x) < 30:
        return dict(n=len(x))
    yrs = {}
    for t in tr:
        if period(t[0]) == p:
            yrs.setdefault(t[0][:4], []).append(t[4])
    months = len({t[0][:7] for t in tr if period(t[0]) == p})
    return dict(n=len(x), per_month=round(len(x) / max(1, months), 1), hit=round(float((x > 0).mean()), 3), mean=round(float(x.mean()), 2),
                t=round(float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))), 2), years_pos=sum(1 for v in yrs.values() if np.mean(v) > 0), years=len(yrs),
                avg_win=round(float(x[x > 0].mean()), 1), avg_loss=round(float(x[x <= 0].mean()), 1))
