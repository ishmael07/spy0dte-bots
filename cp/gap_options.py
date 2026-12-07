"""Experiment 8: earnings-size gaps in 8 mega-cap stocks, traded with real options.
Lead from cp/stock_jumps.py: stocks that open more than 5% from the prior close gave back ~0.75% open->close.
Fixed before the run: event = |open / prior close - 1| > 5%, Feb 12 2024 on (option history starts there).
At 9:35 buy the nearest-to-the-money option expiring that week (Friday): FADE = put after a gap up, call after a gap down;
GO = the opposite. Sell at 15:50 (last print after 15:30). Cost 5c per side. Design < 2025-07-01 <= test.
  python3 cp/gap_options.py   -> data/cp_gap_options.json"""
import json, os, pickle, sys
from datetime import date, timedelta, datetime
from zoneinfo import ZoneInfo
import numpy as np, requests
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from alpaca import feed
H = feed.load_keys("/Users/IT/dawn-raid/.env")
ET = ZoneInfo("America/New_York")
G = pickle.load(open(os.path.join(ROOT, "data", "hist", "stock_1m.pkl"), "rb"))
ev = []
for s, by in G.items():
    days = sorted(by)
    for a, d in zip(days, days[1:]):
        if d < "2024-02-12" or len(by[d]) < 380 or len(by[a]) < 300 or 0 not in by[d] or 5 not in by[d]:
            continue
        gap = by[d][0][0] / by[a][max(by[a])][1] - 1
        if abs(gap) > 0.05:
            ev.append((s, d, gap, by[d][5][0]))
print(len(ev), "gap events")
rows = []
for s, d, gap, S in ev:
    dt = date.fromisoformat(d)
    fri = dt + timedelta(days=(4 - dt.weekday()) % 7)
    ks = sorted({round(round(S / inc) * inc + j * inc, 2) for inc in (1, 2.5, 5, 10) for j in (-1, 0, 1)}, key=lambda k: abs(k - S))
    got = {}
    for exp in (fri, fri - timedelta(days=1)):
        syms = [f"{s}{exp.strftime('%y%m%d')}{sd}{int(round(k * 1000)):08d}" for k in ks for sd in "CP"]
        r = requests.get("https://data.alpaca.markets/v1beta1/options/bars", headers=H, timeout=30,
                         params=dict(symbols=",".join(syms), timeframe="1Min", start=f"{d}T13:00:00Z", end=f"{d}T21:30:00Z", limit=10000))
        if r.ok:
            got = r.json().get("bars") or {}
        if got:
            break
    def trade(sd):
        for k in ks:
            bl = [b for sym, x in got.items() if sym[-9] == sd and int(sym[-8:]) == int(round(k * 1000)) for b in x]
            mi = lambda b: (lambda t: t.hour * 60 + t.minute - 570)(datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET))
            ent = [b for b in bl if 3 <= mi(b) <= 10]
            ext = [b for b in bl if 360 <= mi(b) <= 385]
            if ent and ext and ent[-1]["c"] >= 0.2:
                return ent[-1]["c"], ext[-1]["c"], k
        return None
    fade, go = trade("P" if gap > 0 else "C"), trade("C" if gap > 0 else "P")
    if fade and go:
        rows.append(dict(sym=s, day=d, gap=round(gap, 4), S=S, fade=fade, go=go))
json.dump(rows, open(os.path.join(ROOT, "data", "cp_gap_options.json"), "w"))
print(len(rows), "priced")
for name in ("fade", "go"):
    for p, f in (("design", lambda d: d < "2025-07-01"), ("test", lambda d: d >= "2025-07-01")):
        y = [r[name] for r in rows if f(r["day"])]
        g = np.array([100 * (b - a) - 10 for a, b, k in y]); pct = np.array([(b - 0.05) / (a + 0.05) - 1 for a, b, k in y])
        print(f"{name:5}{p:7} n {len(g):3} win {100 * (g > 0).mean():3.0f}% avg ${g.mean():+8.1f} median ${np.median(g):+7.1f} avg return {100 * pct.mean():+5.1f}% t {g.mean() / (g.std() / np.sqrt(len(g))):+.2f} avg cost ${100 * np.mean([a for a, b, k in y]):.0f}")
