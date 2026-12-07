"""Build docs/research.html (static; rebuilt by hand after an experiment, not by the trading loop).
  python3 research/page.py [out.html]"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
data = json.load(open(os.path.join(ROOT, "data", "research_zarattini.json")))
keep = ("i", "j", "dir", "k", "s_in", "s_out", "o_in", "o_out", "sh_ret", "op0.02", "op0.05")
data["days"] = [dict(day=d["day"], trades=[{k: (round(t[k], 5) if isinstance(t[k], float) else t[k]) for k in keep} for t in d["trades"]]) for d in data["days"]]
data["structures"] = json.load(open(os.path.join(ROOT, "data", "research_structures.json")))["summary"]
data["filters"] = json.load(open(os.path.join(ROOT, "data", "research_filters.json")))
data["signals"] = json.load(open(os.path.join(ROOT, "data", "research_signals.json")))
try:
    cl = {(r["sig"], r["st"], r["ex"]): r["test"] for r in json.load(open(os.path.join(ROOT, "data", "cp_classic.json"))) if not r["anti"] and "test" in r}
    data["classic"] = {s: [cl[s, "atm", "hold"]["n"], cl[s, "atm", "hold"]["win"], cl[s, "atm", "hold"]["a5"], cl[s, "atm", "t50"]["win"], cl[s, "atm", "t50"]["a5"]]
                       for s in {k[0] for k in cl}}
except Exception:
    data["classic"] = None
try:
    data["creators"] = json.load(open(os.path.join(ROOT, "data", "creator_calls.json")))
except Exception:
    data["creators"] = []
lab = os.path.join(ROOT, "alpaca", "runtime", "data", "live", "edge_lab.json")
data["lab"] = json.load(open(lab)) if os.path.exists(lab) else []
try:
    sys.path.insert(0, ROOT)
    from edge import daily
    data["sessions"] = sum(len(x) for x in daily.load_raw(os.path.dirname(lab)))
except Exception:
    data["sessions"] = None
page = open(os.path.join(ROOT, "web", "research_template.html")).read().replace("/*DATA*/null", json.dumps(data, separators=(",", ":")))
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "research.html")
open(out, "w").write('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
                     "<title>Research · SPY 0DTE</title></head><body>\n" + page + "\n</body></html>")
print("research page", len(page) // 1000, "KB ->", out)
