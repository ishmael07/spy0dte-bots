"""Build the immutable research snapshot from the Dec 16 archive, separate from the forward book."""

import csv
import json
import random
import statistics as st
from collections import Counter, defaultdict
from datetime import datetime, timezone

from pulse.core import ARMS, START, valid
from pulse.replay import ROOT, LIVE, sessions, run, read

DOCS = ROOT / "docs"
DATA = ROOT / "data"
CUT = "2026-12-16"
NOTES = {
    "sniper": "Multi-timeframe trend and volume. A few large winners had to pay for many stops.",
    "sniper_plus": "The extra 50-day trend check concentrated the sample in very few signals.",
    "sniper_pp": "Tighter stops and a follow-through test changed the exits on the same small set.",
    "sniper_plus_scalp": "A shorter clock and a fixed target capped the right tail.",
    "sniper_pp_scalp": "Earlier breakeven protection left no net winners in the default replay.",
    "sniper_ppp": "Two entries are possible. A scalp and a runner can repeat the same directional risk.",
    "sniper4": "Tiered entries can add to winners. Reversals around the stop dominated this window.",
    "time": "Adaptive exits kept a large winner but could not make up for the loss frequency.",
    "sniped1": "One-minute pullbacks clustered on a small number of days. Rapid retries compounded losses.",
    "combined": "Overlapping Sniper4 and Sniped1 trades shared cash and often the same direction.",
    "daily": "A looser backup signal caught the November moves. A few outsized winners funded many losses.",
    "noise": "Half-hour breakouts caught long trends and paid heavily when price moved back inside the band.",
    "noise_plus": "Five-minute checks added entries. Profit locks kept some big moves, while false breaks repeated.",
    "apex": "Simulation includes opening breaks, pullbacks, rides and fades. Its separate paper modes began later.",
}


def stats(rows):
    eq = high = START
    draw = 0.0
    xs = []
    for s in rows:
        if "pnl" in s:
            xs.append(s["pnl"])
            eq += xs[-1]
        high = max(high, eq)
        draw = max(draw, 1 - eq / high)
    return dict(
        cash=round(eq, 2),
        trades=len(xs),
        wins=sum(x > 0 for x in xs),
        dd=round(100 * draw, 1),
        best=max(xs, default=0),
        worst=min(xs, default=0),
        missing=sum(bool(s.get("unresolved")) for s in rows),
        less2=round(sum(xs) - sum(sorted(xs, reverse=True)[:2]), 2),
    )


def buckets(trades, key):
    out = defaultdict(list)
    for t in trades:
        out[key(t)].append(t["pnl"])
    return {
        k: dict(n=len(x), w=sum(v > 0 for v in x), pnl=round(sum(x), 2)) for k, x in sorted(out.items())
    }


def wall(t):
    # export_paper.ts stores an ET wall clock on the UTC epoch.
    return datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M")


