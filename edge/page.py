"""Build the Edge page (web/edge.html) from the runtime data. Run from alpaca/runtime, like apex/page.py.
Static part: the ledger (every trade with its real fill and its simulated fill), the journal and the 677-day backtest.
Live part: the page polls live.json (today's engine state + SPY bars) about once a minute."""
import json
import os
import re
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from edge import rules  # noqa: E402

LIVE_URL = "https://api.github.com/repos/ishmael07/spy0dte-bots/contents/live.json?ref=live"


def load(p, default):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return default


def main():
    today = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    led = load("data/live/edge_ledger.json", {})
    days = sorted(f[5:15] for f in os.listdir("data/live") if re.match(r"edge_\d{4}-\d\d-\d\d\.json$", f)) if os.path.isdir("data/live") else []
    edge = load(f"data/live/edge_{days[-1]}.json", {}) if days else {}
    lt = load("data/live/live_today.json", {})
    bt = {}
    for k, v in load(os.path.join(ROOT, "data", "edge_backtest.json"), {}).items():
        bt[k] = dict(end=v["end"], n=v["n"], low=v.get("low", v["end"]))
    start_day = min([a.get("start", rules.START_DAY) for a in led.values()] or [rules.START_DAY])
    data = dict(liveUrl=LIVE_URL, ledger=led, edge=edge, journal=load("data/live/edge_journal.json", []), backtest=bt, start=rules.START_CASH,
                startDay=start_day, day=edge.get("day", today), spy=(lt.get("spy") or []) if lt.get("day", edge.get("day")) == edge.get("day") else [],
                marketOpen=bool(lt.get("marketOpen")))
    tpl = open(os.path.join(ROOT, "web", "edge_template.html")).read()
    page = tpl.replace("/*DATA*/null", json.dumps(data, separators=(",", ":")).replace("</", "<\\/"))
    head = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>Edge · SPY 0DTE</title></head><body>\n')
    os.makedirs("web", exist_ok=True)
    open("web/edge.html", "w").write(head + page + "\n</body></html>")
    print(f"edge page {len(page) / 1e3:.0f} KB · " + ", ".join(f"{a} {len(v.get('trades', []))} trades" for a, v in led.items()))


if __name__ == "__main__":
    main()
