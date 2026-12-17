"""Append-only paper decisions for the existing minute poller. No order interface."""

import json
import os
from datetime import datetime
from pathlib import Path

from pulse.core import START, SHOCK, advance, finish, label, start
from pulse.replay import ET, LIVE, ROOT, read
from edge.rules import FOMC

STATE = LIVE / "pulse_ledger.json"
PUBLIC = ROOT / "docs/pulse-live.json"
BOOKS = ("daily", "selective", "base", "reduced")


def minute(stamp):
    t = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(ET)
    return t.hour * 60 + t.minute - 570


def write(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, allow_nan=False, separators=(",", ":")) + "\n")
    os.replace(tmp, path)


def news(day, m, edge):
    """Only use what the running collector has already received at decision time."""
    if edge.get("day") != day:
        edge = {}
    items = []
    for n in edge.get("news", []):
        try:
            h, mm = map(int, n["et"].split(":"))
            age = 570 + m - (60 * h + mm)
        except (ValueError, KeyError, TypeError):
            continue
        if 0 <= age <= 60:
            headline = str(n.get("headline", ""))[:240]
            items.append(dict(time=n["et"], text=headline, flag=bool(SHOCK.search(headline))))
    thesis = edge.get("thesis") or {}
    reason = None
    if day in FOMC:
        reason = "Fed decision day"
    elif any(n["flag"] for n in items):
        reason = "Macro or shock headline within 60 minutes"
    elif thesis.get("buy_risk") in ("skip", "reduce"):
        reason = "Edge morning risk flag"
    return dict(
        reason=reason,
        seen=label(m),
        headlines=items[-5:],
        matched=next((n for n in reversed(items) if n["flag"]), None),
        brief=str(thesis.get("what_changed") or "")[:360],
        available=bool(edge),
    )


def learn(history):
    """The small-risk challenger must win in both halves of 20 paired prospective sessions."""
    paired = [
        round(r["reduced"]["pnl"] - r["base"]["pnl"], 2)
        for r in history
        if all("pnl" in r[k] and not r[k].get("unresolved") for k in ("base", "reduced"))
    ][-20:]
    early, late = round(sum(paired[:10]), 2), round(sum(paired[10:]), 2)
    reduce = len(paired) == 20 and min(early, late) > 0
    return dict(
        n=len(paired),
        early=early,
        late=late,
        scale=0.5 if reduce else 1.0,
        verdict="Half budget" if reduce else "Standard budget",
    )


def settle(state):
    desk = state.get("current")
    if not desk:
        return
    for key in BOOKS:
        finish(desk[key])
    row = {"day": desk["day"]}
    for key in BOOKS:
        row[key] = {k: v for k, v in desk[key].items() if k not in ("log", "peak", "mark")}
    state["history"].append(row)
    state["last"] = state.pop("current")


def tick(state, day, m, end, tape, chain, edge):
    if state.get("current") and state["current"]["day"] < day:
        settle(state)
    history = state["history"]
    if history and day <= history[-1]["day"]:
        return
    if "current" not in state:
        if m >= end:
            return
        desk = dict(day=day, policy=learn(history), asof=0)
        for key in BOOKS:
            cash = history[-1][key]["cash"] if history else START
            desk[key] = start(day, cash, end)
        state["current"] = desk
    desk = state["current"]
    if desk["day"] != day or m <= desk["asof"]:
        return
    if m >= end:
        settle(state)
        return
    desk.update(asof=m, time=label(m), news=news(day, m, edge), spot=tape.get(m, [None] * 4)[3])
    for key in BOOKS:
        # Challengers start each morning at the actual daily account's balance for paired comparisons.
        book = desk[key]
        if key in ("base", "reduced") and not book["last"]:
            book["start"] = book["cash"] = desk["daily"]["start"]
        scale = {"daily": desk["policy"]["scale"], "reduced": 0.5}.get(key, 1.0)
        prior = book["signals"]
        advance(
            book,
            m,
            tape,
            chain,
            arm="selective" if key == "selective" else "range",
            scale=scale,
            alert=desk["news"]["reason"],
        )
        if book["signals"] != prior:
            book["atSignal"] = dict(
                time=label(m), reason=desk["news"]["reason"], matched=desk["news"]["matched"]
            )


def snapshot(state):
    desk = state.get("current") or state.get("last")
    return dict(
        updated=state.get("updated"),
        active="current" in state,
        desk=desk,
        next=learn(state["history"]),
        count=len(state["history"]),
        history=[{k: r[k] for k in ("day", "daily", "selective")} for r in state["history"][-60:]],
    )


def poll(day, bars, observation, next_close):
    stamp = observation["time"]
    end = minute(next_close)
    m = minute(stamp)
    if stamp[:10] != day or next_close[:10] != day or not 0 < m < end <= 390:
        return
    state = read(STATE) if STATE.exists() else dict(history=[])
    tape = {
        minute(b["t"]) + 1: (b["o"], b["h"], b["l"], b["c"], b["v"])
        for b in bars
        if b["t"][:10] == day and 0 <= minute(b["t"]) < m
    }
    try:
        edge = read(LIVE / f"edge_{day}.json")
    except (OSError, ValueError):
        edge = {}
    tick(state, day, m, end, tape, observation["quotes"], edge)
    state["updated"] = stamp
    write(STATE, state)
    write(PUBLIC, snapshot(state))


def after_close(now):
    if not STATE.exists():
        return
    state = read(STATE)
    desk = state.get("current")
    if desk and (
        desk["day"] < now.date().isoformat()
        or (desk["day"] == now.date().isoformat() and minute(now.isoformat()) >= desk["daily"]["end"])
    ):
        settle(state)
        state["updated"] = now.isoformat()
        write(STATE, state)
        write(PUBLIC, snapshot(state))
