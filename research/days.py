"""Lab history -> data/research_days_raw.json (one raw row per session, edge/daydata.py) — the fixed part of what the
nightly research desk tests on; edge/daily.py appends each new session to it in the live folder."""
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab5"))
import hist  # noqa: E402
from edge import daydata, rules  # noqa: E402

rows, past, prev = [], [], None
for d in hist.days():
    D = hist.Day(d)
    c, o, h, l, v = (D.spy[k].to_numpy(float) for k in "cohlv")

    def opt(side, k, D=D):
        q = D.opt(side, k)
        return None if q is None else (q.c.to_numpy(float), q.traded.to_numpy(bool))
    rows.append(daydata.raw_row(d, c, o, h, l, v, D.end, opt, prev, daydata.sigma_from(past[-14:])))
    past.append((float(o[0]), c))
    prev = float(c[D.end])
json.dump(rows, open(os.path.join(ROOT, "data", "research_days_raw.json"), "w"), separators=(",", ":"))
T = daydata.derive(rows, rules.range_ok, rules.rich_ok, rules.ride_ok)
print(len(T), "days; range base", sum(r["range_base"] for r in T), "buy base", sum(r["buy_base"] for r in T))
print(daydata.next_day_context(rows))
