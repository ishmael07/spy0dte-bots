"""Pure event-time state machine. No broker, network or environment access."""

import math
import re

FEE = 0.65
SLIP = 0.02
START = 500.0
ARMS = ("drive", "fade", "range", "choice", "selective")
SHOCK = re.compile(
    r"\b(fomc|cpi|payrolls?|inflation|interest rates?|federal reserve|fed (?:chair|cuts|hikes|holds|raises)|tariffs?|invasion|ceasefire|airstrike|missiles?|trading halt|emergency)\b",
    re.I,
)


def label(m):
    return f"{(570+m)//60:02}:{(570+m)%60:02}"


def valid(q, prints=False):
    return bool(
        q
        and len(q) == 2
        and all(isinstance(x, (int, float)) and math.isfinite(x) for x in q)
        and 0 < q[0] <= q[1]
        and (prints or q[0] < q[1])
    )


def start(day, cash, end=390):
    return dict(
        day=day,
        start=cash,
        end=end,
        cash=cash,
        stage="Watching",
        log=[],
        last=0,
        reason="Waiting for a completed opening range",
        peak=0,
        signals=0,
    )


def event(s, m, stage, reason):
    s.update(stage=stage, reason=reason)
    s["log"].append([label(m), stage, reason])


def close(s, m, px, why):
    net = round(max(px * 100 - FEE, 0) - s["cost"], 2)
    s.update(pnl=net, cash=round(s["start"] + net, 2), exit=label(m), out=px, why=why)
    event(s, m, "Closed", why)


def finish(s):
    if s["stage"] == "Open":
        close(s, s["end"], 0, "No exit quote · full debit reserved")
        s["unresolved"] = True
    elif s["stage"] not in ("Closed", "Passed"):
        event(s, s["end"], "Passed", "No qualifying fill before cutoff")


def advance(s, m, tape, chain, *, arm="range", slip=SLIP, alert=None, scale=1.0, horizon=15, prints=False):
    """One observation after minute m (09:30 + m). tape keys are completed minute numbers.
    Chain is the current snapshot only. Entry and exit instructions require another snapshot.
    """
    if m <= s["last"] or s["stage"] in ("Closed", "Passed") or m >= s["end"]:
        return
    s["last"] = m
    if s["stage"] == "Open":
        q = chain.get(s["symbol"])
        if s.get("sell") and valid(q, prints):
            s["exitBid"] = q[0]
            close(s, m, round(max(0.0, q[0] - slip), 2), s["sell"])
            return
        if s.get("sell"):
            return
        if valid(q, prints):
            s.update(mark=q[0], peak=max(s["peak"], q[0]))
        why = None
        if m >= s["end"] - 30:
            why = "Time exit"
        elif valid(q, prints):
            if q[0] <= 0.5 * s["entry"]:
                why = "Half-premium stop"
            elif s["peak"] >= 2 * s["entry"] and q[0] <= 0.6 * s["peak"]:
                why = "40% peak trail"
        if why:
            s["sell"] = why
            event(s, m, "Open", why + " · sell next bid")
        return
    if m > s["end"] - 55:
        event(s, m, "Passed", "Entry cutoff")
        return
    if s["stage"] == "Queued":
        q = chain.get(s["symbol"])
        if alert and not s.get("alert"):
            event(s, m, "Watching", "New risk flag · reprice")
        elif m > s["sent"] + 6:
            event(s, m, "Watching", "Intent expired")
        elif valid(q, prints):
            px = round(q[1] + slip, 2)
            cost = round(px * 100 + FEE, 2)
            if cost <= s["budget"] and q[1] - q[0] <= min(0.10, 0.20 * q[1]) + 1e-8:
                s.update(
                    entry=px,
                    cost=cost,
                    entryAsk=q[1],
                    at=label(m),
                    peak=q[0],
                    cash=round(s["start"] - cost, 2),
                )
                event(s, m, "Open", f"Bought 1 {s['symbol']} at {px:.2f}")
                return
            event(s, m, "Watching", "Quote exceeded limit")
        else:
            return
    if m < horizon or m not in tape or 1 not in tape:
        return
    if not chain:
        return
    o = tape[1][0]
    p = tape[m][3]
    bars = [tape[k] for k in range(1, m + 1) if k in tape]
    if len(bars) < m * 0.85 and (
        m < 150 or len(bars) < m * 0.65 or any(i not in tape for i in range(m - 14, m + 1))
    ):
        return
    if not sum(x[4] for x in bars):
        return
    vw = sum((h + l + c) / 3 * v for _, h, l, c, v in bars) / max(1, sum(b[4] for b in bars))
    rng = max(x[1] for x in bars) - min(x[2] for x in bars)
    strength = abs(p - o) / max(0.01, rng)
    drive = 1 if p > o else -1
    confirmed = strength >= 0.60 and (p - vw) * drive > 0
    s.update(
        coverage=round(len(bars) / m, 3),
        spot=p,
        vwap=round(vw, 2),
        strength=round(strength, 3),
        confirmed=confirmed,
    )
    if arm in ("range", "selective", "probe") and not confirmed and (arm == "selective" or m < 150):
        s["reason"] = "Waiting for a directional move"
        return
    direction = drive if arm != "fade" else -drive
    if arm in ("choice", "range", "probe") and not confirmed:
        direction = 1 if p < vw else -1
    side = "C" if direction > 0 else "P"
    if arm == "probe" and not confirmed:
        scale *= 0.5
    budget = round(min(125, s["start"] * 0.20) * scale * (0.5 if alert else 1), 2)
    s.update(budget=budget, alert=alert)
    choices = [
        (abs(int(k[1:]) - p), k)
        for k, q in chain.items()
        if k.startswith(side)
        and valid(q, prints)
        and 0.12 <= q[1]
        and q[1] - q[0] <= min(0.10, 0.20 * q[1]) + 1e-8
        and (q[1] + slip) * 100 + FEE <= budget
        and abs(int(k[1:]) - p) <= 10
    ]
    if not choices:
        s["reason"] = "No suitable two-sided quote within budget"
        return
    k = min(choices)[1]
    s.update(symbol=k, sent=m, signals=s["signals"] + 1, signal=label(m), side=side)
    event(s, m, "Queued", f"{k} · limit ${budget:.2f} including costs")


def risk(rows):
    # Reduce exposure after four losses and negative net P&L in the last five trades.
    last = [s["pnl"] for s in rows if "pnl" in s][-5:]
    return 0.5 if len(last) == 5 and sum(x < 0 for x in last) >= 4 and sum(last) < 0 else 1.0
