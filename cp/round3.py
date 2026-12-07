"""Round 3: does a volatility regime turn momentum or reversal on? (Baltussen et al.: intraday momentum is stronger when
volatility is high / dealers are short gamma; our own lab: trend entries lean positive on cheap-option mornings.)
Regime = 20-day average daily range known before the open; tercile cut-offs from the design period only.
3 decision times x 2 directions (follow / fade the move so far) x 3 regimes = 18 rules, hold to 15:55."""
import numpy as np
import lib
ctx = lib.context()
rv = np.array([x["rng20"] for x in ctx if x and lib.period(x["day"]) == "design"])
q1, q2 = np.quantile(rv, [1 / 3, 2 / 3])
out = {}
for n in range(lib.N):
    x = ctx[n]
    if x is None or lib.END[n] < 389:
        continue
    c, o = lib.C[n], lib.O[n]
    reg = "calm" if x["rng20"] < q1 else "mid" if x["rng20"] < q2 else "wild"
    for t0 in (60, 210, 360):
        r = c[t0 - 1] / o[0] - 1
        if abs(r) < 0.001:
            continue
        ret = np.sign(r) * (o[386] / o[t0] - 1) * 1e4
        out.setdefault(f"follow at {t0}m | {reg}", []).append((x["day"], 0, 0, 0, float(ret - lib.COST_BP)))
        out.setdefault(f"fade at {t0}m | {reg}", []).append((x["day"], 0, 0, 0, float(-ret - lib.COST_BP)))
print(f"{'':28}" + "".join(f"{p:>34}" for p in ("design", "validate", "options")))
for k in sorted(out):
    row = f"{k:28}"
    for p in ("design", "validate", "options"):
        s = lib.score(out[k], p)
        row += f"  n {s['n']:4} hit {s.get('hit', 0):4.0%} {s.get('mean', 0):+6.1f}bp t {s.get('t', 0):+5.2f}" if s.get("n", 0) >= 30 else f"{'n ' + str(s['n']):>34}"
    print(row)