def legacy(d, panel):
    src = (DOCS / "index.html").read_text().split("window.__DATA__ =", 1)[1].lstrip()
    page = json.JSONDecoder().raw_decode(src)[0]
    assert page["days"][-1] == CUT, "Use the pinned Dec 16 data commit (see README)."
    orders = list(read(LIVE / "orders.json").values())
    panel["orders"] = dict(
        total=len(orders),
        missed=sum(o["buy"]["status"] == "missed" for o in orders),
        closed=sum(o.get("pnl") is not None for o in orders),
    )
    panel["names"] = dict(page["names"], apex="Apex sim")
    panel["matrix"] = {}
    panel["legacy"] = {}
    days = panel["days"]
    by_day = {day: (t, q, e) for day, t, q, e in d}
    events = []
    for key, r in page["runs"].items():
        trades = r["trades"]
        a = r["stats"]
        assert abs(a["start"] + sum(t["pnl"] for t in trades) - a["final"]) < 0.011, key
        panel["matrix"][key] = [a[x] for x in ("final", "trades", "wins", "mdd")]
    for name in panel["names"]:
        ts = page["runs"][name + "|live|500|half"]["trades"]
        closed = [
            o["pnl"] for o in orders if o["bot"] == name and o["cap"] == 500 and o.get("pnl") is not None
        ]
        grouped = buckets(ts, lambda t: t["day"])
        best = max(grouped, key=lambda k: grouped[k]["pnl"])
        worst = min(grouped, key=lambda k: grouped[k]["pnl"])
        account = panel["legacy"][name] = dict(
            note=NOTES[name],
            day=grouped,
            best=best,
            worst=worst,
            paperN=len(closed),
            paper=round(sum(closed), 2) if closed else None,
            exits=buckets(ts, lambda t: t["reason"]),
            side=buckets(ts, lambda t: t["side"]),
        )
        pairs = []
        for t in ts:
            day = t["day"]
            tape, chain, end = by_day[day]
            k = f"{t['side']}{int(t['strike'])}"
            ti, to = [int((t[f] % 86400) / 60) - 570 for f in ("tIn", "tOut")]

            def at(m):
                return next(
                    (
                        (i, chain[i][k])
                        for i in range(m + 1, min(m + 7, end))
                        if valid(chain.get(i, {}).get(k))
                    ),
                    None,
                )

            a, b = at(ti), at(to)
            if a and b and a[0] < b[0]:
                pairs.append(round(100 * (max(0, b[1][0] - 0.02) - a[1][1] - 0.02) - 1.30, 2))
            row = dict(
                bot=name,
                day=day,
                at=wall(t["tIn"]),
                exit=wall(t["tOut"]),
                symbol=k,
                pnl=t["pnl"],
                why=t["reason"],
                qty=t["qty"],
            )
            events.append(row)
            days[day]["other"].append(row)
        account.update(pairN=len(pairs), pair=round(sum(pairs), 2) if pairs else None)
    panel["exits"] = buckets([x for x in events if x["bot"] != "apex"], lambda t: t["why"])
    panel["modes"] = {}
    for name in ("apex", "edge"):
        for key, book in read(LIVE / (name + "_ledger.json")).items():
            ts = book["trades"]
            filled = [t for t in ts if t.get("filled_qty", 0) > 0 and t.get("pnl") is not None]
            assert (
                abs(
                    float(key.split("|")[-1] if name == "apex" else 500)
                    + sum(t["pnl"] for t in ts if t.get("pnl") is not None)
                    - book["cash"]
                )
                < 0.01
            )
            panel["modes"][name + " " + key] = dict(
                cash=book["cash"],
                attempts=len(ts),
                closed=len(filled),
                wins=sum(t["pnl"] > 0 for t in filled),
                books=buckets(filled, lambda t: t.get("book", key)),
            )
            if key.endswith("|100"):
                continue
            for t in filled:
                days[t["day"]]["other"].append(
                    dict(
                        bot=name + " " + key,
                        day=t["day"],
                        at=t["t_in"][:5],
                        exit=t["t_out"][:5],
                        symbol=t.get("symbol", "XSP " + str(t.get("strike", ""))),
                        pnl=t["pnl"],
                        why=t.get("why", ""),
                        qty=t.get("filled_qty"),
                    )
                )
    for date, ctx in days.items():
        ctx["other"].sort(key=lambda r: r["at"])


def evidence():
    raw = read(DATA / "research_days_raw.json")
    flow = read(DATA / "research_flow.json")
    rows = [dict(r, **flow.get(r["day"], {})) for r in raw] + read(LIVE / "edge_days.json")
    assert len({r["day"] for r in rows}) == len(rows) and rows[-1]["day"] == CUT
    out = dict(n=len(rows), start=rows[0]["day"], periods=[])
    classic = read(DATA / "cp_classic.json")
    out["classic"] = len(classic)
    out["survive"] = sum(all(r.get(p, {}).get("a5", 0) > 0 for p in ("design", "test")) for r in classic)
    out["lab"] = dict(Counter(r["verdict"] for r in read(LIVE / "edge_lab.json")))
    out["filters"] = {
        k: v["mean"] for k, v in read(DATA / "research_filters.json").items() if k.endswith("|test")
    }
    out["signals"] = {
        k: v["0.02"]["mean"]
        for k, v in read(DATA / "research_signals.json").items()
        if k.endswith("|all days|test")
    }
    out["structures"] = {
        k: v["0.02"]["mean"]
        for k, v in read(DATA / "research_structures.json")["summary"].items()
        if k.endswith("|test")
    }
    out["edge"] = {k: v["end"] for k, v in read(DATA / "edge_backtest.json").items()}
    out["zar"] = read(DATA / "research_zarattini.json")["summary"]["all"]["opt_trade_0.02"]
    out["creator"] = [x.get("grade", {}).get("pnl") for x in read(DATA / "creator_calls.json")]
    qqq = read(DATA / "cp_flow_qqq.json")
    for left, right in [("2024", "2025-07-01"), ("2025-07-01", "2026-10-09"), ("2026-10-09", "2027")]:
        sample = [r for r in rows if left <= r["day"] < right]
        # These are independent one-lot diagnostics, NOT a cash account.
        bp = [r for r in sample if r.get("brk_in") and r.get("brk_out") is not None]
        net = lambda r: (r["brk_out"] - r["brk_in"]) * 100 - 5.30

        def avg(a):
            return [len(a), round(st.mean(a), 2) if a else None]

        control = []
        for r in qqq:
            x = r.get("210")
            if not x or not left <= r["day"] < right:
                continue
            side = "C" if x["imb"] > 0 else "P"
            if not 0 < x.get(side, 0) < 3:
                continue
            pay = min(3, max(0, (r["close"] - x["k"]) * (1 if side == "C" else -1)))
            control.append(100 * (x[side] - pay) - 4)
        out["periods"].append(
            dict(
                n=len(sample),
                breakout=avg([net(r) for r in bp]),
                cheap=avg([net(r) for r in bp if r.get("imp933") and r["imp933"] < 0.45]),
                flow=avg([r["flow_gross"] - 4 for r in sample if r.get("flow_gross") is not None]),
                qqq=avg(control),
            )
        )
    return out


