"""Download SPY 1-minute bars (SIP) from 2016 into a compact grid for the calls & puts signal search.
  -> data/hist/spy_long.npz : days[N], c/o/h/l/v[N,390] (9:30..15:59 ET, closes forward-filled), end[N]"""
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np

sys.path.insert(0, ".")
from alpaca import feed

ET = ZoneInfo("America/New_York")
H = feed.load_keys("/Users/IT/dawn-raid/.env")
by = {}
for y in range(2016, 2027):
    bars = feed.bars(H, "SPY", "1Min", f"{y}-01-01T00:00:00Z", f"{y}-12-31T23:59:59Z" if y < 2026 else "2026-12-05T00:00:00Z", feed="sip")
    for b in bars:
        t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET)
        i = t.hour * 60 + t.minute - 570
        if 0 <= i < 390:
            by.setdefault(t.strftime("%Y-%m-%d"), {})[i] = (b["c"], b["o"], b["h"], b["l"], b["v"])
    print(y, len(bars), "bars,", len(by), "days so far", flush=True)
days = sorted(d for d, m in by.items() if len(m) >= 200)
N = len(days)
A = np.full((5, N, 390), np.nan)
for n, d in enumerate(days):
    for i, x in by[d].items():
        A[:, n, i] = x
c, o, h, l, v = A
v = np.nan_to_num(v)
end = np.array([np.nonzero(v[n] > 0)[0][-1] for n in range(N)])
for n in range(N):
    idx = np.where(~np.isnan(c[n]), np.arange(390), 0)
    np.maximum.accumulate(idx, out=idx)
    cc = c[n][idx]
    cc[np.isnan(cc)] = c[n][~np.isnan(c[n])][0]
    c[n] = cc
    for a in (o, h, l):
        a[n] = np.where(np.isnan(a[n]), cc, a[n])
np.savez_compressed("data/hist/spy_long.npz", days=np.array(days), c=c, o=o, h=h, l=l, v=v, end=end)
print("saved", N, "days", days[0], days[-1], "half days", int((end < 389).sum()))
