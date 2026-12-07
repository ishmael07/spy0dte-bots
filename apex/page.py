"""Build the Apex tab (web/apex.html) from the runtime data. Run from alpaca/runtime (like export_paper.py).
Static part: the real-fill ledger (the engine's own Alpaca paper orders) — the headline. A replay of the same rules on recorded
prices sits behind the page's Simulation toggle, labelled as such; live part: the page polls live.json (apex state + today's SPY bars) every ~70 s."""
import json
import os
import re
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_URL = "https://api.github.com/repos/ishmael07/spy0dte-bots/contents/live.json?ref=live"


def main():
    today = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    sys.path.insert(0, ROOT)
    real, ledger = {}, {}
    led_p = "data/live/apex_ledger.json"
    if os.path.exists(led_p):
        for k, v in json.load(open(led_p)).items():
            k = k if "|" in k else f"aggressive|{k}"
            ledger[k] = dict(cash=v["cash"])
            real[k] = real_trades(v.get("trades") or [])
    _rest(real, ledger, today, simulated())


def simulated():
    """The same rules replayed on recorded option prices since Oct 9, compounding from the start. Shown only behind the
    page's Simulation toggle, never as the headline. Empty if the recorded prices are not available."""
    try:
        import pandas as pd
        from apex import core, sim as apex_sim
        R = pd.read_pickle("data/paper_results.pkl")
        m1 = R["m1"]
        days = [d for d in R["days"] if d >= "2026-10-09"]
        out = {}
        for mode in core.MODES:
            for cap in (100, 500):
                out[f"{mode}|{cap}"] = [dict(day=x["day"], book=x.get("book", "ride"), side=x["side"], strike=x["strike"], qty=x["qty"], optIn=x["optIn"],
                                             optOut=x["optOut"], pct=x["pct"], pnl=x["pnl"], why=x.get("why"),
                                             tIn=int(m1.t[x["ei"]].timestamp()), tOut=int(m1.t[x["xi"]].timestamp()) + 60)
                                        for x in apex_sim.run(m1, days, cap, mode=mode) if "ei" in x]
        return out
    except Exception as e:
        print("apex simulation skipped:", repr(e)[:200])
        return {}


def _epoch(day, hms):
    return int(datetime.strptime(f"{day} {hms}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo("America/New_York")).timestamp())


def real_trades(trades):
    """The engine's own filled orders (Alpaca paper fills), oldest first. No simulated prices."""
    out = []
    for x in trades:
        if x.get("fill_in") is None or not x.get("t_in"):
            continue
        done = x.get("pnl") is not None and x.get("fill_out") is not None
        out.append(dict(day=x["day"], book=x.get("book") or "ride", side=x["side"], strike=x["strike"], qty=x.get("filled_qty") or x["qty"],
                        optIn=x["fill_in"], optOut=x.get("fill_out"), pct=x.get("pct"), pnl=x.get("pnl") if done else None,
                        why=x.get("why"), tIn=_epoch(x["day"], x["t_in"]), tOut=_epoch(x["day"], x.get("t_out") or x["t_in"])))
    out.sort(key=lambda t: t["tOut"])
    return out


def _rest(real, ledger, today, sim):
    ap = f"data/live/apex_{today}.json"
    days = sorted(f[5:15] for f in os.listdir("data/live") if re.match(r"apex_\d{4}-\d\d-\d\d\.json$", f))
    if not os.path.exists(ap) and days:
        ap = f"data/live/apex_{days[-1]}.json"
    apex = json.load(open(ap)) if os.path.exists(ap) else None
    lt = json.load(open("data/live/live_today.json")) if os.path.exists("data/live/live_today.json") else {}
    from apex import core
    data = dict(liveUrl=LIVE_URL, real=real, sim=sim, ledger=ledger, apex=apex, spy=lt.get("spy") or [], day=(apex or {}).get("day", today),
                marketOpen=bool(lt.get("marketOpen")), modes={m: core.MODES[m] for m in core.MODES}, primary=core.PRIMARY)
    tpl = open(os.path.join(ROOT, "web", "apex_template.html")).read()
    main_t = open(os.path.join(ROOT, "web", "template4.html")).read()
    tokens = main_t[main_t.index("<style>") + 7: main_t.index("* { box-sizing")]
    page = tpl.replace("/*TOKENS*/", tokens).replace("/*DATA*/null", json.dumps(data, separators=(",", ":")))
    head = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"></head><body>\n')
    os.makedirs("web", exist_ok=True)
    open("web/apex.html", "w").write(head + page + "\n</body></html>")
    print(f"apex page {len(page) / 1e3:.0f} KB · real fills: " + ", ".join(f"{k} {len(v)}" for k, v in real.items()))


if __name__ == "__main__":
    main()
