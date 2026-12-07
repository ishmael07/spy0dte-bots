"""Does SPY keep going after a news shock during market hours?
Event (fixed before the run): SPY moves more than 0.15% in two minutes, 9:36-15:30, at most one per 30 minutes.
For each, pull every headline Alpaca's news feed stamped from 3 minutes before to the end of the move.
  news shock   a headline in that window names a mega-cap / index ticker or a macro word
  quiet shock  no such headline
Trade: follow the move (or fade it) from the next minute's open for 15 / 30 / 60 minutes. Shares in bp after 1 bp cost;
and the ATM 0DTE call/put bought on real prices, held 30 minutes, 2c a side. Periods: design < 2025-07-01 <= test."""
import json, os, sys, time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import numpy as np, pandas as pd, requests
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "cp")); sys.path.insert(0, os.path.join(ROOT, "lab5")); sys.path.insert(0, os.path.join(ROOT, "research"))
import lib, hist
from alpaca import feed
from structures import px
ET, UTC = ZoneInfo("America/New_York"), ZoneInfo("UTC")
BIG = {"SPY", "QQQ", "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "GOOG", "META", "TSLA", "AVGO", "AMD", "DIA", "IWM", "VIX", "TLT"}
MACRO = ("fed", "powell", "fomc", "cpi", "inflation", "jobs", "payroll", "tariff", "trump", "treasury", "rate cut", "rate hike", "gdp", "pce", "ism", "war", "china", "iran", "shutdown", "yields", "white house", "opec")
CACHE = os.path.join(ROOT, "data", "cp_news_shock.json")
H = feed.load_keys("/Users/IT/dawn-raid/.env")
cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
THR = 0.0015
ev = []
n0 = lib.DAYS.index("2024-02-12")
for n in range(n0, lib.N):
    if lib.END[n] < 389:
        continue
    c, o = lib.C[n], lib.O[n]
    last = -99
    for m in range(6, 360):
        r = c[m + 1] / c[m - 1] - 1
        if abs(r) > THR and m - last >= 30:
            last = m
            ev.append((lib.DAYS[n], n, m, r))
print(len(ev), "shocks", flush=True)
for i, (d, n, m, r) in enumerate(ev):
    key = f"{d}|{m}"
    if key in cache:
        continue
    t0 = datetime.fromisoformat(d + "T09:30:00").replace(tzinfo=ET) + timedelta(minutes=m - 3)
    t1 = t0 + timedelta(minutes=5)
    f = lambda t: t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    for attempt in range(4):
        try:
            j = requests.get("https://data.alpaca.markets/v1beta1/news", headers=H, params=dict(start=f(t0), end=f(t1), limit=50), timeout=20)
            if j.status_code == 429:
                time.sleep(3); continue
            cache[key] = [dict(h=a.get("headline", "")[:200], s=a.get("symbols", [])) for a in j.json().get("news", [])]
            break
        except requests.RequestException:
            time.sleep(2)
    if i % 100 == 0:
        json.dump(cache, open(CACHE, "w")); print(i, flush=True)
json.dump(cache, open(CACHE, "w"))
rows = []
days_opt = set(hist.days())
Dc = {}
for d, n, m, r in ev:
    hs = cache.get(f"{d}|{m}")
    if hs is None:
        continue
    hit = [a for a in hs if BIG & set(a["s"]) or any(w in a["h"].lower() for w in MACRO)]
    c, o = lib.C[n], lib.O[n]
    sg = np.sign(r)
    row = dict(day=d, m=m, r=r, news=bool(hit), n_head=len(hs), head=(hit[0]["h"] if hit else ""), per="design" if d < "2025-07-01" else "test" if d < "2026-10-09" else "live")
    for hz in (15, 30, 60):
        j = min(m + 2 + hz, 388)
        row[f"f{hz}"] = sg * (o[j] / o[m + 2] - 1) * 1e4 - 1
    if d in days_opt:
        D = Dc.get(d) or hist.Day(d); Dc = {d: D}
        k = round(c[m + 1])
        for name, side in (("optF", "C" if r > 0 else "P"), ("optX", "P" if r > 0 else "C")):
            a, b = px(D, side, k, m + 2), px(D, side, k, min(m + 32, 388))
            row[name] = 100 * (b - a) - 4 if a is not None and b is not None else np.nan
    rows.append(row)
R = pd.DataFrame(rows)
R.to_pickle(os.path.join(ROOT, "data", "cp_news_shock.pkl"))
print(len(R), "events;", int(R.news.sum()), "with a market headline;", R.day.nunique(), "days")
def line(name, x):
    s = f"{name:22}"
    for p in ("design", "test", "live"):
        y = x[x.per == p]
        if len(y) < 15:
            s += f" | {p} n {len(y):3}" + " " * 62; continue
        tt = lambda v: v.mean() / (v.std(ddof=1) / np.sqrt(v.notna().sum()))
        s += f" | {p} n {len(y):3} follow 15m {y.f15.mean():+5.1f} 30m {y.f30.mean():+5.1f} (t {tt(y.f30):+4.1f}, right {100 * (y.f30 > -1).mean():2.0f}%) 60m {y.f60.mean():+5.1f}bp; option follow {y.optF.mean():+6.1f} win {100 * (y.optF > 0).mean():2.0f}% / fade {y.optX.mean():+6.1f}"
    print(s)
line("news shock", R[R.news]); line("quiet shock", R[~R.news]); line("all shocks", R)
big = R[R.r.abs() > 0.003]
line("news shock > 0.3%", big[big.news]); line("quiet shock > 0.3%", big[~big.news])
print("\nexamples:"); print(R[R.news].sort_values("r", key=abs, ascending=False).head(8)[["day", "m", "r", "f30", "head"]].to_string(index=False, formatters={"r": "{:+.2%}".format, "f30": "{:+.0f}".format, "head": lambda s: s[:90]}))