def build():
    d = sessions()
    mixed = sessions(True)
    days = read(ROOT / "pulse/context.json")
    assert list(days) == [x[0] for x in d]
    first = d[0][1][1][0]
    for (day, tape, chain, end), (_, _, allq, _) in zip(d, mixed):
        last = max(m for m in tape if m <= end)
        close = tape[last][3]
        days[day].update(
            other=[],
            bars=sum(i <= end for i in tape),
            minutes=sum(i < end and any(valid(q) for q in x.values()) for i, x in chain.items()),
            locked=sum(q[0] == q[1] for i, x in allq.items() if i < end for q in x.values()),
            obs=sum(valid(q) for i, x in chain.items() if i < end for q in x.values()),
            close=close,
            open=tape[1][0],
            spy=round(START * close / first, 2),
        )
    panel = dict(days=days, research=evidence(), runs={}, trials=[])
    legacy(d, panel)
    keys = (
        "day",
        "stage",
        "start",
        "cash",
        "budget",
        "spot",
        "vwap",
        "coverage",
        "strength",
        "confirmed",
        "signal",
        "symbol",
        "at",
        "entry",
        "entryAsk",
        "cost",
        "exit",
        "out",
        "exitBid",
        "why",
        "alert",
        "pnl",
        "unresolved",
        "log",
    )
    for mode, arm in [("daily", "range"), ("selective", "selective"), ("mixed", "range")]:
        for slip in (0.02, 0.05):
            for segment, start in [("full", 0), ("restart", 24)]:
                src = (mixed if mode == "mixed" else d)[start:]
                rows = run(src, arm, slip, prints=mode == "mixed")
                key = f"{mode}-{round(100*slip)}-{segment}"
                panel["runs"][key] = dict(
                    stats=stats(rows), rows=[{k: s[k] for k in keys if k in s} for s in rows]
                )
    for a in (*ARMS, "probe"):
        for h in ([15] if a == "probe" else [15, 30, 60]):
            for adaptive in (False, True):
                row = [a, h, adaptive]
                for slip in (0.02, 0.05):
                    rs = run(d, a, slip, adaptive, h)
                    row.extend([rs[23]["cash"], rs[-1]["cash"]])
                panel["trials"].append(row)
    panel["noFed"] = run(d, calendar=False)[-1]["cash"]
    main = panel["runs"]["daily-2-full"]["rows"]
    returns = [s.get("pnl", 0) for s in main]
    rng = random.Random(1216)
    # Circular 5-session blocks, conditional on the selected path. No search adjustment.
    means = sorted(
        st.mean([returns[(i + j) % 48] for i in rng.choices(range(48), k=10) for j in range(5)][:48])
        for _ in range(4000)
    )
    panel["band"] = [round(means[i], 2) for i in (100, 3899)]
    with (DOCS / "pulse-trades.csv").open("w", newline="") as f:
        w = csv.DictWriter(
            f, fieldnames=["run", *keys[:-1], "market_source"], extrasaction="ignore", lineterminator="\n"
        )
        w.writeheader()
        for key, v in panel["runs"].items():
            for s in v["rows"]:
                w.writerow(dict(s, run=key, market_source=days[s["day"]]["url"]))
    (DOCS / "pulse-data.json").write_text(json.dumps(panel, separators=(",", ":"), allow_nan=False) + "\n")
    print("Account results")
    for k, v in panel["runs"].items():
        print(k, v["stats"])
    print("Research", panel["research"]["periods"], "CI", panel["band"])


if __name__ == "__main__":
    build()
