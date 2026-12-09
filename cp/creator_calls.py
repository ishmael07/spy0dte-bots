"""Scoreboard for trade plans posted by trading creators (reels, TikToks). Calls are logged by hand in
data/creator_calls.json BEFORE the session; this grades each one after the close on real prices.

The grading rule is fixed and the same for everyone (a creator's "hold" and "fail to reclaim" are made mechanical):
  level call   PUTS  when five 1-minute closes in a row are below the level (9:30 on; this covers "opened below and never reclaimed")
               CALLS when SPY has traded down to within 0.05% of the level and then closes above it five minutes in a row
               the first of the two that happens is the trade; nothing after 14:30
  direction call ("up" / "down")   the trade is taken at 9:35
  trade        buy the at-the-money 0DTE SPY option on the next minute; sell at +50%, at -50%, or at 15:50
  cost         5c a side, one contract.  Also recorded: was SPY's direction right at 15:50, and what the opposite option did.

  python3 cp/creator_calls.py [--env FILE]"""
import argparse, json, os, sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import requests
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from alpaca import feed
ET = ZoneInfo("America/New_York")
PATH = os.path.join(ROOT, "data", "creator_calls.json")
LATE = lambda: (datetime.now(timezone.utc) - timedelta(minutes=16)).strftime("%Y-%m-%dT%H:%M:%SZ")   # Alpaca refuses newer bars (403)


def minute(t):
    t = datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(ET)
    return t.hour * 60 + t.minute - 570


def spy_day(H, d):
    m = {}
    for b in feed.bars(H, "SPY", "1Min", f"{d}T13:00:00Z", min(f"{d}T21:30:00Z", LATE()), feed="sip"):
        if 0 <= minute(b["t"]) < 390:
            m[minute(b["t"])] = b
    return m


def trigger(c, call):
    """(minute, +1 calls / -1 puts) or None"""
    if call["type"] == "direction":
        return (5, 1 if call["dir"] == "up" else -1) if 5 in c else None
    L, below, above, touched = call["level"], 0, 0, False
    for i in sorted(c):
        if i > 300:
            break
        b = c[i]
        touched = touched or (b["l"] <= L * 1.0005 and b["o"] >= L)
        below = below + 1 if b["c"] < L else 0
        above = above + 1 if b["c"] > L else 0
        if below >= 5:
            return i, -1
        if touched and above >= 5:
            return i, 1
    return None


def option_path(H, d, side, k, i):
    sym = f"SPY{d[2:4]}{d[5:7]}{d[8:10]}{side}{k * 1000:08d}"
    r = requests.get("https://data.alpaca.markets/v1beta1/options/bars", headers=H, timeout=30,
                     params=dict(symbols=sym, timeframe="1Min", start=f"{d}T13:30:00Z", end=min(f"{d}T21:00:00Z", LATE()), limit=10000))
    bl = sorted(((minute(b["t"]), b["c"]) for b in (r.json().get("bars") or {}).get(sym, [])) if r.ok else [])
    return [(m, p) for m, p in bl if i <= m <= 380]


def play(p):
    """(exit minute, exit price, why) on a +50% / -50% / 15:50 exit"""
    a = p[0][1]
    for m, x in p[1:]:
        if x >= 1.5 * a:
            return m, x, "+50% target"
        if x <= 0.5 * a:
            return m, x, "-50% stop"
    return p[-1][0], p[-1][1], "15:50"


def grade(H, call):
    c = spy_day(H, call["day"])
    if len(c) < 300 or max(c) < 385:
        return None                                   # session not complete (or data not released yet)
    tr = trigger(c, call)
    if tr is None:
        return dict(result="no trade", why="the level never triggered")
    i, d = tr
    i += 1
    S, k = c[i]["o"], int(round(c[i]["o"]))
    out = dict(side="calls" if d > 0 else "puts", t_in=f"{(570 + i) // 60}:{(570 + i) % 60:02d}", spy_in=round(S, 2), strike=k,
               spy_out=c[380]["c"] if 380 in c else c[max(c)]["c"])
    out["dir_right"] = bool((out["spy_out"] - S) * d > 0)
    for name, side in (("", "C" if d > 0 else "P"), ("opp_", "P" if d > 0 else "C")):
        p = option_path(H, call["day"], side, k, i)
        if len(p) < 2 or p[0][0] > i + 5:
            continue
        m, x, why = play(p)
        out.update({name + "in": p[0][1], name + "out": x, name + "pnl": round(100 * (x - p[0][1]) - 10, 2)})
        if not name:
            out.update(t_out=f"{(570 + m) // 60}:{(570 + m) % 60:02d}", why=why)
    out["result"] = "no price" if "pnl" not in out else "won" if out["pnl"] > 0 else "lost"
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--env"); a = ap.parse_args()
    H = feed.load_keys(a.env)
    calls = json.load(open(PATH))
    today = datetime.now(ET)
    # Edge's own 9:33 news read is scored on the same board (it is never traded): edge/engine.py stores it in the day's state
    import glob
    for f in sorted(glob.glob(os.path.join(ROOT, "alpaca", "runtime", "data", "live", "edge_20??-??-??.json"))):
        try:
            st = json.load(open(f))
            nc = st.get("news_call") or {}
            if nc.get("call") in ("up", "down") and not any(c["day"] == st["day"] and c["who"] == "Edge AI news read" for c in calls):
                calls.append(dict(day=st["day"], who="Edge AI news read", where="Edge", url="", type="direction", dir=nc["call"], said=nc.get("why", "")[:300]))
        except Exception:
            continue
    for call in calls:
        done = datetime.fromisoformat(call["day"] + "T16:20:00").replace(tzinfo=ET)
        if "grade" in call or today < done:
            continue
        g = grade(H, call)
        if g:
            call["grade"] = g
            print(call["day"], call["who"], g)
    json.dump(calls, open(PATH, "w"), indent=1)


if __name__ == "__main__":
    main()
