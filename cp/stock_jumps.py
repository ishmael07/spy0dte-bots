"""Arav's setting: single stocks on their own news. Does a stock keep going after a sudden jump during market hours?
Fixed before the run: one-minute move > 0.5% (and > 1%), 9:35-15:25, at most one per 30 min per stock; follow from the
next minute's open for 5 / 15 / 30 / 60 minutes; 3 bp cost. Design 2022-2023, test 2024-2026. Minute bars: Alpaca SIP."""
import os, sys, pickle
from datetime import datetime
from zoneinfo import ZoneInfo
import numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from alpaca import feed
ET = ZoneInfo("America/New_York")
H = feed.load_keys("/Users/IT/dawn-raid/.env")
SYMS = ("NVDA", "AVGO", "TSLA", "AAPL", "AMD", "META", "MSFT", "AMZN")
CACHE = os.path.join(ROOT, "data", "hist", "stock_1m.pkl")
G = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
for s in SYMS:
    if s in G:
        continue
    by = {}
    for y in range(2022, 2027):
        for b in feed.bars(H, s, "1Min", f"{y}-01-01T00:00:00Z", f"{y}-12-31T23:59:59Z" if y < 2026 else "2026-12-05T00:00:00Z", feed="sip"):
            t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET)
            i = t.hour * 60 + t.minute - 570
            if 0 <= i < 390:
                by.setdefault(t.strftime("%Y-%m-%d"), {})[i] = (b["o"], b["c"])
    G[s] = by
    pickle.dump(G, open(CACHE, "wb"))
    print(s, len(by), "days", flush=True)
rows = []
for s, by in G.items():
    for d, m in by.items():
        if len(m) < 380:
            continue
        o = np.array([m.get(i, (np.nan, np.nan))[0] for i in range(390)]); c = np.array([m.get(i, (np.nan, np.nan))[1] for i in range(390)])
        last = -99
        for i in range(5, 325):
            r = c[i] / c[i - 1] - 1
            if abs(r) > 0.005 and i - last >= 30 and not np.isnan(o[i + 1]):
                last = i
                rows.append((s, d, i, r) + tuple(np.sign(r) * (o[i + 1 + hz] / o[i + 1] - 1) * 1e4 - 3 for hz in (5, 15, 30, 60)))
A = np.array([(r[3],) + r[4:] for r in rows]); D = np.array([r[1] for r in rows]); S = np.array([r[0] for r in rows])
print(len(rows), "jumps")
for name, m in (("design 2022-23", D < "2024"), ("test 2024-26", D >= "2024")):
    for lab, mm in (("jump > 0.5%", np.abs(A[:, 0]) > 0.005), ("jump > 1%", np.abs(A[:, 0]) > 0.01), ("NVDA+AVGO > 0.5%", np.isin(S, ("NVDA", "AVGO")))):
        x = A[m & mm]
        s = f"{name:15} {lab:18} n {len(x):5}"
        for k, hz in enumerate((5, 15, 30, 60)):
            v = x[:, 1 + k]; v = v[~np.isnan(v)]
            s += f" | {hz:2}m {v.mean():+6.1f}bp kept going {100 * (v > -3).mean():2.0f}% t {v.mean() / (v.std(ddof=1) / np.sqrt(len(v))):+4.1f}"
        print(s)
