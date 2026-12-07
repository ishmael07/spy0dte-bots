"""Round 2: published high-hit-rate statistics (research_notes/calls_puts_signal_candidates.md) turned into trades.
Same fixed design as lib.py. Each rule: enter at next bar's open, exit at a price target (touch), an optional stop, or a time.
A random-direction twin of every rule (same entry time, target distance, stop distance and time exit) is the benchmark."""
import json
import numpy as np
import lib
from lib import C, O, H, L, N, END

R2 = {}


def gapfill(lo, hi, frac):
    def f(x, c, o, h, l):
        g = x["gap"]
        if not lo <= abs(g) < hi:
            return None
        d = -1 if g > 0 else 1
        return (0, d, o[0] + frac * (x["pc"] - o[0]), None, 385)
    return f


for lo, hi in ((0.001, 0.0025), (0.0025, 0.005)):
    for frac in (1.0, 0.5):
        R2[f"gap {lo}-{hi} fade to {int(frac*100)}% fill"] = gapfill(lo, hi, frac)


def gap_context(x, c, o, h, l):
    if x["prev_ret"] < 0 and (o[0] < x["pl"] or o[0] > x["ph"]):
        d = 1 if o[0] < x["pl"] else -1
        return (0, d, x["pc"], None, 385)


R2["open outside a down day's range, fade to prior close"] = gap_context


def inside_open(x, c, o, h, l):
    if not x["pl"] < o[0] < x["ph"]:
        return None
    up = o[0] > (x["ph"] + x["pl"]) / 2
    return (0, 1 if up else -1, x["ph"] if up else x["pl"], None, 385)


R2["inside open -> nearer prior-day extreme"] = inside_open


def ib_mid(stop):
    def f(x, c, o, h, l):
        hi, lo = h[:60].max(), l[:60].min()
        up = c[59] > (hi + lo) / 2
        return (59, 1 if up else -1, hi if up else lo, (lo if up else hi) if stop else None, 385)
    return f


R2["10:30 vs first-hour midpoint -> that extreme, no stop"] = ib_mid(False)
R2["10:30 vs first-hour midpoint -> that extreme, stop other side"] = ib_mid(True)


def ib_ext(ext, stop):
    def f(x, c, o, h, l):
        hi, lo = h[:60].max(), l[:60].min()
        r = hi - lo
        for k in range(12, 72):
            i = k * 5 + 4
            if c[i] > hi or c[i] < lo:
                d = 1 if c[i] > hi else -1
                return (i, d, (hi + ext * r) if d > 0 else (lo - ext * r), ((lo if d > 0 else hi) if stop == "far" else (hi + lo) / 2) if stop else None, 385)
        return None
    return f


R2["first-hour range break -> 25% extension, stop mid"] = ib_ext(0.25, "mid")
R2["first-hour range break -> 25% extension, stop far side"] = ib_ext(0.25, "far")
R2["first-hour range break -> hold to close, stop far side"] = ib_ext(50, "far")


def hourly_reversal(x, c, o, h, l):
    for k in range(1, 6):
        a, b = k * 60, k * 60 + 59
        if l[a:b + 1].min() < l[:a].min() and c[b] > o[a] and c[b] > (h[a:b + 1].max() + l[a:b + 1].min()) / 2:
            return (b, 1, None, l[a:b + 1].min(), 385)
        if h[a:b + 1].max() > h[:a].max() and c[b] < o[a] and c[b] < (h[a:b + 1].max() + l[a:b + 1].min()) / 2:
            return (b, -1, None, h[a:b + 1].max(), 385)
    return None


R2["hourly reversal bar at a new session extreme, hold to close"] = hourly_reversal
R2["fade the overnight move 9:30-10:00"] = lambda x, c, o, h, l: (0, -1 if x["gap"] > 0 else 1, None, None, 29) if abs(x["gap"]) > 0.001 else None
R2["lunch: put 11:00-12:00"] = lambda x, c, o, h, l: (89, -1, None, None, 149)
R2["lunch: call 12:00-14:00"] = lambda x, c, o, h, l: (149, 1, None, None, 269)


def last_hour_extreme(x, c, o, h, l):
    n = x["n"]
    ph, pl = H[n - 1, 330:390].max(), L[n - 1, 330:390].min()
    if pl < o[0] < ph:
        up = o[0] > (ph + pl) / 2
        return (0, 1 if up else -1, ph if up else pl, None, 119)


R2["open inside yesterday's last-hour range -> nearer extreme by 11:30"] = last_hour_extreme


def rsi30(x, c, o, h, l):
    c30 = c[29::30]
    r = lib.rsi(c30, 2)
    for k in range(2, 11):
        if r[k] < 10 or r[k] > 90:
            return (k * 30 + 29, 1 if r[k] < 10 else -1, None, None, min(k * 30 + 29 + 60, 385))


R2["RSI2 on 30-min bars <10/>90, fade for 60 min"] = rsi30


def simulate(c, o, h, l, i, d, target, stop, j):
    e = o[i + 1]
    for k in range(i + 1, j + 1):
        hit_t = target is not None and (h[k] >= target if d > 0 else l[k] <= target)
        hit_s = stop is not None and (l[k] <= stop if d > 0 else h[k] >= stop)
        if hit_s:                                   # stop first when both touch in one bar (the cautious reading)
            return d * (min(stop, o[k]) if d > 0 else max(stop, o[k])) / e - d
        if hit_t:
            return d * (max(target, o[k]) if d > 0 else min(target, o[k])) / e - d
    return d * (o[j + 1] / e - 1)


def run():
    ctx = lib.context()
    out = {k: [] for k in R2}
    twin = {k: [] for k in R2}
    rng = np.random.default_rng(7)
    for n in range(N):
        x = ctx[n]
        if x is None or END[n] < 389:
            continue
        c, o, h, l = C[n], O[n], H[n], L[n]
        for k, f in R2.items():
            t = f(x, c, o, h, l)
            if t is None:
                continue
            i, d, target, stop, j = t
            e = o[i + 1]
            if target is not None and d * (target - e) <= 0:
                continue                             # already through the target at the fill
            out[k].append((x["day"], i, d, j, float(simulate(c, o, h, l, i, d, target, stop, j) * 1e4 - lib.COST_BP)))
            d2 = int(rng.choice((-1, 1)))            # twin: same distances, coin-flip direction
            t2 = None if target is None else e + d2 * abs(target - e)
            s2 = None if stop is None else e - d2 * abs(stop - e)
            twin[k].append((x["day"], i, d2, j, float(simulate(c, o, h, l, i, d2, t2, s2, j) * 1e4 - lib.COST_BP)))
    return out, twin


if __name__ == "__main__":
    out, twin = run()
    json.dump(out, open("../data/cp_trades2.json", "w"))
    print(len(R2), "rules")
    for p in ("design", "validate"):
        print(f"\n{p.upper():56} {'n':>5} {'/mo':>5} {'hit':>5} {'coin':>5} {'mean bp':>8} {'t':>6} {'yrs+':>5} {'win':>6} {'loss':>6}")
        rows = [(k, lib.score(v, p), lib.score(twin[k], p)) for k, v in out.items()]
        for k, s, w in sorted([r for r in rows if r[1].get("n", 0) >= 30], key=lambda r: -r[1]["t"]):
            print(f"{k[:56]:56} {s['n']:5} {s['per_month']:5} {s['hit']:5.0%} {w.get('hit', 0):5.0%} {s['mean']:8.2f} {s['t']:6.2f} {s['years_pos']}/{s['years']}  {s['avg_win']:6.1f} {s['avg_loss']:6.1f}")
