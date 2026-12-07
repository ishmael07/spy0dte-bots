"""Per-day table the nightly research desk (edge/lab.py) tests ideas on: what was known before each trade, and what
Edge's two base trades made that day on real prints. Built from the lab history.  -> data/research_days.json"""
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from edge import rules  # noqa: E402

F = pd.read_pickle(os.path.join(ROOT, "data", "research_feats.pkl"))
imp933 = (pd.read_pickle(os.path.join(ROOT, "lab5", "atlas.pkl")).drop_duplicates("day").set_index("day").imp933 * 100).to_dict()
Z = {x["day"]: x["trades"][0] for x in json.load(open(os.path.join(ROOT, "data", "research_zarattini.json")))["days"] if x["trades"]}
F["gap"] = F.open / F.prev_close - 1
F["prev_ret"] = F.close.shift(1) / F.close.shift(2) - 1
F["prev_range"] = ((F.hi - F.lo) / F.open).shift(1)
rows = []
for d, r in F.iterrows():
    f = lambda v, n=5: None if v is None or pd.isna(v) else round(float(v), n)
    wd = pd.Timestamp(d).weekday()
    z = Z.get(d)
    row = dict(day=d,
               # known before the open / by 9:33
               imp933=f(imp933.get(d), 3), gap=f(r.gap), abs_gap=f(abs(r.gap)), prev_ret=f(r.prev_ret), abs_prev_ret=f(abs(r.prev_ret)), prev_range=f(r.prev_range),
               nr7=int(bool(r.nr7)), monday=int(wd == 0), friday=int(wd == 4), vrp1=f(r.vrp1), vrp5=f(r.vrp5),
               # known at 14:00 (range account only)
               rich=f(r.rich, 3), imp14=f(r.imp), rv_am=f(r.rv_am), am_range=f(r.am_range), dist_open=f(r.dist_open),
               am_ret=f(r.S / r.open - 1) if r.full else None,
               # base trades, dollars per contract before the per-leg cost
               range_gross=f(100 * (r.pay - r.fly), 2) if not pd.isna(r.fly) else None,
               range_base=bool(not pd.isna(r.fly) and rules.range_ok(d, imp933.get(d)) and rules.rich_ok(r.rich)),
               buy_gross=f(100 * (z["o_out"] - z["o_in"]), 2) if z and z["o_in"] and z["o_out"] is not None else None,
               buy_base=bool(z and rules.ride_ok(imp933.get(d))))
    rows.append(row)
json.dump(rows, open(os.path.join(ROOT, "data", "research_days.json"), "w"), separators=(",", ":"))
T = pd.DataFrame(rows)
print(len(T), "days; range base", int(T.range_base.sum()), "buy base", int((T.buy_base & T.buy_gross.notna()).sum()))
