"""After the close: turn every session the research history does not have yet into a raw row (edge/daydata.py)
from Alpaca's real SPY and SPY-option minute bars, and write tomorrow's feature context for the engine.

  live/edge_days.json      raw rows after the lab history (data/research_days_raw.json) ends
  live/edge_context.json   yesterday-dependent features the engine snapshots onto each trade

  python3 edge/daily.py --env ~/dawn-raid/.env [--live DIR]
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from alpaca import feed  # noqa: E402
from edge import daydata  # noqa: E402

ET = ZoneInfo("America/New_York")
DATA = "https://data.alpaca.markets"


def load_raw(live):
    base = json.load(open(os.path.join(ROOT, "data", "research_days_raw.json")))
    p = os.path.join(ROOT, "data", "research_flow.json")       # flow fields for the lab history (from cp/flow_lag.py)
    fl = json.load(open(p)) if os.path.exists(p) else {}
    base = [dict(r, **fl[r["day"]]) if r["day"] in fl else r for r in base]
    p = os.path.join(live, "edge_days.json")
    extra = json.load(open(p)) if os.path.exists(p) else []
    last = base[-1]["day"]
    return base, [r for r in extra if r["day"] > last]


def spy_sessions(H, start_day):
    """{day: dict(c,o,h,l,v,end)} on the 390-minute grid. SIP where allowed (older than 15 min), IEX for the last minutes."""
    now = datetime.now(timezone.utc)
    cut = (now - timedelta(minutes=17)).strftime("%Y-%m-%dT%H:%M:%SZ")
    bars = feed.bars(H, "SPY", "1Min", f"{start_day}T00:00:00Z", cut, feed="sip")
    try:
        bars += feed.bars(H, "SPY", "1Min", cut, feed="iex")
    except Exception:
        pass
    by = {}
    for b in bars:
        t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET)
        i = t.hour * 60 + t.minute - 570
        if 0 <= i < 390:
            by.setdefault(t.strftime("%Y-%m-%d"), {})[i] = b
    out = {}
    for d, m in by.items():
        if len(m) < 300 and max(m) > 220:        # a broken day, not a half day
            continue
        a = {k: np.full(390, np.nan) for k in "cohl"}
        v = np.zeros(390)
        for i, b in m.items():
            for k in "cohl":
                a[k][i] = b[k]
            v[i] = b["v"]
        idx = np.where(~np.isnan(a["c"]), np.arange(390), 0)
        np.maximum.accumulate(idx, out=idx)
        c = a["c"][idx]
        first = a["c"][~np.isnan(a["c"])][0]
        c = np.where(np.isnan(c), first, c)
        o, h, l = (np.where(np.isnan(a[k]), c, a[k]) for k in "ohl")
        out[d] = dict(c=c, o=o, h=h, l=l, v=v, end=int(np.nonzero(v > 0)[0][-1]))
    return out


def option_lookup(H, d, lo, hi):
    y = d[2:4] + d[5:7] + d[8:10]
    syms = [f"SPY{y}{s}{k * 1000:08d}" for k in range(int(lo) - daydata.FLOW_NEAR, int(hi) + daydata.FLOW_NEAR + 2) for s in "CP"]
    off = int(datetime.fromisoformat(d + "T12:00:00").replace(tzinfo=ET).utcoffset().total_seconds() // 3600)
    res, vol = {}, {}
    for i in range(0, len(syms), 100):
        tok = None
        while True:
            # Alpaca answers 403 for option bars newer than 15 minutes, so never ask past now - 16 min
            late = (datetime.now(timezone.utc) - timedelta(minutes=16)).strftime("%Y-%m-%dT%H:%M:%SZ")
            p = dict(symbols=",".join(syms[i:i + 100]), timeframe="1Min", start=f"{d}T13:00:00Z", end=min(f"{d}T21:15:00Z", late), limit=10000)
            if tok:
                p["page_token"] = tok
            j = feed._get(H, f"{DATA}/v1beta1/options/bars", p)
            for s, bl in (j.get("bars") or {}).items():
                c = res.setdefault(s[-9] + str(int(s[-8:]) // 1000), np.full(390, np.nan))
                pv = vol.setdefault(s[-9] + str(int(s[-8:]) // 1000), np.zeros(390))
                for b in bl:
                    m = (int(b["t"][11:13]) + off) * 60 + int(b["t"][14:16]) - 570
                    if 0 <= m < 390:
                        c[m] = b["c"]
                        pv[m] = b["v"] * b["c"]
            tok = j.get("next_page_token")
            if not tok:
                break
    cache = {}

    def opt(side, k):
        key = f"{side}{k}"
        if key not in cache:
            c = res.get(key)
            if c is None:
                cache[key] = None
            else:
                tr = ~np.isnan(c)
                idx = np.where(tr, np.arange(390), -1)
                np.maximum.accumulate(idx, out=idx)
                cache[key] = (np.where(idx >= 0, c[np.maximum(idx, 0)], np.nan), tr)
        return cache[key]

    def prem(k0, n):
        return tuple(float(sum(v[:n].sum() for key, v in vol.items() if key[0] == side and abs(int(key[1:]) - k0) <= daydata.FLOW_NEAR)) for side in "CP")
    opt.prem = prem
    return opt, len(res)


def build(H, days, sess, prev_close):
    """raw rows for `days` (sorted); sess must hold the 14 sessions before the first of them"""
    order = sorted(sess)
    rows = []
    for d in days:
        if d not in sess:
            continue
        s = sess[d]
        before = [x for x in order if x < d][-14:]
        sigma = daydata.sigma_from([(float(sess[x]["o"][0]), sess[x]["c"]) for x in before])
        pc = float(sess[before[-1]]["c"][sess[before[-1]]["end"]]) if before else prev_close
        opt, n = option_lookup(H, d, s["l"][:s["end"] + 1].min(), s["h"][:s["end"] + 1].max())
        rows.append(daydata.raw_row(d, s["c"], s["o"], s["h"], s["l"], s["v"], s["end"], opt, pc, sigma))
        print(f"daily: {d} built from {n} option contracts")
    return rows


def run(H, live):
    base, extra = load_raw(live)
    old = next((n for n, r in enumerate(extra) if r.get("full") and "flow_imb" not in r), len(extra))   # rows from before the flow fields existed
    have = base + extra[:max(0, min(old, len(extra) - 2))]      # those, and the last two live rows, are rebuilt (late data fills in)
    last = have[-1]["day"]
    now = datetime.now(ET)
    today = now.strftime("%Y-%m-%d")
    cal = feed.calendar(H, (datetime.fromisoformat(last) + timedelta(days=1)).strftime("%Y-%m-%d"), today)
    want = [c["date"] for c in cal if c["date"] < today or now.hour >= 16]
    if want:
        sess = spy_sessions(H, (datetime.fromisoformat(want[0]) - timedelta(days=32)).strftime("%Y-%m-%d"))
        have += build(H, want, sess, have[-1]["close"])
    new = [r for r in have if r["day"] > base[-1]["day"]]
    os.makedirs(live, exist_ok=True)
    json.dump(new, open(os.path.join(live, "edge_days.json"), "w"), separators=(",", ":"))
    json.dump(daydata.next_day_context(have), open(os.path.join(live, "edge_context.json"), "w"))
    print(f"daily: history now {len(have)} sessions, through {have[-1]['day']}")
    return have


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default=None)
    ap.add_argument("--live", default=os.path.join(ROOT, "alpaca", "runtime", "data", "live"))
    a = ap.parse_args()
    run(feed.load_keys(os.path.expanduser(a.env) if a.env else None), a.live)
