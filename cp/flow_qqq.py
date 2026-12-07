"""Replication of "Sell the crowd" on a different market: QQQ 0DTE options. The rule is copied from SPY unchanged
(cp/flow_lag.py, cp/flow_improve.py); nothing is tuned here. If the SPY result is real it should show up here too;
if it was luck from searching SPY data, it has no reason to.

Fixed before the run:
  flow    = (call premium - put premium) / total traded since the open, strikes within 10 of the money, seen 15 minutes late
  trade   = at 13:00 (and separately 14:00) sell the at-the-money spread, 3 strikes wide, on the heavier side; hold to the close
  control = the same spread on the lighter side
  cost    = 2c and 5c per leg, entry only (held to expiry).  Periods as for SPY: design < 2025-07-01 <= test < 2026-10-09 <= live.
QQQ options are physically settled; this measures the edge only, with the 16:00 QQQ price as the settlement value.

  python3 cp/flow_qqq.py     (fetches from Alpaca, keeps only one small row per day in data/cp_flow_qqq.json)"""
import json, os, sys
from datetime import datetime
from zoneinfo import ZoneInfo
import numpy as np, requests
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "lab5"))
from alpaca import feed
import hist
ET = ZoneInfo("America/New_York")
H = feed.load_keys("/Users/IT/dawn-raid/.env")
OUT = os.path.join(ROOT, "data", "cp_flow_qqq.json")
SYM, W, NEAR = "QQQ", 3, 10
mi = lambda t: (lambda x: x.hour * 60 + x.minute - 570)(datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(ET))


def fetch_day(d):
    c = np.full(390, np.nan)
    for b in feed.bars(H, SYM, "1Min", f"{d}T13:00:00Z", f"{d}T21:30:00Z", feed="sip"):
        if 0 <= mi(b["t"]) < 390:
            c[mi(b["t"])] = b["c"]
    if np.isnan(c).sum() > 40 or np.isnan(c[385:]).all():
        return None
    for i in range(1, 390):
        if np.isnan(c[i]):
            c[i] = c[i - 1]
    if np.isnan(c[0]):
        return None
    row = dict(day=d, close=float(c[389]))
    y = d[2:4] + d[5:7] + d[8:10]
    for T in (210, 270):
        k0 = int(round(c[T - 15])); k = int(round(c[T - 1]))
        ks = sorted(set(range(k0 - NEAR, k0 + NEAR + 1)) | {k - W, k, k + W})
        syms = [f"{SYM}{y}{sd}{x * 1000:08d}" for x in ks for sd in "CP"]
        bars, tok = {}, None
        while True:
            p = dict(symbols=",".join(syms), timeframe="1Min", start=f"{d}T13:30:00Z", end=f"{d}T19:35:00Z", limit=10000)
            if tok:
                p["page_token"] = tok
            r = requests.get("https://data.alpaca.markets/v1beta1/options/bars", headers=H, params=p, timeout=30)
            r.raise_for_status()
            j = r.json()
            for s, bl in (j.get("bars") or {}).items():
                bars.setdefault(s, []).extend(bl)
            tok = j.get("next_page_token")
            if not tok:
                break
        prem = {"C": 0.0, "P": 0.0}
        last = {}
        for s, bl in bars.items():
            sd, x = s[-9], int(s[-8:]) // 1000
            for b in bl:
                m = mi(b["t"])
                if m < T - 15 and abs(x - k0) <= NEAR:
                    prem[sd] += b["v"] * b["c"] * 100
                if T - 5 <= m <= T:
                    last[(sd, x)] = b["c"]                 # last print in the five minutes up to the entry
        tot = prem["C"] + prem["P"]
        if tot <= 0:
            continue
        rec = dict(imb=(prem["C"] - prem["P"]) / tot, k=k, tot=tot)
        for sd in "CP":
            kl = k + W if sd == "C" else k - W
            if (sd, k) in last and (sd, kl) in last:
                rec[sd] = last[(sd, k)] - last[(sd, kl)]
        row[str(T)] = rec
    return row


def main():
    done = {r["day"]: r for r in json.load(open(OUT))} if os.path.exists(OUT) else {}
    days = [d for d in hist.days()]
    for n, d in enumerate(days):
        if d in done:
            continue
        try:
            r = fetch_day(d)
        except Exception as e:
            print(d, "error", repr(e)[:80], flush=True)
            continue
        done[d] = r or dict(day=d, skip=True)
        if n % 25 == 0:
            json.dump(list(done.values()), open(OUT, "w"), separators=(",", ":"))
            print(n, d, flush=True)
    json.dump(list(done.values()), open(OUT, "w"), separators=(",", ":"))
    report(list(done.values()))


def report(rows):
    per = lambda d: "design" if d < "2025-07-01" else "test" if d < "2026-10-09" else "live"
    for T in ("210", "270"):
        print("entry", "13:00" if T == "210" else "14:00")
        for lab in ("heavier", "lighter"):
            line = f"  sell {lab:8}"
            for p in ("design", "test", "live"):
                g = []
                for r in rows:
                    x = r.get(T)
                    if not x or per(r["day"]) != p:
                        continue
                    sd = ("C" if x["imb"] > 0 else "P") if lab == "heavier" else ("P" if x["imb"] > 0 else "C")
                    if sd not in x or not 0 < x[sd] < W:
                        continue
                    k, S = x["k"], r["close"]
                    owe = min(max(S - k, 0), W) if sd == "C" else min(max(k - S, 0), W)
                    g.append(100 * (x[sd] - owe))
                g = np.array(g)
                if len(g) < 10:
                    line += f" | {p} n {len(g)}"
                    continue
                a2, a5 = g - 4, g - 10
                line += f" | {p} n {len(g):3} win {100 * (a2 > 0).mean():3.0f}% @2c {a2.mean():+6.1f} @5c {a5.mean():+6.1f} t {a5.mean() / (a5.std() / np.sqrt(len(g))):+.1f}"
            print(line)


if __name__ == "__main__":
    report(json.load(open(OUT))) if len(sys.argv) > 1 and sys.argv[1] == "report" else main()
